"""Explicit developer-only V2 stage worker; fixed Unix socket, no Docker transport.

The caller must first bind a fresh, inspected developer PG16 container and
roles. Shared database operations still require the pending marker, owner,
empty catalog, exact revision/ACL and NOLOGIN. Never call the hosted entry.
"""
import os
import sys

from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from ci_tools import fresh_versioned_install as core
from local_tools import provision_database as provision
from migration_integration.test_product_runtime_acl import verify_catalog

CONFIRM = "--stage-fresh-developer-v2"
FORBIDDEN = {"GITHUB_ACTIONS", "RUNNER_ENVIRONMENT", "POSTGRES_PASSWORD", "QB_FRESH_RUNTIME",
             "QB_FRESH_MIGRATOR", "QB_LOCAL_RUNTIME_PASSWORD", "QB_PRODUCT_RUNTIME_PASSWORD", "QB_TEST_PASSWORD",
             "QB_LOCAL_INSTALL_TARGET", "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG"}


def run(args, env):
    if list(args) != [CONFIRM] or FORBIDDEN.intersection(env):
        raise RuntimeError("Developer V2 stage rejected")
    url, marker = provision.configuration([provision.CONFIRM], env)
    engine = create_engine(url, poolclass=NullPool, hide_parameters=True,
                           connect_args={"connect_timeout":5})
    try:
        # Each existing guarded step commits its marker. Failure in either
        # stage is terminal for this invocation; no retry or repair.
        core._install(engine, marker)
        core._stage_acl(engine, marker)
        with engine.begin() as conn:
            conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            core.configure_transaction(conn)
            row = conn.execute(text("""
                SELECT current_database(),current_user,session_user,
                       inet_server_addr() IS NULL AND inet_client_addr() IS NULL,
                       pg_catalog.shobj_description(d.oid,'pg_database'),NOT r.rolcanlogin
                FROM pg_catalog.pg_database d CROSS JOIN pg_catalog.pg_roles r
                WHERE d.datname=current_database() AND r.rolname='qb_local_runtime'
            """)).one()
            if tuple(row) != (provision.DATABASE,provision.ROLE,provision.ROLE,True,core.ACL_MARKER,True):
                raise RuntimeError("Developer V2 stage identity rejected")
            verify_catalog(conn, role="qb_local_runtime", owner=provision.ROLE)
        print("DEV_V2_STAGE: PASS (305/305, exact ACL, runtime NOLOGIN)")
    finally:
        engine.dispose()


if __name__ == "__main__":
    try:
        run(sys.argv[1:], os.environ)
    except Exception:
        raise SystemExit("DEV_V2_STAGE: FAIL") from None
