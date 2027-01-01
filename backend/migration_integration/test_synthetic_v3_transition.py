"""A07-07-S02: isolated PostgreSQL 16 transition from product V2 to synthetic V3."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from migration_integration import synthetic_v3_contract as v3
from migration_integration import test_atomic_stamp as atomic
from migration_integration import test_product_successor as product
from migration_integration import test_synthetic_successor as synthetic
from migration_integration.runner import configuration, TEST_ENV, IsolationError
from migrations.validation import quizblast_profile as v1, quizblast_successor as v2

DB = "qb_schema_package_test"
OWNER = "qb_test_migrator"
MARK = "qb-schema-package-test:"
NEW_RELATIONS = {v3.TABLE, v3.TABLE + "_pkey"}
LOCK = "SELECT pg_catalog.pg_advisory_xact_lock(62060503)"


class SourceRevisionMismatch(RuntimeError):
    """Reject replay and any other non-V2 source before DDL."""


class SyntheticV3TransitionTests(unittest.TestCase):
    def setUp(self):
        url, self.marker = configuration()
        self.baseline = v2.load_contract()
        self.successor = v3.expected_contract()
        self.blobs = v3.package_bytes()
        self.engine = create_engine(url.set(database=DB), poolclass=NullPool,
                                    hide_parameters=True,
                                    connect_args={"connect_timeout": 5, "sslmode": "disable"})
        self.addCleanup(self.engine.dispose)
        tmp = TemporaryDirectory(prefix="qb-v3-transition-")
        self.addCleanup(tmp.cleanup)
        self.scripts = Path(tmp.name)
        (self.scripts / "versions").mkdir()
        for src in (v3.BASELINE, v3.SUCCESSOR, v3.FIXTURE):
            (self.scripts / "versions" / src.name).write_bytes(self.blobs[src])
        (self.scripts / "env.py").write_text(TEST_ENV.replace("qb_test_version", "qb_migration"),
                                              encoding="utf-8")
        chain = ScriptDirectory(str(self.scripts))
        self.assertEqual(chain.get_heads(), [v3.REVISION])
        self.assertEqual([r.revision for r in chain.walk_revisions()],
                         [v3.REVISION, v3.PREDECESSOR, "0001_baseline"])

    def guard(self, conn):
        conn.execute(text("SET LOCAL statement_timeout = '30s'"))
        conn.execute(text("SET LOCAL lock_timeout = '5s'"))
        conn.execute(text("SET LOCAL search_path = pg_catalog, public"))
        row = conn.execute(text("""
            SELECT current_database(), current_user, session_user,
                   current_setting('server_version_num')::integer,
                   pg_catalog.shobj_description(d.oid,'pg_database'),
                   pg_catalog.pg_get_userbyid(d.datdba),
                   pg_catalog.inet_server_addr() IS NOT NULL,
                   r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls,
                   EXISTS(SELECT 1 FROM pg_catalog.pg_auth_members m WHERE m.member=r.oid)
            FROM pg_catalog.pg_database d JOIN pg_catalog.pg_roles r ON r.rolname=current_user
            WHERE d.datname=current_database()
        """)).one()
        if (tuple(row[:3]) != (DB, OWNER, OWNER) or row[3] // 10000 != 16
                or tuple(row[4:]) != (MARK + self.marker, OWNER, True, False, False)):
            raise IsolationError("A07-07-S02 isolated target rejected")

    def lock(self, conn):
        self.guard(conn)
        conn.execute(text(LOCK))
        self.guard(conn)

    def config(self, conn):
        cfg = Config()
        cfg.set_main_option("script_location", str(self.scripts))
        cfg.attributes["connection"] = conn
        return cfg

    def revision(self, conn):
        return synthetic.SyntheticSuccessorTests.revision(self, conn)

    def structure(self, conn, expected, count):
        actual = atomic.inventory(conn)
        result = v1.validate(expected, actual)
        self.assertTrue(result.passed)
        self.assertEqual(result.matched, count)
        if count == 310:
            self.assertFalse(v2.validate(actual).passed)

    def state(self, conn, after=False):
        # Reuse prior evidence collector; V2 has no qb_revision_probe column.
        rows, seq, acl, schemas, columns = synthetic.SyntheticSuccessorTests.snapshot(self, conn)
        if after:
            added = [r for r in acl if r[0] == "public" and r[1] in NEW_RELATIONS]
            self.assertEqual(set(added), {
                ("public", v3.TABLE, "r", OWNER, ""),
                ("public", v3.TABLE + "_pkey", "i", OWNER, ""),
            })
            acl = [r for r in acl if not (r[0] == "public" and r[1] in NEW_RELATIONS)]
            self.assertEqual(conn.execute(text(
                "SELECT count(*) FROM public.qb_ci_revision_probe")).scalar_one(), 0)
        else:
            self.assertFalse(any(r[0] == "public" and r[1] in NEW_RELATIONS for r in acl))
        db_acl = conn.execute(text("""
            SELECT COALESCE(datacl::text,'') FROM pg_catalog.pg_database
            WHERE datname=current_database()
        """)).scalar_one()
        defaults = conn.execute(text("""
            SELECT defaclrole, defaclnamespace, defaclobjtype, defaclacl::text
            FROM pg_catalog.pg_default_acl ORDER BY 1,2,3
        """)).tuples().all()
        metadata = conn.execute(text("""
            SELECT a.attname, pg_catalog.format_type(a.atttypid,a.atttypmod),
                   a.attnotnull, a.attidentity::text, a.attgenerated::text
            FROM pg_catalog.pg_attribute a WHERE a.attrelid='qb_migration.alembic_version'::regclass
              AND a.attnum>0 AND NOT a.attisdropped ORDER BY a.attnum
        """)).tuples().all()
        # No change to any existing table row, sequence, owner or ACL, including
        # the narrow version-read grant. Version contents are checked separately.
        return rows, seq, acl, schemas, columns, db_acl, defaults, metadata

    def initialize_v2(self):
        with self.engine.begin() as conn:
            self.lock(conn)
            atomic.AtomicStampTests.check_empty(self, conn)
            conn.execute(text("CREATE SCHEMA qb_migration AUTHORIZATION qb_test_migrator"))
            conn.execute(text("REVOKE ALL ON SCHEMA qb_migration FROM PUBLIC"))
            command.upgrade(self.config(conn), "0001_baseline")
            self.structure(conn, v1.load_contract(), 297)
            atomic.AtomicStampTests.check_metadata(self, conn)
            command.upgrade(self.config(conn), v3.PREDECESSOR)
            self.structure(conn, self.baseline, 305)
            self.assertEqual(self.revision(conn), (v3.PREDECESSOR,))
            product.ProductSuccessorTests.seed_full(self, conn, False)
            # Apply the exact pinned V2 grants, changing only the two explicit
            # database identifiers to the independently verified test database.
            grants = self.blobs[v3.V2_GRANTS].decode("utf-8")
            self.assertEqual(grants.count("ON DATABASE qb_product_fresh "), 2)
            grants = grants.replace("ON DATABASE qb_product_fresh ", "ON DATABASE " + DB + " ")
            for statement in grants.split(";"):
                statement = statement.strip()
                if statement:
                    conn.execute(text(statement))
            self.assertTrue(conn.execute(text("""
                SELECT pg_catalog.has_table_privilege('qb_test_product_runtime',
                         'qb_migration.alembic_version','SELECT')
                   AND pg_catalog.has_column_privilege('qb_test_product_runtime',
                         'public.quizzes','qb_lock_constant','UPDATE')
            """)).scalar_one())
            snapshot = self.state(conn)
            self.assertGreater(sum(len(values) for values in snapshot[0].values()), 0)
            return snapshot

    def check(self, snapshot, after=False):
        with self.engine.begin() as conn:
            conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            self.guard(conn)
            self.structure(conn, self.successor if after else self.baseline, 310 if after else 305)
            self.assertEqual(self.revision(conn), (v3.REVISION if after else v3.PREDECESSOR,))
            self.assertEqual(self.state(conn, after), snapshot)

    def migrate(self, snapshot, fault=None):
        with self.engine.begin() as conn:
            self.lock(conn)
            if self.revision(conn) != (v3.PREDECESSOR,):
                raise SourceRevisionMismatch("Synthetic transition requires exact V2")
            self.structure(conn, self.baseline, 305)
            self.assertEqual(self.state(conn), snapshot)
            hits = []

            @event.listens_for(conn, "after_cursor_execute")
            def track(connection, cursor, statement, parameters, context, executemany):
                if statement.startswith("CREATE TABLE public.qb_ci_revision_probe "):
                    hits.append(statement)
                    if fault == "ddl":
                        cursor.execute("SELECT 1 / 0")

            try:
                command.upgrade(self.config(conn), v3.REVISION)
                self.assertEqual(len(hits), 1)
                self.assertTrue(conn.in_transaction())
                self.structure(conn, self.successor, 310)
                self.assertEqual(self.revision(conn), (v3.REVISION,))
                self.assertEqual(self.state(conn, after=True), snapshot)
                if fault == "version":
                    conn.execute(text("SELECT 1 / 0"))
                self.assertIsNone(fault, "Fault injection was not reached")
            finally:
                event.remove(conn, "after_cursor_execute", track)

    def test_v2_to_v3_and_rollback(self):
        snapshot = self.initialize_v2()
        self.check(snapshot)
        for fault in ("ddl", "version"):
            with self.assertRaises(DBAPIError) as caught:
                self.migrate(snapshot, fault)
            self.assertEqual(caught.exception.orig.pgcode, "22012")
            self.check(snapshot)
            print("PASS A07-07-S02: fault after " + fault + "; exact V2 305/305 and data/version/ACL restored")
        self.migrate(snapshot)
        self.check(snapshot, after=True)
        print("PASS A07-07-S02: committed synthetic V3 310/310, V2 contract rejects V3, prior data/ACL preserved")
        with self.assertRaises(SourceRevisionMismatch):
            self.migrate(snapshot)
        self.check(snapshot, after=True)
        print("PASS A07-07-S02: replay rejected; committed V3 unchanged")


if __name__ == "__main__":
    unittest.main()
