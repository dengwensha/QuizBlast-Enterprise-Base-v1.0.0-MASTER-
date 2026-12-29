"""A04-S01: CI-only atomic fresh baseline + Alembic stamp, never product runner."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from migration_integration.runner import configuration, load_revision, REVISION, DIGEST, TEST_ENV
from migrations.validation.postgres_inspector import QUERIES
from migrations.validation.quizblast_profile import load_contract, validate
import hashlib

DB = "qb_revision_test"
ROLE = "qb_test_migrator"
SCHEMA = "qb_migration"


def inventory(conn):
    return {name: [dict(row) for row in conn.execute(text(sql)).mappings()]
            for name, sql in QUERIES.items()}


def check_identity(conn, marker):
    row = conn.execute(text("""
        SELECT current_database(), current_user, session_user,
               current_setting('server_version_num')::integer,
               pg_catalog.shobj_description(d.oid,'pg_database'),
               pg_catalog.pg_get_userbyid(d.datdba),
               pg_catalog.inet_server_addr() IS NOT NULL,
               r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls,
               EXISTS(SELECT 1 FROM pg_catalog.pg_auth_members m WHERE m.member=r.oid)
        FROM pg_catalog.pg_database d
        JOIN pg_catalog.pg_roles r ON r.rolname=current_user
        WHERE d.datname=current_database()
    """)).one()
    if (tuple(row[:3]) != (DB, ROLE, ROLE) or row[3] // 10000 != 16
            or tuple(row[4:]) != ("qb-revision-test:" + marker, ROLE, True, False, False)):
        raise RuntimeError("A04-S01 isolated revision target rejected")


class AtomicStampTests(unittest.TestCase):
    def setUp(self):
        url, self.marker = configuration()
        self.engine = create_engine(url.set(database=DB), poolclass=NullPool,
                                    hide_parameters=True, connect_args={"connect_timeout": 5,
                                                                        "sslmode": "disable"})
        self.addCleanup(self.engine.dispose)
        self.expected = load_contract()

    def guard(self, conn):
        conn.execute(text("SET LOCAL statement_timeout = '30s'"))
        conn.execute(text("SET LOCAL lock_timeout = '5s'"))
        conn.execute(text("SET LOCAL search_path = pg_catalog, public"))
        check_identity(conn, self.marker)

    def check_empty(self, conn):
        self.assertEqual(conn.execute(text("""
            SELECT nspname FROM pg_catalog.pg_namespace
            WHERE nspname NOT LIKE 'pg_%' AND nspname <> 'information_schema'
            ORDER BY nspname
        """)).scalars().all(), ["public"])
        self.assertEqual(conn.execute(text("""
            SELECT count(*) FROM pg_catalog.pg_class c
            JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname='public'
        """)).scalar_one(), 0)
        self.assertEqual(conn.execute(text("""
            SELECT count(*) FROM pg_catalog.pg_proc p
            JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
            WHERE n.nspname='public'
        """)).scalar_one(), 0)

    def check_structure(self, conn):
        result = validate(self.expected, inventory(conn))
        self.assertTrue(result.passed)
        self.assertEqual(result.matched, 297)

    def check_metadata(self, conn):
        self.assertEqual(conn.execute(text("""
            SELECT pg_catalog.pg_get_userbyid(nspowner)
            FROM pg_catalog.pg_namespace WHERE nspname='qb_migration'
        """)).scalar_one(), ROLE)
        self.assertEqual(conn.execute(text("""
            SELECT c.relname, c.relkind::text, pg_catalog.pg_get_userbyid(c.relowner)
            FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname='qb_migration' ORDER BY c.relname
        """)).tuples().all(), [("alembic_version", "r", ROLE), ("alembic_version_pkc", "i", ROLE)])
        self.assertEqual(conn.execute(text("""
            SELECT a.attname, pg_catalog.format_type(a.atttypid,a.atttypmod),
                   a.attnotnull, a.attidentity::text, a.attgenerated::text
            FROM pg_catalog.pg_attribute a
            WHERE a.attrelid='qb_migration.alembic_version'::regclass
              AND a.attnum>0 AND NOT a.attisdropped
        """)).tuples().all(), [("version_num", "character varying(32)", True, "", "")])
        self.assertEqual(conn.execute(text("""
            SELECT conname, contype::text, pg_catalog.pg_get_constraintdef(oid),
                   convalidated, condeferrable, condeferred
            FROM pg_catalog.pg_constraint
            WHERE conrelid='qb_migration.alembic_version'::regclass
        """)).tuples().all(), [("alembic_version_pkc", "p", "PRIMARY KEY (version_num)",
                                  True, False, False)])
        self.assertEqual(conn.execute(text("""
            SELECT count(*) FROM pg_catalog.pg_attrdef
            WHERE adrelid='qb_migration.alembic_version'::regclass
        """)).scalar_one(), 0)
        self.assertFalse(conn.execute(text("""
            SELECT EXISTS (
              SELECT 1 FROM pg_catalog.pg_namespace n
              CROSS JOIN LATERAL pg_catalog.aclexplode(
                COALESCE(n.nspacl,pg_catalog.acldefault('n',n.nspowner))) a
              WHERE n.nspname='qb_migration' AND a.grantee<>n.nspowner
              UNION ALL
              SELECT 1 FROM pg_catalog.pg_class c
              CROSS JOIN LATERAL pg_catalog.aclexplode(
                COALESCE(c.relacl,pg_catalog.acldefault('r',c.relowner))) a
              WHERE c.oid='qb_migration.alembic_version'::regclass AND a.grantee<>c.relowner
              UNION ALL
              SELECT 1 FROM pg_catalog.pg_attribute
              WHERE attrelid='qb_migration.alembic_version'::regclass AND attacl IS NOT NULL
              UNION ALL
              SELECT 1 FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
              WHERE n.nspname='qb_migration'
              UNION ALL
              SELECT 1 FROM pg_catalog.pg_trigger
              WHERE tgrelid='qb_migration.alembic_version'::regclass
            )
        """)).scalar_one())
        self.assertEqual(conn.execute(text("SELECT version_num FROM qb_migration.alembic_version"))
                         .scalars().all(), ["0001_baseline"])
        context = MigrationContext.configure(conn, opts={"version_table_schema": SCHEMA})
        self.assertEqual(context.get_current_heads(), ("0001_baseline",))

    def stamp_fresh(self, fail=False):
        revision = load_revision()
        data = REVISION.read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(), DIGEST)
        with TemporaryDirectory(prefix="qb-revision-s01-") as root:
            scripts = Path(root)
            (scripts / "versions").mkdir()
            (scripts / "versions" / REVISION.name).write_bytes(data)
            (scripts / "env.py").write_text(TEST_ENV.replace("qb_test_version", SCHEMA),
                                            encoding="utf-8")
            config = Config()
            config.set_main_option("script_location", str(scripts))
            with self.engine.begin() as conn:
                self.guard(conn)
                conn.execute(text("SELECT pg_catalog.pg_advisory_xact_lock(62060503)"))
                check_identity(conn, self.marker)
                self.check_empty(conn)
                with Operations.context(MigrationContext.configure(conn)):
                    revision["upgrade"]()
                self.check_structure(conn)
                conn.execute(text("CREATE SCHEMA qb_migration AUTHORIZATION qb_test_migrator"))
                conn.execute(text("REVOKE ALL ON SCHEMA qb_migration FROM PUBLIC"))
                config.attributes["connection"] = conn
                command.stamp(config, "0001_baseline")
                self.assertTrue(conn.in_transaction())
                self.check_structure(conn)
                self.check_metadata(conn)
                if fail:
                    conn.execute(text("SELECT 1 / 0"))
                    self.fail("A04-S01 fault not reached")

    def test_atomic_stamp(self):
        with self.engine.begin() as conn:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            self.guard(conn)
            self.check_empty(conn)
            before = inventory(conn)
        with self.assertRaises(DBAPIError) as caught:
            self.stamp_fresh(fail=True)
        self.assertEqual(caught.exception.orig.pgcode, "22012")
        with self.engine.begin() as conn:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            self.guard(conn)
            self.check_empty(conn)
            self.assertTrue(validate(before, inventory(conn)).passed)
        print("PASS A04-S01: real post-stamp SQL fault rolled back baseline and metadata")
        self.stamp_fresh()
        with self.engine.begin() as conn:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            self.guard(conn)
            self.check_structure(conn)
            self.check_metadata(conn)
        print("PASS A04-S01: atomic baseline plus exact Alembic stamp, public 297/297")
        with self.assertRaises(AssertionError):
            self.stamp_fresh()
        with self.engine.begin() as conn:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            self.guard(conn)
            self.check_structure(conn)
            self.check_metadata(conn)
        print("PASS A04-S01: repeated initialization rejected; committed structure/version unchanged")


if __name__ == "__main__":
    unittest.main()
