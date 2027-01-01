"""A07-07-S05: atomic fresh + quiesced V2 package on a second disposable PG16."""
import sys

from alembic import command
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.pool import NullPool

from migration_integration import synthetic_v3_contract as v3
from migration_integration import test_atomic_stamp as atomic
from migration_integration import test_product_runtime_acl as v2_acl
from migration_integration import test_synthetic_successor as synthetic
from migration_integration import test_synthetic_v3_acl as acl
from migration_integration import test_synthetic_v3_transition as transition
from migration_integration.runner import configuration as owner_configuration
from migrations.validation import quizblast_profile as v1

FRESH = "qb_schema_package_fresh"
FRESH_MARK = "qb-schema-package-fresh:"
ROLE = acl.ROLE
OWNER = transition.OWNER
require = v2_acl.require


def engine_for(url, db):
    require(db in (FRESH, transition.DB), "fixed fixture database")
    return create_engine(url.set(database=db), poolclass=NullPool, hide_parameters=True,
                         connect_args={"connect_timeout":5, "sslmode":"disable"})


def fresh_guard(conn, marker, runtime=False):
    conn.execute(text("SET LOCAL statement_timeout = '30s'"))
    conn.execute(text("SET LOCAL lock_timeout = '5s'"))
    conn.execute(text("SET LOCAL search_path = pg_catalog, public"))
    row = conn.execute(text("""
        SELECT current_database(),current_user,session_user,current_setting('server_version_num')::int,
               pg_catalog.shobj_description(d.oid,'pg_database'),pg_catalog.pg_get_userbyid(d.datdba),
               pg_catalog.inet_server_addr() IS NOT NULL,r.rolcanlogin,r.rolinherit,
               r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls,
               EXISTS(SELECT 1 FROM pg_catalog.pg_auth_members m WHERE m.member=r.oid),
               pg_catalog.has_database_privilege(current_user,d.oid,'CONNECT'),
               pg_catalog.has_database_privilege(current_user,d.oid,'CONNECT WITH GRANT OPTION'),
               pg_catalog.has_database_privilege(current_user,d.oid,'CREATE'),
               pg_catalog.has_database_privilege(current_user,d.oid,'TEMP')
        FROM pg_catalog.pg_database d JOIN pg_catalog.pg_roles r ON r.rolname=current_user
        WHERE d.datname=current_database()
    """)).one()
    expected_user = ROLE if runtime else OWNER
    require(tuple(row[:3]) == (FRESH, expected_user, expected_user) and row[3]//10000 == 16
            and tuple(row[4:8]) == (FRESH_MARK+marker, OWNER, True, True)
            and tuple(row[9:11]) == (False,False), "fresh identity")
    if runtime:
        require(row[8] is False and tuple(row[11:]) == (True,False,False,False), "fresh runtime ACL")


def no_login(conn):
    require(conn.execute(text("""
        SELECT NOT rolcanlogin AND NOT rolinherit AND NOT (rolsuper OR rolcreatedb OR rolcreaterole
                    OR rolreplication OR rolbypassrls)
          AND NOT EXISTS(SELECT 1 FROM pg_catalog.pg_auth_members m WHERE m.member=r.oid)
        FROM pg_catalog.pg_roles r WHERE rolname='qb_test_product_runtime'
    """)).scalar_one(), "runtime must remain NOLOGIN")
    require(not conn.execute(text("""
        SELECT EXISTS(SELECT 1 FROM pg_catalog.pg_stat_activity WHERE usename='qb_test_product_runtime')
    """)).scalar_one(), "runtime must be quiesced")


def grant_v2(conn, db):
    grants = v3.package_bytes()[v3.V2_GRANTS].decode("utf-8")
    require(db in (FRESH, transition.DB) and grants.count("ON DATABASE qb_product_fresh ") == 2,
            "fixed V2 grant target")
    for sql in grants.replace("ON DATABASE qb_product_fresh ", "ON DATABASE "+db+" ").split(";"):
        if sql.strip():
            conn.execute(text(sql.strip()))


def grant_v3(conn, fault=None):
    v3.expected_contract()
    statements = [line for line in v3.package_bytes()[v3.GRANTS].decode("utf-8").splitlines()
                  if line and not line.startswith("--")]
    for i, sql in enumerate(statements):
        conn.execute(text(sql))
        if fault == "grant" and i == 0:
            conn.execute(text("SELECT 1 / 0"))


class IntegratedPackageTests(transition.SyntheticV3TransitionTests):
    """Reuse the exact pinned temporary chain and proven V2 initialization."""

    def snapshot(self, conn, after=False):
        rows, seq, relations, schemas, columns = synthetic.SyntheticSuccessorTests.snapshot(self, conn)
        if after:
            relations = [r for r in relations if not (r[0] == "public" and r[1] in transition.NEW_RELATIONS)]
            columns = [r for r in columns if not (r[0] == "public" and r[1] == v3.TABLE)]
            require(conn.execute(text("SELECT count(*) FROM public.qb_ci_revision_probe")).scalar_one()==0,
                    "synthetic table initially empty")
        db = conn.execute(text("SELECT datacl::text FROM pg_catalog.pg_database "
                               "WHERE datname=current_database()")).scalar_one()
        return rows, seq, relations, schemas, columns, db

    def source(self, conn, snapshot):
        no_login(conn)
        if self.revision(conn) != (v3.PREDECESSOR,):
            raise transition.SourceRevisionMismatch("integrated transition requires V2")
        v2_acl.verify_catalog(conn, role=ROLE, owner=OWNER)
        self.assertEqual(self.snapshot(conn), snapshot)

    def check_source(self, snapshot):
        with self.engine.begin() as conn:
            conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            self.guard(conn)
            self.source(conn, snapshot)

    def contention(self, snapshot):
        self.check_source(snapshot)
        with self.engine.begin() as holder:
            self.lock(holder)
            self.source(holder, snapshot)
            pid = holder.execute(text("SELECT pg_backend_pid()")).scalar_one()
            with self.assertRaises(DBAPIError) as error:
                with self.engine.begin() as contender:
                    self.guard(contender)
                    self.assertNotEqual(contender.execute(text("SELECT pg_backend_pid()")).scalar_one(), pid)
                    contender.execute(text("SET LOCAL lock_timeout = '250ms'"))
                    contender.execute(text(transition.LOCK))
                    self.fail("competing transaction acquired held lock")
            self.assertEqual(error.exception.orig.pgcode, "55P03")
            self.source(holder, snapshot)
        self.check_source(snapshot)
        print("PASS A07-07-S05: actual competing migration lock timeout; exact V2 unchanged")

    def migrate_integrated(self, snapshot, fault=None):
        self.check_source(snapshot)
        with self.engine.begin() as conn:
            self.lock(conn)
            self.source(conn, snapshot)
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
                self.structure(conn, self.successor, 310)
                self.assertEqual(self.revision(conn), (v3.REVISION,))
                if fault == "version":
                    conn.execute(text("SELECT 1 / 0"))
                grant_v3(conn, fault)
                acl.verify(conn, True)
                self.assertEqual(self.snapshot(conn, after=True), snapshot)
                no_login(conn)
                if fault == "commit":
                    conn.execute(text("SELECT 1 / 0"))
                self.assertIsNone(fault, "fault was not reached")
            finally:
                event.remove(conn, "after_cursor_execute", track)

    def check_target(self, snapshot):
        with self.engine.begin() as conn:
            conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            self.guard(conn)
            no_login(conn)
            acl.verify(conn, True)
            self.assertEqual(self.snapshot(conn, after=True), snapshot)

    def drift_checks(self, snapshot):
        # Deliberate real catalog deviations are rolled back, never repaired in place.
        for sql, label in (
            ("GRANT DELETE ON public.qb_ci_revision_probe TO qb_test_product_runtime", "exact relation direct ACL"),
            ("REVOKE UPDATE(probe_value) ON public.qb_ci_revision_probe FROM qb_test_product_runtime",
             "exact column direct ACL"),
            ("GRANT SELECT ON public.qb_ci_revision_probe TO qb_test_product_runtime WITH GRANT OPTION",
             "exact relation direct ACL"),
            ("ALTER TABLE public.qb_ci_revision_probe ALTER COLUMN probe_value DROP NOT NULL", "V3 structure"),
        ):
            with self.engine.connect() as conn:
                tx = conn.begin()
                try:
                    self.lock(conn)
                    no_login(conn)
                    acl.verify(conn, True)
                    conn.execute(text(sql))
                    with self.assertRaisesRegex(v2_acl.Rejected, "^"+label+"$"):
                        acl.verify(conn, True)
                finally:
                    tx.rollback()
            self.check_target(snapshot)
        print("PASS A07-07-S05: excess/missing/grant-option ACL and changed column rejected; rollback exact")

    def install_fresh(self, engine, fault=False):
        with engine.begin() as conn:
            fresh_guard(conn, self.marker)
            conn.execute(text(transition.LOCK))
            fresh_guard(conn, self.marker)
            no_login(conn)
            atomic.AtomicStampTests.check_empty(self, conn)
            conn.execute(text("CREATE SCHEMA qb_migration AUTHORIZATION qb_test_migrator"))
            conn.execute(text("REVOKE ALL ON SCHEMA qb_migration FROM PUBLIC"))
            command.upgrade(self.config(conn), "0001_baseline")
            self.structure(conn, v1.load_contract(), 297)
            atomic.AtomicStampTests.check_metadata(self, conn)
            command.upgrade(self.config(conn), v3.PREDECESSOR)
            self.structure(conn, self.baseline, 305)
            grant_v2(conn, FRESH)
            command.upgrade(self.config(conn), v3.REVISION)
            grant_v3(conn)
            acl.verify(conn, True)
            no_login(conn)
            if fault:
                conn.execute(text("SELECT 1 / 0"))
                self.fail("fresh fault was not reached")

    def test_integrated(self):
        # Called explicitly, not through broad unittest discovery (S02 test is
        # inherited but must not run again on this same database).
        url, _ = owner_configuration()
        fresh = engine_for(url, FRESH)
        self.addCleanup(fresh.dispose)
        with fresh.begin() as conn:
            fresh_guard(conn, self.marker)
            no_login(conn)
            atomic.AtomicStampTests.check_empty(self, conn)
            empty = atomic.inventory(conn)
            db_acl = conn.execute(text("SELECT datacl::text FROM pg_catalog.pg_database "
                                       "WHERE datname=current_database()")).scalar_one()
        with self.assertRaises(DBAPIError) as error:
            self.install_fresh(fresh, True)
        self.assertEqual(error.exception.orig.pgcode, "22012")
        with fresh.begin() as conn:
            conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            fresh_guard(conn, self.marker)
            atomic.AtomicStampTests.check_empty(self, conn)
            self.assertTrue(v1.validate(empty, atomic.inventory(conn)).passed)
            self.assertEqual(conn.execute(text("SELECT datacl::text FROM pg_catalog.pg_database "
                                               "WHERE datname=current_database()")).scalar_one(),db_acl)
            no_login(conn)
        print("PASS A07-07-S05: fresh pre-commit fault rolled back schema, version and grants")
        self.install_fresh(fresh)
        with fresh.begin() as conn:
            conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            fresh_guard(conn, self.marker)
            acl.verify(conn, True)
            no_login(conn)
        with self.assertRaises(AssertionError):
            self.install_fresh(fresh)
        with fresh.begin() as conn:
            conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            fresh_guard(conn, self.marker)
            acl.verify(conn, True)
            no_login(conn)
        print("PASS A07-07-S05: fresh atomic V1/V2/V3 + grants; replay rejected; runtime NOLOGIN")

        with self.engine.begin() as conn:
            self.guard(conn)
            no_login(conn)
        self.initialize_v2()
        with self.engine.begin() as conn:
            self.guard(conn)
            snapshot = self.snapshot(conn)
        self.check_source(snapshot)
        self.contention(snapshot)
        for fault in ("ddl","version","grant","commit"):
            with self.assertRaises(DBAPIError) as error:
                self.migrate_integrated(snapshot, fault)
            self.assertEqual(error.exception.orig.pgcode, "22012")
            self.check_source(snapshot)
            print("PASS A07-07-S05: integrated " + fault + " fault; exact V2 data/version/ACL restored")
        self.migrate_integrated(snapshot)
        self.check_target(snapshot)
        with self.assertRaises(transition.SourceRevisionMismatch):
            self.migrate_integrated(snapshot)
        self.check_target(snapshot)
        self.drift_checks(snapshot)
        print("PASS A07-07-S05: quiesced V2 -> V3 atomic DDL/version/grants; replay denied; runtime NOLOGIN")


def runtime_phase(mode):
    require(mode in ("before","after"), "explicit runtime phase")
    url, marker = v2_acl.configuration()
    for db in (FRESH, transition.DB):
        engine = engine_for(url, db)
        guard = (lambda conn: fresh_guard(conn, marker, runtime=True)) if db == FRESH else (
            lambda conn: acl.runtime_guard(conn, marker))
        try:
            if mode == "before":
                try:
                    with engine.connect():
                        raise v2_acl.Rejected("staged login unexpectedly succeeded")
                except OperationalError:
                    print("PASS A07-07-S05: staged runtime login denied on " + db)
                continue
            with engine.connect() as conn:
                tx = conn.begin()
                try:
                    guard(conn)
                    acl.verify(conn, True)
                    require(conn.execute(text("INSERT INTO public.qb_ci_revision_probe VALUES ('p','v')")).rowcount==1,
                            "insert")
                    require(conn.execute(text("SELECT probe_id FROM public.qb_ci_revision_probe FOR UPDATE NOWAIT"))
                            .scalars().all()==["p"], "actual row lock")
                    require(conn.execute(text("UPDATE public.qb_ci_revision_probe SET probe_value='v2'")).rowcount==1,
                            "column update")
                    require(conn.execute(text("SELECT probe_value FROM public.qb_ci_revision_probe")).scalar_one()=="v2",
                            "read")
                finally:
                    tx.rollback()
            with engine.begin() as conn:
                conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
                guard(conn)
                acl.verify(conn, True)
                require(conn.execute(text("SELECT count(*) FROM public.qb_ci_revision_probe")).scalar_one()==0,
                        "runtime DML rollback")
            print("PASS A07-07-S05: activated runtime exact ACL and insert/read/update/row-lock on " + db)
        finally:
            engine.dispose()


if __name__ == "__main__":
    require(len(sys.argv)==2, "runtime phase argument")
    runtime_phase(sys.argv[1])
