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
PENDING_PREFIX = "qb-local-provision:"
INSTALLED_MARKER = "qb-local-installed:0001_baseline"
_CONSUME_SQL = "COMMENT ON DATABASE quizblast_local IS 'qb-local-installed:0001_baseline'"

# The dedicated database must be empty of application objects, not merely
# tables/routines. This covers inventoried PG16 object classes; separate
# Docker freshness and admin role setup remain mandatory gates.
_EMPTY_SQL = """
    WITH public_ns AS (SELECT oid FROM pg_catalog.pg_namespace WHERE nspname='public')
    SELECT EXISTS (
        SELECT 1 FROM pg_catalog.pg_class WHERE relnamespace IN (SELECT oid FROM public_ns)
        UNION ALL SELECT 1 FROM pg_catalog.pg_proc WHERE pronamespace IN (SELECT oid FROM public_ns)
        UNION ALL SELECT 1 FROM pg_catalog.pg_type WHERE typnamespace IN (SELECT oid FROM public_ns)
        UNION ALL SELECT 1 FROM pg_catalog.pg_collation WHERE collnamespace IN (SELECT oid FROM public_ns)
        UNION ALL SELECT 1 FROM pg_catalog.pg_conversion WHERE connamespace IN (SELECT oid FROM public_ns)
        UNION ALL SELECT 1 FROM pg_catalog.pg_operator WHERE oprnamespace IN (SELECT oid FROM public_ns)
        UNION ALL SELECT 1 FROM pg_catalog.pg_opclass WHERE opcnamespace IN (SELECT oid FROM public_ns)
        UNION ALL SELECT 1 FROM pg_catalog.pg_opfamily WHERE opfnamespace IN (SELECT oid FROM public_ns)
        UNION ALL SELECT 1 FROM pg_catalog.pg_ts_config WHERE cfgnamespace IN (SELECT oid FROM public_ns)
        UNION ALL SELECT 1 FROM pg_catalog.pg_ts_dict WHERE dictnamespace IN (SELECT oid FROM public_ns)
        UNION ALL SELECT 1 FROM pg_catalog.pg_ts_parser WHERE prsnamespace IN (SELECT oid FROM public_ns)
        UNION ALL SELECT 1 FROM pg_catalog.pg_ts_template WHERE tmplnamespace IN (SELECT oid FROM public_ns)
        UNION ALL SELECT 1 FROM pg_catalog.pg_constraint WHERE connamespace IN (SELECT oid FROM public_ns)
        UNION ALL SELECT 1 FROM pg_catalog.pg_statistic_ext WHERE stxnamespace IN (SELECT oid FROM public_ns)
        UNION ALL SELECT 1 FROM pg_catalog.pg_namespace
            WHERE nspname NOT IN ('public','information_schema','pg_catalog','pg_toast')
        UNION ALL SELECT 1 FROM pg_catalog.pg_extension WHERE extname <> 'plpgsql'
        UNION ALL SELECT 1 FROM pg_catalog.pg_default_acl
        UNION ALL SELECT 1 FROM pg_catalog.pg_event_trigger
        UNION ALL SELECT 1 FROM pg_catalog.pg_foreign_data_wrapper
        UNION ALL SELECT 1 FROM pg_catalog.pg_foreign_server
        UNION ALL SELECT 1 FROM pg_catalog.pg_publication
        UNION ALL SELECT 1 FROM pg_catalog.pg_largeobject_metadata
        UNION ALL SELECT 1 FROM pg_catalog.pg_cast WHERE oid >= 16384
        UNION ALL SELECT 1 FROM pg_catalog.pg_transform WHERE oid >= 16384
        UNION ALL SELECT 1 FROM pg_catalog.pg_am WHERE oid >= 16384
        UNION ALL SELECT 1 FROM pg_catalog.pg_language WHERE oid >= 16384 AND lanname <> 'plpgsql'
    )
"""

_IDENTITY_SQL = """
    SELECT current_database(), current_user, session_user,
           current_setting('server_version_num')::integer,
           pg_catalog.shobj_description(d.oid, 'pg_database'),
           pg_catalog.inet_server_addr() IS NULL AND pg_catalog.inet_client_addr() IS NULL,
           d.datdba = r.oid, r.rolsuper, r.rolcreatedb,
           r.rolcreaterole, r.rolreplication, r.rolbypassrls, r.rolcanlogin
    FROM pg_catalog.pg_database d
    JOIN pg_catalog.pg_roles r ON r.rolname=current_user
    WHERE d.datname=current_database()
"""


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
    if not re.fullmatch(r"[0-9a-f]{64}", marker) or marker == "0" * 64:
        raise LocalProvisionError("Invalid local marker")
    if (not re.fullmatch(r"[0-9a-f]{64}", password) or password == "0" * 64
            or marker == password):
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


def _require_pending_identity(conn, marker):
    row = conn.execute(text(_IDENTITY_SQL)).one()
    if (tuple(row[:3]) != (DATABASE, ROLE, ROLE)
            or row[3] // 10000 != 16
            or tuple(row[5:]) != (True, True, False, False, False, False, False, True)):
        raise LocalProvisionError("Local database identity mismatch")
    if row[4] == INSTALLED_MARKER:
        raise LocalProvisionError("Local database already initialized")
    if row[4] != PENDING_PREFIX + marker:
        raise LocalProvisionError("Local database identity mismatch")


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
            _require_pending_identity(conn, marker)
            conn.execute(text("SELECT pg_catalog.pg_advisory_xact_lock(62060503)"))
            # Another writer may have committed while this connection waited.
            # All mutation authorization is repeated under the transaction lock.
            _require_pending_identity(conn, marker)
            existing = conn.execute(text(_EMPTY_SQL)).scalar_one()
            if existing:
                raise LocalProvisionError("Local database is not empty")
            with Operations.context(MigrationContext.configure(conn)):
                revision["upgrade"]()
            actual = {name: [dict(row) for row in conn.execute(text(sql)).mappings()]
                      for name, sql in QUERIES.items()}
            result = validate(expected, actual)
            if not result.passed or result.matched != 297:
                raise LocalProvisionError("Local schema differs from baseline")
            # Consume the fresh nonce only after the strict schema check; both
            # DDL and comment commit or roll back together.
            conn.execute(text(_CONSUME_SQL))
            consumed = conn.execute(text("""
                SELECT pg_catalog.shobj_description(oid, 'pg_database')
                FROM pg_catalog.pg_database WHERE datname=current_database()
            """)).scalar_one()
            if consumed != INSTALLED_MARKER:
                raise LocalProvisionError("Local marker consumption failed")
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
