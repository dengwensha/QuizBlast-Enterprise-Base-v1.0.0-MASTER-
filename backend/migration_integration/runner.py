"""Disposable CI PostgreSQL migration harness; never import production env.py."""
import hashlib
import importlib.util
import os
import re
from contextlib import contextmanager
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.pool import NullPool

DB = "qb_migration_test"
USER = "qb_test_migrator"
REVISION = Path(__file__).resolve().parents[1] / "migrations/versions/0001_production_baseline.py"
DIGEST = "f7f3d60fe72750eb34504841262cea54dce3178ab720aa15b28c7aba6681a0c7"


class IsolationError(RuntimeError):
    """Test-only safety precondition failed."""


def configuration():
    if (os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or os.environ.get("QB_PHYSICAL_TEST") != "1"):
        raise IsolationError("Dedicated hosted CI required")
    forbidden = {"DATABASE_URL", "MIGRATION_DB_URL", "SCHEMA_VALIDATION_DB_URL"}
    if forbidden.intersection(os.environ) or any(k.startswith("PG") for k in os.environ):
        raise IsolationError("Unexpected database environment")
    port = os.environ.get("QB_TEST_PORT", "")
    password = os.environ.get("QB_TEST_PASSWORD", "")
    marker = os.environ.get("QB_TEST_MARKER", "")
    if (not re.fullmatch(r"[0-9]{1,5}", port)
            or not 1024 <= int(port) <= 65535
            or not re.fullmatch(r"[0-9a-f]{64}", password)
            or not re.fullmatch(r"[0-9a-f]{64}", marker)
            or password == marker):
        raise IsolationError("Invalid disposable configuration")
    return URL.create("postgresql+psycopg2", username=USER, password=password,
                      host="127.0.0.1", port=int(port), database=DB), marker


def load_revision():
    data = REVISION.read_bytes()
    if hashlib.sha256(data).hexdigest() != DIGEST:
        raise IsolationError("Baseline integrity mismatch")
    # Execute the exact verified bytes, without importing application startup.
    namespace = {"__name__": "qb_isolated_baseline", "__file__": str(REVISION)}
    exec(compile(data, str(REVISION), "exec"), namespace)
    if namespace.get("revision") != "0001_baseline" or namespace.get("down_revision") is not None:
        raise IsolationError("Unexpected baseline revision")
    return namespace


def verify_connection(conn, marker):
    row = conn.execute(text("""
        SELECT current_database(), current_user, session_user,
               current_setting('server_version_num')::integer,
               pg_catalog.shobj_description(d.oid, 'pg_database'),
               pg_catalog.inet_server_addr() IS NOT NULL
        FROM pg_catalog.pg_database d WHERE d.datname=current_database()
    """)).one()
    if (tuple(row[:3]) != (DB, USER, USER) or row[3] // 10000 != 16
            or row[4] != "qb-physical-test:" + marker or row[5] is not True):
        raise IsolationError("Disposable database identity mismatch")


@contextmanager
def isolated_transaction():
    url, marker = configuration()
    engine = create_engine(url, poolclass=NullPool, echo=False,
                           hide_parameters=True,
                           connect_args={"connect_timeout": 5, "sslmode": "disable"})
    try:
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL search_path = pg_catalog, public"))
            conn.execute(text("SET LOCAL statement_timeout = '30s'"))
            conn.execute(text("SET LOCAL lock_timeout = '5s'"))
            verify_connection(conn, marker)
            yield conn
    finally:
        engine.dispose()


def apply_baseline():
    """Execute real revision operations in one guarded transaction."""
    revision = load_revision()
    with isolated_transaction() as conn:
        context = MigrationContext.configure(conn)
        with Operations.context(context):
            revision["upgrade"]()
