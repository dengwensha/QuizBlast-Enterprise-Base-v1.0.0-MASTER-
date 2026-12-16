"""Disposable GitHub-hosted Compose database provisioning, never runtime.

Execute only the immutable baseline, in one transaction, on an empty marked
CI database. No production migration environment or app.main import.
"""
import os
import re

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

from migration_integration.runner import load_revision
from migrations.validation.postgres_inspector import QUERIES
from migrations.validation.quizblast_profile import load_contract, validate


class ProvisionError(RuntimeError):
    """Sanitized provisioning rejection."""


def configuration():
    if (os.getenv("GITHUB_ACTIONS") != "true"
            or os.getenv("RUNNER_ENVIRONMENT") != "github-hosted"):
        raise ProvisionError("Hosted CI required")
    if {"MIGRATION_DB_URL", "SCHEMA_VALIDATION_DB_URL"}.intersection(os.environ):
        raise ProvisionError("Unexpected migration credentials")
    if any(key.startswith("PG") for key in os.environ):
        raise ProvisionError("Unexpected libpq configuration")
    marker = os.getenv("QB_CI_PROVISION_MARKER", "")
    if not re.fullmatch(r"[0-9a-f]{64}", marker):
        raise ProvisionError("Invalid disposable marker")
    url = make_url(os.environ.get("DATABASE_URL", ""))
    if (url.drivername not in ("postgresql", "postgresql+psycopg2")
            or url.host != "postgres" or url.port != 5432
            or url.database != "quizblast" or url.username != "quizblast"
            or not url.password or url.query):
        raise ProvisionError("Unexpected Compose database target")
    return url, marker


def provision():
    url, marker = configuration()
    revision = load_revision()
    expected = load_contract()
    engine = create_engine(url, poolclass=NullPool, hide_parameters=True,
                           connect_args={"connect_timeout": 5})
    try:
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL search_path = pg_catalog, public"))
            conn.execute(text("SET LOCAL statement_timeout = '30s'"))
            conn.execute(text("SET LOCAL lock_timeout = '5s'"))
            identity = conn.execute(text("""
                SELECT current_database(), current_user, session_user,
                       current_setting('server_version_num')::integer,
                       pg_catalog.shobj_description(d.oid, 'pg_database'),
                       pg_catalog.inet_server_addr() IS NOT NULL
                FROM pg_catalog.pg_database d WHERE d.datname=current_database()
            """)).one()
            if (tuple(identity[:3]) != ("quizblast", "quizblast", "quizblast")
                    or identity[3] // 10000 != 16
                    or identity[4] != "qb-ci-provision:" + marker
                    or identity[5] is not True):
                raise ProvisionError("Disposable database identity mismatch")
            conn.execute(text("SELECT pg_catalog.pg_advisory_xact_lock(62060501)"))
            existing = conn.execute(text("""
                SELECT EXISTS (
                    SELECT 1 FROM pg_catalog.pg_class c
                    JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                    WHERE n.nspname='public'
                    UNION ALL
                    SELECT 1 FROM pg_catalog.pg_proc p
                    JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
                    WHERE n.nspname='public'
                )
            """)).scalar_one()
            if existing:
                raise ProvisionError("Disposable public schema is not empty")
            with Operations.context(MigrationContext.configure(conn)):
                revision["upgrade"]()
            actual = {name: [dict(row) for row in conn.execute(text(sql)).mappings()]
                      for name, sql in QUERIES.items()}
            result = validate(expected, actual)
            if not result.passed or result.matched != 297:
                raise ProvisionError("Provisioned schema differs from baseline")
        print("PASS: CI baseline provisioned; strict schema equivalence 297/297")
    finally:
        engine.dispose()


if __name__ == "__main__":
    try:
        provision()
    except ProvisionError as error:
        raise SystemExit(str(error)) from None
    except Exception:
        raise SystemExit("CI database provisioning failed") from None
