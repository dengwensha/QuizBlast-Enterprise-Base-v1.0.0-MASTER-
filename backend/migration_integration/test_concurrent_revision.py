"""A04-S05: deterministic concurrent migration on the disposable adopted copy."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import time
import unittest

from alembic import command
from alembic.config import Config
from sqlalchemy import event, text
from sqlalchemy.exc import DBAPIError

from migration_integration import test_existing_adoption as adoption
from migration_integration import test_synthetic_successor as synthetic
from migration_integration.runner import REVISION, DIGEST, TEST_ENV, load_revision
from migrations.validation.quizblast_profile import load_contract

LOCK_SQL = "SELECT pg_catalog.pg_advisory_xact_lock(62060503)"


class StaleRevision(RuntimeError):
    """The approved source revision no longer matches under the transaction lock."""


class ConcurrentMigrationTests(unittest.TestCase):
    def setUp(self):
        self.engine,self.marker=adoption.engine_for(adoption.TARGET)
        self.addCleanup(self.engine.dispose)
        self.baseline=load_contract()
        self.successor=synthetic.expected_successor()

    def guard(self,conn):
        adoption.guard(conn,adoption.TARGET,self.marker)

    def revision(self,conn):
        return synthetic.SyntheticSuccessorTests.revision(self,conn)

    def structure(self,conn,expected,count):
        synthetic.SyntheticSuccessorTests.structure(self,conn,expected,count)

    def snapshot(self,conn):
        return synthetic.SyntheticSuccessorTests.snapshot(self,conn)

    def check(self,snapshot,successor=False):
        with self.engine.begin() as conn:
            conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            self.guard(conn)
            self.structure(conn,self.successor if successor else self.baseline,298 if successor else 297)
            self.assertEqual(self.revision(conn),("0002_test" if successor else "0001_baseline",))
            self.assertEqual(self.snapshot(conn),snapshot)
            if successor:
                self.assertEqual(conn.execute(text("SELECT count(*) FROM public.users WHERE qb_revision_probe IS NOT NULL")).scalar_one(),0)

    def source_preflight(self,conn,snapshot):
        if self.revision(conn)!=("0001_baseline",):
            raise StaleRevision("approved source revision is no longer current")
        self.structure(conn,self.baseline,297)
        self.assertEqual(self.snapshot(conn),snapshot)

    def has_application_locks(self,conn,pid):
        return conn.execute(text("""
            SELECT EXISTS(
                SELECT 1 FROM pg_catalog.pg_locks l
                JOIN pg_catalog.pg_class c ON c.oid=l.relation
                JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                WHERE l.pid=:pid AND l.locktype='relation' AND l.granted
                  AND l.database=(SELECT oid FROM pg_catalog.pg_database WHERE datname=current_database())
                  AND n.nspname IN ('public','qb_migration')
            )
        """),{"pid":pid}).scalar_one()

    def preflight_readonly(self,snapshot):
        # Read locks must end before trying the advisory lock. Keeping them
        # in the waiting transaction causes a real DDL/advisory deadlock.
        with self.engine.begin() as conn:
            conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            self.guard(conn)
            self.source_preflight(conn,snapshot)
            pid=conn.execute(text("SELECT pg_backend_pid()")).scalar_one()
            self.assertTrue(self.has_application_locks(conn,pid),
                            "preflight relation-lock evidence missing")
        # NullPool ends the physical connection as well as the transaction.

    def lock_timeout(self,snapshot):
        self.preflight_readonly(snapshot)
        with self.engine.begin() as holder:
            self.guard(holder)
            holder_pid=holder.execute(text("SELECT pg_backend_pid()")).scalar_one()
            self.assertFalse(self.has_application_locks(holder,holder_pid))
            holder.execute(text(LOCK_SQL))
            self.source_preflight(holder,snapshot)
            # Different physical session; genuine PostgreSQL lock timeout.
            self.preflight_readonly(snapshot)
            with self.assertRaises(DBAPIError) as caught:
                with self.engine.begin() as contender:
                    self.guard(contender)
                    contender_pid=contender.execute(text("SELECT pg_backend_pid()")).scalar_one()
                    self.assertNotEqual(contender_pid,holder_pid)
                    self.assertFalse(self.has_application_locks(contender,contender_pid))
                    contender.execute(text("SET LOCAL lock_timeout = '250ms'"))
                    contender.execute(text(LOCK_SQL))
                    self.fail("contended lock acquired")
            self.assertEqual(caught.exception.orig.pgcode,"55P03")
            self.source_preflight(holder,snapshot)
        self.check(snapshot)
        print("PASS A04-S05: independent contender lock timeout 55P03; baseline data/version/ACL unchanged")

    def config(self,scripts):
        config=Config()
        config.set_main_option("script_location",str(scripts))
        return config

    def run_contender(self,scripts,snapshot,ready,release,pids,label,attempted):
        # Finished read-only preflight, then independent lock-first write transaction.
        self.preflight_readonly(snapshot)
        with self.engine.begin() as conn:
            self.guard(conn)
            pids[label]=conn.execute(text("SELECT pg_backend_pid()")).scalar_one()
            self.assertFalse(self.has_application_locks(conn,pids[label]),
                             "application relation lock before advisory lock")
            if label=="waiter":
                attempted.set()
            conn.execute(text(LOCK_SQL))
            self.guard(conn)
            # Mandatory second source validation after lock acquisition.
            self.source_preflight(conn,snapshot)
            if label=="winner":
                ready.set()
                if not release.wait(8):
                    raise AssertionError("winner coordination timeout")
            else:
                raise AssertionError("stale contender reached DDL boundary")
            config=self.config(scripts)
            config.attributes["connection"]=conn
            hits=[]

            @event.listens_for(conn,"after_cursor_execute")
            def track(connection,cursor,statement,parameters,context,executemany):
                if statement==synthetic.DDL:
                    hits.append(statement)

            try:
                command.upgrade(config,"0002_test")
                self.assertEqual(hits,[synthetic.DDL])
                self.structure(conn,self.successor,298)
                self.assertEqual(self.revision(conn),("0002_test",))
                self.assertEqual(self.snapshot(conn),snapshot)
            finally:
                event.remove(conn,"after_cursor_execute",track)
        return "committed"

    def observe_waiter(self,pids):
        deadline=time.monotonic()+3
        with self.engine.begin() as observer:
            self.guard(observer)
            while time.monotonic()<deadline:
                present=observer.execute(text("""
                    SELECT :holder = ANY(pg_catalog.pg_blocking_pids(:waiter))
                    AND EXISTS(SELECT 1 FROM pg_catalog.pg_locks
                               WHERE pid=:waiter AND locktype='advisory' AND NOT granted)
                """),{"holder":pids["winner"],"waiter":pids["waiter"]}).scalar_one()
                if present:
                    self.assertFalse(self.has_application_locks(observer,pids["waiter"]),
                                     "waiter retains relation locks while blocked")
                    print("PASS A04-S05-F01: actual blocked waiter holds no application relation lock")
                    return
                time.sleep(0.05)
        self.fail("actual advisory-lock wait not observed")

    def test_concurrent_transition(self):
        with self.engine.begin() as conn:
            conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            self.guard(conn)
            self.structure(conn,self.baseline,297)
            self.assertEqual(self.revision(conn),("0001_baseline",))
            snapshot=self.snapshot(conn)
            self.assertEqual(sum(len(rows) for rows in snapshot[0].values()),3)
        self.lock_timeout(snapshot)
        load_revision()
        baseline_bytes=synthetic.pinned(REVISION,DIGEST)
        successor_bytes=synthetic.pinned(synthetic.SUCCESSOR,synthetic.SUCCESSOR_DIGEST)
        with TemporaryDirectory(prefix="qb-concurrent-s05-") as root:
            scripts=Path(root)
            (scripts/"versions").mkdir()
            (scripts/"versions"/REVISION.name).write_bytes(baseline_bytes)
            (scripts/"versions"/synthetic.SUCCESSOR.name).write_bytes(successor_bytes)
            (scripts/"env.py").write_text(TEST_ENV.replace("qb_test_version","qb_migration"),encoding="utf-8")
            ready,release,attempted=Event(),Event(),Event()
            pids={}
            with ThreadPoolExecutor(max_workers=2) as pool:
                winner=pool.submit(self.run_contender,scripts,snapshot,ready,release,pids,"winner",attempted)
                try:
                    self.assertTrue(ready.wait(5),"winner lock not acquired")
                    waiter=pool.submit(self.run_contender,scripts,snapshot,ready,release,pids,"waiter",attempted)
                    self.assertTrue(attempted.wait(5),"waiter did not reach lock")
                    self.assertNotEqual(pids["winner"],pids["waiter"])
                    self.observe_waiter(pids)
                finally:
                    release.set()
                self.assertEqual(winner.result(timeout=10),"committed")
                with self.assertRaisesRegex(StaleRevision,"source revision"):
                    waiter.result(timeout=10)
        self.check(snapshot,successor=True)
        print("PASS A04-S05: real overlapping advisory wait; exactly one 0002 commit, stale waiter rejected after lock")
        print("PASS A04-S05: final independent 298/298, all existing rows/sequences and ACL unchanged")


if __name__=="__main__":
    unittest.main()
