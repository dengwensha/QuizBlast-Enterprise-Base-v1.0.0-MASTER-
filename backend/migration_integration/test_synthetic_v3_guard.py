"""A07-07-S04: test-only V3 validator and unchanged shipped V2 admission."""
import asyncio
import os
import secrets
import sys

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from migration_integration import synthetic_v3_contract as v3
from migration_integration import test_product_runtime_acl as v2_acl
from migration_integration import test_synthetic_v3_acl as acl
from migration_integration import test_synthetic_v3_transition as transition
from migration_integration.runner import configuration as owner_configuration
from migration_integration.test_secure_startup import exercise

require = v2_acl.require

# Fixed fault/restore pairs on the isolated synthetic fixture only. No arbitrary
# SQL, revision configuration override, or shared production guard mutation.
FAULTS = {
    "version": ("UPDATE qb_migration.alembic_version SET version_num='0002_runtime_lock_columns' "
                "WHERE version_num='0003_test'",
                "UPDATE qb_migration.alembic_version SET version_num='0003_test' "
                "WHERE version_num='0002_runtime_lock_columns'"),
    "key": ("ALTER TABLE public.qb_ci_revision_probe DROP CONSTRAINT qb_ci_revision_probe_pkey",
            "ALTER TABLE public.qb_ci_revision_probe ADD CONSTRAINT qb_ci_revision_probe_pkey PRIMARY KEY (probe_id)"),
    "metadata": ("REVOKE SELECT ON qb_migration.alembic_version FROM qb_test_product_runtime",
                 "GRANT SELECT ON qb_migration.alembic_version TO qb_test_product_runtime"),
}


def fault_present(conn, name):
    if name == "version":
        return conn.execute(text("SELECT version_num FROM qb_migration.alembic_version")).scalars().all() == [
            v3.PREDECESSOR]
    if name == "key":
        return not conn.execute(text("""
            SELECT EXISTS(SELECT 1 FROM pg_catalog.pg_constraint
                 WHERE conrelid='public.qb_ci_revision_probe'::regclass
                   AND conname='qb_ci_revision_probe_pkey' AND contype='p')
        """)).scalar_one()
    if name == "metadata":
        return not conn.execute(text("""
            SELECT pg_catalog.has_table_privilege('qb_test_product_runtime',
                     'qb_migration.alembic_version','SELECT')
        """)).scalar_one()
    raise v2_acl.Rejected("unknown fault")


def owner_phase(engine, marker, name, restore):
    with engine.begin() as conn:
        transition.guard_owner(conn, marker)
        conn.execute(text(transition.LOCK))
        transition.guard_owner(conn, marker)
        if restore:
            require(fault_present(conn, name), "expected isolated fault absent")
        else:
            acl.verify(conn, True)
        result = conn.execute(text(FAULTS[name][int(restore)]))
        if name == "version":
            require(result.rowcount == 1, "single revision update")
        require(fault_present(conn, name) != restore, "fault/restore state")
        if restore:
            acl.verify(conn, True)
    print("PASS A07-07-S04: owner " + ("restored " if restore else "injected ") + name)


def synthetic_guard(engine, marker):
    """Fixed V3 compatibility gate, CI-only, with full independent V3 inventory."""
    with engine.begin() as conn:
        conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        acl.runtime_guard(conn, marker)
        require(conn.execute(text("SHOW transaction_read_only")).scalar_one() == "on", "read-only guard")
        acl.verify(conn, True)


def runtime_phase(engine, marker, mode):
    if mode == "valid":
        synthetic_guard(engine, marker)
        print("PASS A07-07-S04: fixed synthetic V3 guard accepts exact 310/310 and ACL")
        return
    try:
        synthetic_guard(engine, marker)
    except v2_acl.Rejected as error:
        require(mode in ("version", "key", "target") and str(error) == {
            "version": "exact V3 version", "key": "V3 structure", "target": "V3 runtime identity"
        }[mode], "unexpected synthetic guard rejection")
    except DBAPIError as error:
        require(mode == "metadata" and getattr(error.orig, "pgcode", None) == "42501",
                "unexpected metadata rejection")
    else:
        raise v2_acl.Rejected("synthetic guard accepted invalid source")
    print("PASS A07-07-S04: synthetic guard rejects " + mode)


def shipped_phase(engine, marker):
    # No test override of EXPECTED_REVISION, no application mutation. This is
    # the real shipped guard against the exact V3 fixture with a restricted login.
    from app.services import runtime_schema_guard as product
    require(product.EXPECTED_REVISION == v3.PREDECESSOR, "product revision changed")
    synthetic_guard(engine, marker)
    for check, message in (
        (product.verify_versioned_runtime_schema, "Runtime migration revision rejected"),
        (product.probe_versioned_runtime, "Runtime readiness revision rejected"),
    ):
        try:
            check(engine)
        except product.StartupGuardError as error:
            require(str(error) == message, "unexpected shipped guard rejection")
        else:
            raise v2_acl.Rejected("shipped V2 guard accepted synthetic V3")
    os.environ["DATABASE_URL"] = engine.url.render_as_string(hide_password=False)
    os.environ["SECRET_KEY"] = secrets.token_hex(32)
    os.environ["QB_DATABASE_SECURITY_MODE"] = "versioned"
    os.environ["QB_PUBLISH_INITIAL_CONTENT"] = ""
    os.environ["QB_POLL_ENABLED"] = "0"
    import app.main as app
    try:
        # Existing real ASGI startup test also verifies no startup DML,
        # readiness 503, blocked HTTP and WS admission before/after failure.
        asyncio.run(exercise(app, "version"))
    finally:
        app.engine.dispose()
        os.environ.pop("DATABASE_URL", None)
        os.environ.pop("SECRET_KEY", None)
    synthetic_guard(engine, marker)
    print("PASS A07-07-S04: unchanged shipped V2 guard/probe/ASGI reject real V3; no DML or admission")


def main(mode, name=None):
    if mode in ("fault", "restore"):
        require(name in FAULTS, "known fixed owner fault required")
        url, marker = owner_configuration()
        engine = acl.engine_for(url)
        try:
            owner_phase(engine, marker, name, mode == "restore")
        finally:
            engine.dispose()
        return
    require(name is None and mode in ("valid", "version", "key", "metadata", "target", "shipped"),
            "explicit runtime phase required")
    url, marker = v2_acl.configuration()
    # Target-negative control intentionally connects to the existing real V2
    # test database. Both guards are read-only; never change that fixture here.
    if mode == "target":
        from app.services.runtime_schema_guard import verify_versioned_runtime_schema
        from sqlalchemy import create_engine
        from sqlalchemy.pool import NullPool
        engine = create_engine(url, poolclass=NullPool, hide_parameters=True,
                               connect_args={"connect_timeout":5, "sslmode":"disable"})
        try:
            v2_acl.verify(engine, marker)
            verify_versioned_runtime_schema(engine)
            runtime_phase(engine, marker, mode)
        finally:
            engine.dispose()
    else:
        engine = acl.engine_for(url)
        try:
            if mode == "shipped":
                shipped_phase(engine, marker)
            else:
                runtime_phase(engine, marker, mode)
        finally:
            engine.dispose()


if __name__ == "__main__":
    require(len(sys.argv) in (2, 3), "phase arguments")
    main(sys.argv[1], sys.argv[2] if len(sys.argv) == 3 else None)
