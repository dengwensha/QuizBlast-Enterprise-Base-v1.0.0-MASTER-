"""Atomic pinned V1 + V2 and ACL for checked fresh socket-only targets.

The public run() entry remains hosted-only. The internal database operations
are also reused by the separately guarded developer V2 stage worker. No
arbitrary target/SQL, runtime activation or normal Alembic env.py.
"""
import hashlib
import os

from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from local_tools import provision_database as p
from migrations.validation import quizblast_profile as v1, quizblast_successor as v2
from migrations.validation.postgres_inspector import QUERIES

VERSIONED_MARKER = "qb-local-installed:0002_runtime_lock_columns"
PRODUCT = p.REVISION.parent / "0002_runtime_lock_columns.py"
PRODUCT_DIGEST = "75358bc39848b6182f85a58f02beb24c471933b9edf350bd2ac6ad0398659802"
LOCK = "SELECT pg_catalog.pg_advisory_xact_lock(62060503)"
ACL_MARKER = "qb-local-acl-staged:0002_runtime_lock_columns"
GRANTS = PRODUCT.parents[2] / "migration_integration/product_runtime_grants.sql"
GRANTS_DIGEST = "26f6e6b6582659edae03edd09776991e7c98de21cf8f7dd8d0c89bd27bdf5ef1"


def require(ok, label):
    if not ok:
        raise RuntimeError(label)


def load_successor():
    data = PRODUCT.read_bytes()
    require(hashlib.sha256(data).hexdigest() == PRODUCT_DIGEST, "V2 revision integrity")
    namespace = {"__name__": "qb_fresh_v2", "__file__": str(PRODUCT)}
    exec(compile(data, str(PRODUCT), "exec"), namespace)
    require(namespace.get("revision") == v2.REVISION
            and namespace.get("down_revision") == "0001_baseline", "V2 revision chain")
    return namespace


def structure(conn, expected, count):
    actual = {name: [dict(row) for row in conn.execute(text(sql)).mappings()]
              for name, sql in QUERIES.items()}
    result = v1.validate(expected, actual)
    require(result.passed and result.matched == count, "fresh structure mismatch")


def identity(conn, marker, *, installed=False):
    row = conn.execute(text(p._IDENTITY_SQL)).one()
    require(tuple(row[:3]) == (p.DATABASE, p.ROLE, p.ROLE) and row[3] // 10000 == 16
            and tuple(row[5:]) == (True, True, False, False, False, False, False, True),
            "fresh target identity")
    if not installed and row[4] == VERSIONED_MARKER:
        raise RuntimeError("fresh V2 replay rejected")
    require(row[4] == (VERSIONED_MARKER if installed else p.PENDING_PREFIX + marker),
            "fresh target marker")
    require(conn.execute(text("""
        SELECT NOT r.rolcanlogin AND NOT r.rolinherit
            AND NOT (r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls)
            AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_auth_members m WHERE m.member=r.oid)
            AND NOT pg_catalog.has_database_privilege(r.oid,current_database(),'CONNECT')
            AND NOT pg_catalog.has_database_privilege(r.oid,current_database(),'CREATE')
            AND NOT pg_catalog.has_database_privilege(r.oid,current_database(),'TEMP')
            AND NOT pg_catalog.has_schema_privilege(r.oid,'public','USAGE')
            AND NOT pg_catalog.has_schema_privilege(r.oid,'public','CREATE')
        FROM pg_catalog.pg_roles r WHERE r.rolname='qb_local_runtime'
    """)).scalar_one() is True, "fresh runtime not disabled")
    require(conn.execute(text("""
        SELECT NOT r.rolinherit AND NOT EXISTS
            (SELECT 1 FROM pg_catalog.pg_auth_members m WHERE m.member=r.oid)
        FROM pg_catalog.pg_roles r WHERE r.rolname=current_user
    """)).scalar_one() is True, "fresh owner membership")


def metadata(conn, context, revision):
    require(context.get_current_heads() == (revision,), "fresh revision mismatch")
    require(conn.execute(text("""
        SELECT n.nspname,pg_catalog.pg_get_userbyid(n.nspowner)
        FROM pg_catalog.pg_namespace n WHERE n.nspname='qb_migration'
    """)).tuples().all() == [("qb_migration", p.ROLE)], "fresh metadata namespace")
    require(conn.execute(text("""
        SELECT c.relname,c.relkind::text,pg_catalog.pg_get_userbyid(c.relowner)
        FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='qb_migration' ORDER BY c.relname
    """)).tuples().all() == [
        ("alembic_version", "r", p.ROLE), ("alembic_version_pkc", "i", p.ROLE)
    ], "fresh metadata ownership")
    require(conn.execute(text("""
        SELECT attname,pg_catalog.format_type(atttypid,atttypmod),attnotnull
        FROM pg_catalog.pg_attribute WHERE attrelid='qb_migration.alembic_version'::regclass
            AND attnum>0 AND NOT attisdropped
    """)).tuples().all() == [("version_num", "character varying(32)", True)],
        "fresh metadata column")
    require(conn.execute(text("""
        SELECT conname,pg_catalog.pg_get_constraintdef(oid),convalidated,
               condeferrable,condeferred
        FROM pg_catalog.pg_constraint WHERE conrelid='qb_migration.alembic_version'::regclass
    """)).tuples().all() == [("alembic_version_pkc", "PRIMARY KEY (version_num)", True, False, False)],
        "fresh metadata key")
    require(not conn.execute(text("""
        SELECT EXISTS (
            SELECT 1 FROM pg_catalog.pg_namespace n
            CROSS JOIN LATERAL pg_catalog.aclexplode(COALESCE(n.nspacl,pg_catalog.acldefault('n',n.nspowner))) a
            WHERE n.nspname='qb_migration' AND a.grantee<>n.nspowner
            UNION ALL
            SELECT 1 FROM pg_catalog.pg_class c
            CROSS JOIN LATERAL pg_catalog.aclexplode(COALESCE(c.relacl,pg_catalog.acldefault('r',c.relowner))) a
            WHERE c.oid='qb_migration.alembic_version'::regclass AND a.grantee<>c.relowner
            UNION ALL
            SELECT 1 FROM pg_catalog.pg_attribute
            WHERE attrelid='qb_migration.alembic_version'::regclass AND attacl IS NOT NULL
        )
    """)).scalar_one(), "fresh metadata ACL")


def configure_transaction(conn):
    conn.execute(text("SET LOCAL search_path = pg_catalog, public"))
    conn.execute(text("SET LOCAL statement_timeout = '30s'"))
    conn.execute(text("SET LOCAL lock_timeout = '5s'"))


def _install(engine, marker, *, fault=False):
    baseline, successor = p.load_revision(), load_successor()
    expected_v1, expected_v2 = v1.load_contract(), v2.load_contract()
    # The read-only source contains only the two pinned revision files.
    require({file.name for file in PRODUCT.parent.glob("*.py")} ==
            {p.REVISION.name, PRODUCT.name}, "fresh revision inventory")
    scripts = ScriptDirectory(str(PRODUCT.parent.parent))
    require(scripts.get_heads() == [v2.REVISION], "fresh revision head")
    with engine.begin() as conn:
        configure_transaction(conn)
        identity(conn, marker)
        conn.execute(text(LOCK))
        identity(conn, marker)
        require(not conn.execute(text(p._EMPTY_SQL)).scalar_one(), "fresh target not empty")
        context = MigrationContext.configure(conn, opts={"version_table_schema": "qb_migration"})
        with Operations.context(context):
            baseline["upgrade"]()
        structure(conn, expected_v1, 297)
        conn.execute(text("CREATE SCHEMA qb_migration AUTHORIZATION qb_local_migrator"))
        conn.execute(text("REVOKE ALL ON SCHEMA qb_migration FROM PUBLIC"))
        context.stamp(scripts, "0001_baseline")
        metadata(conn, context, "0001_baseline")
        with Operations.context(context):
            successor["upgrade"]()
        structure(conn, expected_v2, 305)
        context.stamp(scripts, v2.REVISION)
        metadata(conn, context, v2.REVISION)
        conn.execute(text("COMMENT ON DATABASE quizblast_local IS 'qb-local-installed:0002_runtime_lock_columns'"))
        identity(conn, marker, installed=True)
        if fault:
            conn.execute(text("SELECT 1 / 0"))
            raise RuntimeError("fresh rollback injection not reached")


def _stage_acl(engine, marker, *, fault=False):
    from migration_integration.test_product_runtime_acl import verify_catalog
    data = GRANTS.read_bytes()
    require(hashlib.sha256(data).hexdigest() == GRANTS_DIGEST, "fresh ACL artifact integrity")
    # Only the two fixed synthetic identifiers change, never external input.
    sql = data.decode("utf-8").replace("qb_product_fresh", "quizblast_local").replace(
        "qb_test_product_runtime", "qb_local_runtime")
    with engine.begin() as conn:
        configure_transaction(conn)
        identity(conn, marker, installed=True)
        conn.execute(text(LOCK))
        identity(conn, marker, installed=True)
        structure(conn, v2.load_contract(), 305)
        metadata(conn, MigrationContext.configure(conn, opts={"version_table_schema": "qb_migration"}),
                 v2.REVISION)
        for statement in sql.split(";"):
            if statement.strip():
                conn.exec_driver_sql(statement)
        verify_catalog(conn, role="qb_local_runtime", owner=p.ROLE)
        require(conn.execute(text("""
            SELECT NOT rolcanlogin AND NOT rolcreatedb AND NOT rolsuper
                AND NOT rolcreaterole AND NOT rolinherit AND NOT rolreplication AND NOT rolbypassrls
            FROM pg_catalog.pg_roles WHERE rolname='qb_local_runtime'
        """)).scalar_one() is True, "runtime must remain NOLOGIN while staging")
        conn.execute(text("COMMENT ON DATABASE quizblast_local IS 'qb-local-acl-staged:0002_runtime_lock_columns'"))
        if fault:
            conn.execute(text("SELECT 1 / 0"))
            raise RuntimeError("fresh ACL rollback not reached")


def run(env, *, stage_acl=False):
    require(os.getenv('GITHUB_ACTIONS') == 'true'
            and os.getenv('RUNNER_ENVIRONMENT') == 'github-hosted'
            and env.get('QB_LOCAL_INSTALL_TARGET') == (v2.REVISION + '_acl' if stage_acl else v2.REVISION),
            'fresh V2 hosted mode required')
    url, marker = p.configuration([p.CONFIRM], env)
    engine = create_engine(url, poolclass=NullPool, hide_parameters=True,
                           connect_args={"connect_timeout": 5})
    try:
        # Controlled CI fault only, with explicit proof of rollback before the
        # normal install. No automatic retry of an unexpected failure.
        try:
            _install(engine, marker, fault=True)
        except DBAPIError as error:
            require(getattr(error.orig, "pgcode", None) == "22012", "fresh rollback fault")
        else:
            raise RuntimeError("fresh rollback not tested")
        with engine.begin() as conn:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            configure_transaction(conn)
            identity(conn, marker)
            require(not conn.execute(text(p._EMPTY_SQL)).scalar_one(), "fresh rollback residue")
        _install(engine, marker)
        try:
            _install(engine, marker)
        except RuntimeError as error:
            require(str(error) == "fresh V2 replay rejected", "fresh replay reason")
        else:
            raise RuntimeError("fresh replay accepted")
        with engine.begin() as conn:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            configure_transaction(conn)
            identity(conn, marker, installed=True)
            structure(conn, v2.load_contract(), 305)
            metadata(conn, MigrationContext.configure(conn, opts={"version_table_schema": "qb_migration"}),
                     v2.REVISION)
        if stage_acl:
            try:
                _stage_acl(engine, marker, fault=True)
            except DBAPIError as error:
                require(getattr(error.orig, "pgcode", None) == "22012", "fresh ACL rollback fault")
            else:
                raise RuntimeError("fresh ACL rollback not tested")
            with engine.begin() as conn:
                conn.execute(text("SET TRANSACTION READ ONLY"))
                configure_transaction(conn)
                identity(conn, marker, installed=True)
                metadata(conn, MigrationContext.configure(conn, opts={"version_table_schema": "qb_migration"}),
                         v2.REVISION)
            _stage_acl(engine, marker)
            with engine.begin() as conn:
                conn.execute(text("SET TRANSACTION READ ONLY"))
                configure_transaction(conn)
                require(conn.execute(text("""
                    SELECT pg_catalog.shobj_description(d.oid,'pg_database')=:marker
                           AND NOT r.rolcanlogin
                    FROM pg_catalog.pg_database d CROSS JOIN pg_catalog.pg_roles r
                    WHERE d.datname=current_database() AND r.rolname='qb_local_runtime'
                """), {"marker": ACL_MARKER}).scalar_one() is True, "fresh ACL marker")
                from migration_integration.test_product_runtime_acl import verify_catalog
                verify_catalog(conn, role="qb_local_runtime", owner=p.ROLE)
            print("FRESH_ACL_WORKER: PASS (V2 305/305, exact ACL staged, rollback, runtime NOLOGIN)")
        else:
            print("FRESH_VERSIONED_WORKER: PASS (atomic V1/V2, rollback, repeat rejection, 305/305, runtime NOLOGIN)")
    finally:
        engine.dispose()
