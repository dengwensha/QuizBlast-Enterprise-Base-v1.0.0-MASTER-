"""A04-S02: CI-only narrow runtime revision read and negative ACL evidence."""
import os
import re
import sys

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from migration_integration.test_atomic_stamp import DB, ROLE as OWNER

ROLE = "qb_test_revision_runtime"
MODES = {"valid", "missing", "write", "public", "wrong", "empty", "multiple"}


class Rejected(RuntimeError):
    pass


def require(condition, label):
    if not condition:
        raise Rejected(label)


def configuration():
    require(os.getenv("GITHUB_ACTIONS") == "true" and
            os.getenv("RUNNER_ENVIRONMENT") == "github-hosted" and
            os.getenv("QB_PHYSICAL_TEST") == "1", "hosted CI only")
    require(not {"DATABASE_URL", "MIGRATION_DB_URL", "SCHEMA_VALIDATION_DB_URL",
                 "QB_TEST_PASSWORD", "QB_OPERATOR_DATABASE_URL", "QB_LOCAL_MIGRATOR_PASSWORD"}
            .intersection(os.environ) and not any(k.startswith("PG") for k in os.environ),
            "unexpected credential or connection setting")
    password = os.environ.get("QB_REVISION_RUNTIME_PASSWORD", "")
    marker = os.environ.get("QB_TEST_MARKER", "")
    port = os.environ.get("QB_TEST_PORT", "")
    require(all(re.fullmatch(r"[0-9a-f]{64}", v) for v in (password, marker))
            and password != marker and re.fullmatch(r"[0-9]{1,5}", port)
            and 1024 <= int(port) <= 65535, "invalid fixture configuration")
    return URL.create("postgresql+psycopg2", username=ROLE, password=password,
                      host="127.0.0.1", port=int(port), database=DB), marker


def identity(conn, marker):
    row = conn.execute(text("""
        SELECT current_database(), current_user, session_user,
               current_setting('server_version_num')::int,
               pg_catalog.shobj_description(d.oid,'pg_database'),
               pg_catalog.pg_get_userbyid(d.datdba),
               pg_catalog.inet_server_addr() IS NOT NULL,
               r.rolcanlogin, r.rolinherit,
               r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls,
               EXISTS(SELECT 1 FROM pg_catalog.pg_auth_members m WHERE m.member=r.oid),
               pg_catalog.has_database_privilege(current_user,d.oid,'CONNECT'),
               pg_catalog.has_database_privilege(current_user,d.oid,'CONNECT WITH GRANT OPTION'),
               pg_catalog.has_database_privilege(current_user,d.oid,'CREATE'),
               pg_catalog.has_database_privilege(current_user,d.oid,'TEMP')
        FROM pg_catalog.pg_database d JOIN pg_catalog.pg_roles r ON r.rolname=current_user
        WHERE d.datname=current_database()
    """)).one()
    require(tuple(row[:3]) == (DB, ROLE, ROLE) and row[3] // 10000 == 16
            and tuple(row[4:]) == ("qb-revision-test:" + marker, OWNER, True, True,
                                   False, False, False, True, False, False, False),
            "identity")


def verify(engine, marker):
    with engine.begin() as conn:
        conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        conn.execute(text("SET LOCAL statement_timeout = '10s'"))
        conn.execute(text("SET LOCAL lock_timeout = '5s'"))
        conn.execute(text("SET LOCAL search_path = pg_catalog"))
        identity(conn, marker)
        schemas = conn.execute(text("""
            SELECT nspname, pg_catalog.pg_get_userbyid(nspowner),
                   pg_catalog.has_schema_privilege(current_user,oid,'USAGE'),
                   pg_catalog.has_schema_privilege(current_user,oid,'USAGE WITH GRANT OPTION'),
                   pg_catalog.has_schema_privilege(current_user,oid,'CREATE')
            FROM pg_catalog.pg_namespace WHERE nspname IN ('public','qb_migration')
            ORDER BY nspname
        """)).tuples().all()
        require(len(schemas) == 2 and schemas[0][0] == "public" and
                tuple(schemas[0][2:]) == (False, False, False) and
                tuple(schemas[1]) == ("qb_migration", OWNER, True, False, False), "schema ACL")
        require(conn.execute(text("""
            SELECT pg_catalog.pg_get_userbyid(a.grantee), a.privilege_type, a.is_grantable
            FROM pg_catalog.pg_namespace n
            CROSS JOIN LATERAL pg_catalog.aclexplode(n.nspacl) a
            WHERE n.nspname='qb_migration' AND a.grantee<>n.nspowner
        """)).tuples().all() == [(ROLE, "USAGE", False)], "schema direct ACL")
        require(conn.execute(text("""
            SELECT c.relname, c.relkind::text, pg_catalog.pg_get_userbyid(c.relowner)
            FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname='qb_migration' ORDER BY c.relname
        """)).tuples().all() == [("alembic_version","r",OWNER),("alembic_version_pkc","i",OWNER)],
                "metadata inventory")
        acl = conn.execute(text("""
            SELECT pg_catalog.pg_get_userbyid(a.grantee), a.privilege_type, a.is_grantable
            FROM pg_catalog.pg_class c
            CROSS JOIN LATERAL pg_catalog.aclexplode(c.relacl) a
            WHERE c.oid='qb_migration.alembic_version'::regclass AND a.grantee<>c.relowner
        """)).tuples().all()
        require(acl == [(ROLE, "SELECT", False)], "metadata direct ACL")
        privileges = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")
        for privilege in privileges:
            actual = conn.execute(text("""
                SELECT pg_catalog.has_table_privilege(current_user,'qb_migration.alembic_version',:p),
                       pg_catalog.has_table_privilege(current_user,'qb_migration.alembic_version',:g)
            """), {"p": privilege, "g": privilege + " WITH GRANT OPTION"}).one()
            require(tuple(actual) == (privilege == "SELECT", False), "metadata effective ACL")
        cols = conn.execute(text("""
            SELECT attname, pg_catalog.format_type(atttypid,atttypmod), attnotnull,
                   attidentity::text, attgenerated::text, attacl IS NULL
            FROM pg_catalog.pg_attribute WHERE attrelid='qb_migration.alembic_version'::regclass
                AND attnum>0 AND NOT attisdropped
        """)).tuples().all()
        require(cols == [("version_num","character varying(32)",True,"","",True)], "metadata columns")
        for privilege in ("SELECT","INSERT","UPDATE","REFERENCES"):
            actual = conn.execute(text("""
                SELECT pg_catalog.has_column_privilege(current_user,'qb_migration.alembic_version',
                    'version_num',:p),
                    pg_catalog.has_column_privilege(current_user,'qb_migration.alembic_version',
                    'version_num',:g)
            """), {"p":privilege, "g":privilege+" WITH GRANT OPTION"}).one()
            require(tuple(actual) == (privilege == "SELECT", False), "metadata column ACL")
        require(conn.execute(text("""
            SELECT conname, contype::text, pg_catalog.pg_get_constraintdef(oid),
                   convalidated, condeferrable, condeferred
            FROM pg_catalog.pg_constraint
            WHERE conrelid='qb_migration.alembic_version'::regclass
        """)).tuples().all() == [("alembic_version_pkc","p","PRIMARY KEY (version_num)",True,False,False)],
                "metadata primary key")
        require(not conn.execute(text("""
            SELECT EXISTS (
                SELECT 1 FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
                WHERE n.nspname='qb_migration'
                UNION ALL SELECT 1 FROM pg_catalog.pg_trigger
                WHERE tgrelid='qb_migration.alembic_version'::regclass
                UNION ALL SELECT 1 FROM pg_catalog.pg_attrdef
                WHERE adrelid='qb_migration.alembic_version'::regclass
            )
        """)).scalar_one(), "metadata extra objects")
        require(conn.execute(text("SELECT version_num FROM qb_migration.alembic_version"))
                .scalars().all() == ["0001_baseline"], "revision state")


def denied(engine, marker):
    for sql in (
        "UPDATE qb_migration.alembic_version SET version_num='forbidden'",
        "INSERT INTO qb_migration.alembic_version VALUES ('forbidden')",
        "DELETE FROM qb_migration.alembic_version",
        "TRUNCATE qb_migration.alembic_version",
        "SELECT version_num FROM qb_migration.alembic_version FOR UPDATE",
        "ALTER TABLE qb_migration.alembic_version ADD COLUMN forbidden int",
        "DROP TABLE qb_migration.alembic_version",
        "CREATE TABLE qb_migration.forbidden(id int)",
        "CREATE TEMP TABLE forbidden(id int)",
        "CREATE SCHEMA forbidden",
        "SELECT count(*) FROM public.users",
        "SET ROLE qb_test_migrator",
    ):
        with engine.connect() as conn:
            tx = conn.begin()
            try:
                identity(conn, marker)
                try:
                    conn.execute(text(sql))
                except DBAPIError as error:
                    require(getattr(error.orig, "pgcode", None) == "42501", "unexpected denial SQLSTATE")
                else:
                    raise Rejected("forbidden runtime operation allowed")
            finally:
                tx.rollback()


def main():
    require(len(sys.argv) == 2 and sys.argv[1] in MODES, "invalid test mode")
    mode = sys.argv[1]
    url, marker = configuration()
    engine = create_engine(url, poolclass=NullPool, hide_parameters=True,
                           connect_args={"connect_timeout":5, "sslmode":"disable"})
    try:
        if mode == "valid":
            verify(engine, marker)
            denied(engine, marker)
            verify(engine, marker)
            print("PASS A04-S02: exact revision read; 12 prohibited runtime operations denied 42501")
        else:
            expected = {"missing":"metadata direct ACL","write":"metadata direct ACL",
                        "public":"schema direct ACL","wrong":"revision state",
                        "empty":"revision state","multiple":"revision state"}[mode]
            for _ in range(2):
                try:
                    verify(engine, marker)
                except Rejected as error:
                    require(str(error) == expected, "unexpected fault rejection")
                else:
                    raise Rejected("injected fault accepted")
            print("PASS A04-S02: rejected " + mode + " twice without repair")
    finally:
        engine.dispose()


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("A04_S02_FAILURE:" + type(error).__name__)
        sys.exit(1)
