"""Hosted TCP-only fresh runtime verification; no owner credential."""
import os
import re
import sys

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from app.services.runtime_schema_guard import verify_versioned_runtime_schema
from migration_integration.test_product_runtime_acl import verify_catalog


def require(ok):
    if not ok:
        raise RuntimeError("fresh network runtime rejected")


def main():
    require(os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("RUNNER_ENVIRONMENT") == "github-hosted")
    require(not any(k.startswith("PG") for k in os.environ) and not {
        "DATABASE_URL", "POSTGRES_PASSWORD", "QB_LOCAL_MIGRATOR_PASSWORD", "QB_FRESH_RUNTIME"
    }.intersection(os.environ))
    password = os.getenv("QB_LOCAL_RUNTIME_PASSWORD", "")
    require(bool(re.fullmatch("[0-9a-f]{64}", password)))
    url = URL.create("postgresql+psycopg2", username="qb_local_runtime", password=password,
                     host="qb-local-db", port=5432, database="quizblast_local")
    engine = create_engine(url, poolclass=NullPool, hide_parameters=True,
                           connect_args={"connect_timeout": 5})
    try:
        verify_versioned_runtime_schema(engine)
        with engine.begin() as conn:
            conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            conn.execute(text("SET LOCAL statement_timeout='10s'"))
            row = conn.execute(text("""
                SELECT current_database(),current_user,session_user,
                       inet_server_addr() IS NOT NULL AND inet_client_addr() IS NOT NULL,
                       pg_catalog.shobj_description(d.oid,'pg_database')
                FROM pg_catalog.pg_database d WHERE d.datname=current_database()
            """)).one()
            require(tuple(row) == ("quizblast_local", "qb_local_runtime", "qb_local_runtime", True,
                                   "qb-local-runtime-ready:0002_runtime_lock_columns"))
            verify_catalog(conn, role="qb_local_runtime", owner="qb_local_migrator")
        for role, database in (("postgres", "quizblast_local"), ("qb_local_migrator", "quizblast_local"),
                               ("qb_local_runtime", "postgres")):
            denied = create_engine(url.set(username=role, database=database), poolclass=NullPool,
                                   hide_parameters=True, connect_args={"connect_timeout": 5})
            try:
                try:
                    with denied.connect():
                        raise RuntimeError("TCP policy accepted forbidden identity")
                except DBAPIError as error:
                    require("pg_hba.conf rejects connection" in str(error.orig))
            finally:
                denied.dispose()
        print("FRESH_NETWORK_WORKER: PASS")
    finally:
        engine.dispose()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit("FRESH_NETWORK_WORKER: FAIL")
