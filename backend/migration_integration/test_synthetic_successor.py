"""A04-S03: synthetic Alembic 0002 forward transition and rollback evidence."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from migration_integration.runner import configuration, load_revision, REVISION, DIGEST, TEST_ENV
from migration_integration.test_atomic_stamp import DB, SCHEMA, check_identity, inventory
from migrations.validation.quizblast_profile import load_contract, validate, DIGEST as BASELINE_DIGEST

FIXTURES = Path(__file__).resolve().parent / "revision_fixtures"
SUCCESSOR = FIXTURES / "0002_test.py"
DELTA = FIXTURES / "schema_delta_0002_test.json"
SUCCESSOR_DIGEST = "3bf8149889dda09a870604fc219789656843f4dc74841fe20235414fd4f4e647"
DELTA_DIGEST = "ec98a27363a1d3d44698e6b354ed0de1e53ba964fb498f9662dc67ccc0e3f589"
DDL = "ALTER TABLE public.users ADD COLUMN qb_revision_probe boolean"


def pinned(path, digest):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise RuntimeError("Synthetic artifact integrity mismatch")
    return data


def expected_successor():
    # Independent reviewable delta, never derived from observed database output.
    delta = json.loads(pinned(DELTA, DELTA_DIGEST))
    if (set(delta) != {"contract_id","baseline_digest","expected_matches","add_column"}
            or delta["contract_id"] != "QB-SBC-TEST-0002"
            or delta["baseline_digest"] != BASELINE_DIGEST or delta["expected_matches"] != 298):
        raise RuntimeError("Synthetic delta contract rejected")
    expected = load_contract()
    expected["columns"].append(delta["add_column"])
    if validate(expected, expected).matched != 298:
        raise RuntimeError("Synthetic delta size rejected")
    return expected


class SyntheticSuccessorTests(unittest.TestCase):
    def setUp(self):
        url, self.marker = configuration()
        self.engine = create_engine(url.set(database=DB), poolclass=NullPool,
                                    hide_parameters=True, connect_args={"connect_timeout":5,
                                                                        "sslmode":"disable"})
        self.addCleanup(self.engine.dispose)
        self.baseline = load_contract()
        self.successor = expected_successor()

    def guard(self, conn):
        conn.execute(text("SET LOCAL statement_timeout = '30s'"))
        conn.execute(text("SET LOCAL lock_timeout = '5s'"))
        conn.execute(text("SET LOCAL search_path = pg_catalog, public"))
        check_identity(conn, self.marker)

    def structure(self, conn, expected, count):
        result = validate(expected, inventory(conn))
        self.assertTrue(result.passed)
        self.assertEqual(result.matched, count)

    def revision(self, conn):
        ctx = MigrationContext.configure(conn, opts={"version_table_schema":SCHEMA})
        rows = tuple(conn.execute(text("SELECT version_num FROM qb_migration.alembic_version")).scalars())
        self.assertEqual(ctx.get_current_heads(), rows)
        return rows

    def snapshot(self, conn):
        # All baseline tables and sequences, not just the three populated tables.
        rows = {}
        for table in sorted(r["table_name"] for r in self.baseline["tables"]):
            rows[table] = conn.execute(text(
                f"SELECT to_jsonb(t)-'qb_revision_probe' FROM public.{table} t "
                "ORDER BY (to_jsonb(t)-'qb_revision_probe')::text"
            )).scalars().all()
        sequences = {}
        for name in sorted(r["sequencename"] for r in self.baseline["sequences"]):
            sequences[name] = tuple(conn.execute(text(
                f"SELECT last_value,is_called FROM public.{name}"
            )).one())
        acl = conn.execute(text("""
            SELECT n.nspname,c.relname,c.relkind::text,pg_catalog.pg_get_userbyid(c.relowner),
                   COALESCE(c.relacl::text,'')
            FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname IN ('public','qb_migration') ORDER BY n.nspname,c.relname
        """)).tuples().all()
        schema_acl = conn.execute(text("""
            SELECT nspname,pg_catalog.pg_get_userbyid(nspowner),COALESCE(nspacl::text,'')
            FROM pg_catalog.pg_namespace WHERE nspname IN ('public','qb_migration') ORDER BY nspname
        """)).tuples().all()
        column_acl = conn.execute(text("""
            SELECT n.nspname,c.relname,a.attname,a.attacl::text
            FROM pg_catalog.pg_attribute a JOIN pg_catalog.pg_class c ON c.oid=a.attrelid
            JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname IN ('public','qb_migration') AND a.attnum>0
                AND NOT a.attisdropped AND a.attacl IS NOT NULL
            ORDER BY n.nspname,c.relname,a.attname
        """)).tuples().all()
        return rows,sequences,acl,schema_acl,column_acl

    def seed(self):
        with self.engine.begin() as conn:
            self.guard(conn)
            self.structure(conn,self.baseline,297)
            self.assertEqual(self.revision(conn), ("0001_baseline",))
            self.assertTrue(all(not rows for rows in self.snapshot(conn)[0].values()))
            email = "a04-s03-synthetic@test"
            conn.execute(text("INSERT INTO public.users(email,password_hash) VALUES (:e,'synthetic')"),{"e":email})
            quiz = conn.execute(text("INSERT INTO public.quizzes(title,owner_email) VALUES ('Revision fixture',:e) RETURNING id"),{"e":email}).scalar_one()
            conn.execute(text("""
                INSERT INTO public.questions(quiz_id,question,option1,option2,option3,option4,correct,time)
                VALUES (:id,'Synthetic?','A','B','C','D',0,15)
            """),{"id":quiz})
            result = self.snapshot(conn)
            self.assertEqual(sum(len(v) for v in result[0].values()),3)
            return result

    def check_state(self, snapshot, *, successor=False):
        with self.engine.begin() as conn:
            conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            self.guard(conn)
            self.structure(conn,self.successor if successor else self.baseline,298 if successor else 297)
            self.assertEqual(self.revision(conn), ("0002_test" if successor else "0001_baseline",))
            self.assertEqual(self.snapshot(conn), snapshot)
            if successor:
                self.assertEqual(conn.execute(text("SELECT count(*) FROM public.users WHERE qb_revision_probe IS NOT NULL")).scalar_one(),0)

    def migrate(self, snapshot, fault=None):
        load_revision()
        baseline_data = pinned(REVISION,DIGEST)
        successor_data = pinned(SUCCESSOR,SUCCESSOR_DIGEST)
        with TemporaryDirectory(prefix="qb-revision-s03-") as root:
            scripts = Path(root)
            (scripts/"versions").mkdir()
            (scripts/"versions"/REVISION.name).write_bytes(baseline_data)
            (scripts/"versions"/SUCCESSOR.name).write_bytes(successor_data)
            (scripts/"env.py").write_text(TEST_ENV.replace("qb_test_version",SCHEMA),encoding="utf-8")
            config = Config()
            config.set_main_option("script_location",str(scripts))
            chain = ScriptDirectory.from_config(config)
            self.assertEqual(chain.get_heads(),["0002_test"])
            self.assertEqual(chain.get_revision("0002_test").down_revision,"0001_baseline")
            with self.engine.begin() as conn:
                self.guard(conn)
                conn.execute(text("SELECT pg_catalog.pg_advisory_xact_lock(62060503)"))
                check_identity(conn,self.marker)
                self.assertEqual(self.revision(conn),("0001_baseline",))
                self.structure(conn,self.baseline,297)
                self.assertEqual(self.snapshot(conn),snapshot)
                config.attributes["connection"] = conn
                hits = []

                @event.listens_for(conn,"after_cursor_execute")
                def track(connection,cursor,statement,parameters,context,executemany):
                    if statement == DDL:
                        hits.append(statement)
                        if fault == "ddl":
                            cursor.execute("SELECT 1 / 0")

                try:
                    command.upgrade(config,"0002_test")
                    self.assertEqual(len(hits),1)
                    self.structure(conn,self.successor,298)
                    self.assertEqual(self.revision(conn),("0002_test",))
                    self.assertEqual(self.snapshot(conn),snapshot)
                    if fault == "version":
                        conn.execute(text("SELECT 1 / 0"))
                    self.assertIsNone(fault,"fault injection not reached")
                finally:
                    event.remove(conn,"after_cursor_execute",track)

    def test_forward_and_rollback(self):
        snapshot = self.seed()
        self.check_state(snapshot)
        for fault in ("ddl","version"):
            with self.subTest(fault=fault):
                with self.assertRaises(DBAPIError) as caught:
                    self.migrate(snapshot,fault)
                self.assertEqual(caught.exception.orig.pgcode,"22012")
                self.check_state(snapshot)
                print("PASS A04-S03: fault after " + fault + "; 297/297, version, all rows/sequences and ACL unchanged")
        self.migrate(snapshot)
        self.check_state(snapshot,successor=True)
        print("PASS A04-S03: real 0001 to synthetic 0002; independent 298/298; all rows/sequences and ACL unchanged")
        with self.assertRaises(AssertionError):
            self.migrate(snapshot)
        self.check_state(snapshot,successor=True)
        print("PASS A04-S03: repeat forward transition rejected without mutation")


if __name__ == "__main__":
    unittest.main()
