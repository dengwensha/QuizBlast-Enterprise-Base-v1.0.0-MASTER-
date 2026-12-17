"""Explicit local-only baseline installation over a PostgreSQL Unix socket.

Run inside a dedicated local provisioning container sharing only the target
PostgreSQL socket. No TCP, application import, runtime URL or Alembic env.py.
The operator must first create and mark a new dedicated database.
"""
import hashlib
import os
import re
import sys
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.pool import NullPool

from migrations.validation.postgres_inspector import QUERIES
from migrations.validation.quizblast_profile import load_contract, validate

REVISION = Path(__file__).resolve().parents[1] / "migrations/versions/0001_production_baseline.py"
DIGEST = "f7f3d60fe72750eb34504841262cea54dce3178ab720aa15b28c7aba6681a0c7"
SOCKET = "/var/run/postgresql"
DATABASE = "quizblast_local"
ROLE = "qb_local_migrator"
CONFIRM = "--initialize-empty-local-database"


class LocalProvisionError(RuntimeError):
    """Sanitized local installation rejection."""


def configuration(args, env):
    if list(args) != [CONFIRM]:
        raise LocalProvisionError("Explicit local initialization required")
    forbidden = {"DATABASE_URL", "MIGRATION_DB_URL", "SCHEMA_VALIDATION_DB_URL"}
    if forbidden.intersection(env) or any(k.startswith("PG") for k in env):
        raise LocalProvisionError("Unexpected database environment")
    marker = env.get("QB_LOCAL_MARKER", "")
    password = env.get("QB_LOCAL_MIGRATOR_PASSWORD", "")
    if not re.fullmatch(r"[0-9a-f]{64}", marker):
        raise LocalProvisionError("Invalid local marker")
    if not re.fullmatch(r"[0-9a-f]{64}", password) or marker == password:
        raise LocalProvisionError("Invalid local credential")
    # No configurable hostname, port, database or role.
    return URL.create("postgresql+psycopg2", username=ROLE, password=password,
                      host=SOCKET, port=5432, database=DATABASE), marker


def load_revision():
    data = REVISION.read_bytes()
    if hashlib.sha256(data).hexdigest() != DIGEST:
        raise LocalProvisionError("Baseline integrity mismatch")
    namespace = {"__name__": "qb_local_baseline", "__file__": str(REVISION)}
    exec(compile(data, str(REVISION), "exec"), namespace)
    if namespace.get("revision") != "0001_baseline" or namespace.get("down_revision") is not None:
        raise LocalProvisionError("Unexpected baseline revision")
    return namespace


def initialize(args, env):
    url, marker = configuration(args, env)
    revision = load_revision()
    expected = load_contract()
    engine = create_engine(url, poolclass=NullPool, hide_parameters=True,
                           connect_args={"connect_timeout": 5})
    try:
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL search_path = pg_catalog, public"))
            conn.execute(text("SET LOCAL statement_timeout = '30s'"))
            conn.execute(text("SET LOCAL lock_timeout = '5s'"))
            row = conn.execute(text("""
                SELECT current_database(), current_user, session_user,
                       current_setting('server_version_num')::integer,
                       pg_catalog.shobj_description(d.oid, 'pg_database'),
                       pg_catalog.inet_server_addr() IS NULL,
                       d.datdba = r.oid, r.rolsuper, r.rolcreatedb,
                       r.rolcreaterole, r.rolreplication, r.rolbypassrls
                FROM pg_catalog.pg_database d
                JOIN pg_catalog.pg_roles r ON r.rolname=current_user
                WHERE d.datname=current_database()
            """)).one()
            if (tuple(row[:3]) != (DATABASE, ROLE, ROLE)
                    or row[3] // 10000 != 16
                    or row[4] != "qb-local-provision:" + marker
                    or tuple(row[5:]) != (True, True, False, False, False, False, False)):
                raise LocalProvisionError("Local database identity mismatch")
            conn.execute(text("SELECT pg_catalog.pg_advisory_xact_lock(62060503)"))
            existing = conn.execute(text("""
                SELECT EXISTS (
                    SELECT 1 FROM pg_catalog.pg_class c
                    JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                    WHERE n.nspname='public'
                    UNION ALL
                    SELECT 1 FROM pg_catalog.pg_proc p
                    JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
                    WHERE n.nspname='public'
                    UNION ALL
                    SELECT 1 FROM pg_catalog.pg_namespace n
                    WHERE n.nspname NOT IN ('public','information_schema','pg_catalog','pg_toast')
                      AND n.nspname NOT LIKE 'pg_temp_%'
                      AND n.nspname NOT LIKE 'pg_toast_temp_%'
                )
            """)).scalar_one()
            if existing:
                raise LocalProvisionError("Local database is not empty")
            with Operations.context(MigrationContext.configure(conn)):
                revision["upgrade"]()
            actual = {name: [dict(row) for row in conn.execute(text(sql)).mappings()]
                      for name, sql in QUERIES.items()}
            result = validate(expected, actual)
            if not result.passed or result.matched != 297:
                raise LocalProvisionError("Local schema differs from baseline")
        print("PASS: local baseline provisioned; strict schema equivalence 297/297")
    finally:
        engine.dispose()


if __name__ == "__main__":
    try:
        initialize(sys.argv[1:], os.environ)
    except LocalProvisionError as error:
        raise SystemExit(str(error)) from None
    except Exception:
        raise SystemExit("Local provisioning failed") from None
