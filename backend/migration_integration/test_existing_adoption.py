"""A04-S04: synthetic existing-baseline copy adoption, never source or product stamp."""
import hashlib
import json
import os
from pathlib import Path
import re
import sys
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
from migration_integration import test_atomic_stamp as atomic
from migrations.validation.quizblast_profile import load_contract, validate

SOURCE = "qb_adoption_source"
TARGET = "qb_adoption_target"
OWNER = "qb_test_migrator"


class AdoptionRejected(RuntimeError):
    pass


def require(condition, label):
    if not condition:
        raise AdoptionRejected(label)


def engine_for(db):
    require(db in (SOURCE,TARGET), "unknown fixture target")
    url, marker = configuration()
    engine = create_engine(url.set(database=db), poolclass=NullPool, hide_parameters=True,
                           connect_args={"connect_timeout":5,"sslmode":"disable"})
    return engine, marker


def guard(conn, db, marker):
    conn.execute(text("SET LOCAL statement_timeout = '30s'"))
    conn.execute(text("SET LOCAL lock_timeout = '5s'"))
    conn.execute(text("SET LOCAL search_path = pg_catalog, public"))
    row = conn.execute(text("""
        SELECT current_database(),current_user,session_user,
               current_setting('server_version_num')::int,
               pg_catalog.shobj_description(d.oid,'pg_database'),
               pg_catalog.pg_get_userbyid(d.datdba),
               pg_catalog.inet_server_addr() IS NOT NULL,
               r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls,
               EXISTS(SELECT 1 FROM pg_catalog.pg_auth_members m WHERE m.member=r.oid)
        FROM pg_catalog.pg_database d JOIN pg_catalog.pg_roles r ON r.rolname=current_user
        WHERE d.datname=current_database()
    """)).one()
    prefix = "qb-adoption-source:" if db == SOURCE else "qb-adoption-target:"
    require(tuple(row[:3]) == (db,OWNER,OWNER) and row[3]//10000 == 16
            and tuple(row[4:]) == (prefix+marker,OWNER,True,False,False), "fixture identity")


def namespaces(conn):
    return conn.execute(text("""
        SELECT nspname FROM pg_catalog.pg_namespace
        WHERE nspname NOT LIKE 'pg_%' AND nspname<>'information_schema' ORDER BY nspname
    """)).scalars().all()


def structure(conn):
    result = validate(load_contract(),atomic.inventory(conn))
    require(result.passed and result.matched == 297,"public structure")


def fingerprint(conn):
    """All 25 table contents, five sequence states, public relation/schema/column ACL."""
    baseline = load_contract()
    rows = {}
    for table in sorted(r["table_name"] for r in baseline["tables"]):
        rows[table] = conn.execute(text(
            f"SELECT to_jsonb(t) FROM public.{table} t ORDER BY to_jsonb(t)::text"
        )).scalars().all()
    sequences = {}
    for name in sorted(r["sequencename"] for r in baseline["sequences"]):
        sequences[name] = tuple(conn.execute(text(f"SELECT last_value,is_called FROM public.{name}")).one())
    relations = [tuple(r) for r in conn.execute(text("""
        SELECT c.relname,c.relkind::text,pg_catalog.pg_get_userbyid(c.relowner),
               COALESCE(c.relacl::text,'')
        FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' ORDER BY c.relname
    """))]
    schema = tuple(conn.execute(text("""
        SELECT pg_catalog.pg_get_userbyid(nspowner),COALESCE(nspacl::text,'')
        FROM pg_catalog.pg_namespace WHERE nspname='public'
    """)).one())
    column_acl = [tuple(r) for r in conn.execute(text("""
        SELECT c.relname,a.attname,a.attacl::text
        FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        JOIN pg_catalog.pg_attribute a ON a.attrelid=c.oid
        WHERE n.nspname='public' AND a.attnum>0 AND NOT a.attisdropped AND a.attacl IS NOT NULL
        ORDER BY c.relname,a.attname
    """))]
    encoded = json.dumps([rows,sequences,relations,schema,column_acl],sort_keys=True,
                         separators=(",",":"),ensure_ascii=True).encode()
    return hashlib.sha256(encoded).hexdigest()


def seed_source():
    engine, marker = engine_for(SOURCE)
    try:
        with engine.begin() as conn:
            guard(conn,SOURCE,marker)
            conn.execute(text("SELECT pg_catalog.pg_advisory_xact_lock(62060503)"))
            require(namespaces(conn)==["public"],"source empty schemas")
            require(conn.execute(text("""
                SELECT count(*) FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname='public'
            """)).scalar_one()==0,"source empty relations")
            revision = load_revision()
            with Operations.context(MigrationContext.configure(conn)):
                revision["upgrade"]()
            structure(conn)
            email="a04-copy-synthetic@test"
            conn.execute(text("INSERT INTO public.users(email,password_hash) VALUES (:e,'synthetic')"),{"e":email})
            quiz=conn.execute(text("INSERT INTO public.quizzes(title,owner_email) VALUES ('Copy fixture',:e) RETURNING id"),{"e":email}).scalar_one()
            conn.execute(text("""
                INSERT INTO public.questions(quiz_id,question,option1,option2,option3,option4,correct,time)
                VALUES (:id,'Synthetic?','A','B','C','D',0,15)
            """),{"id":quiz})
            require(all(conn.execute(text(f"SELECT count(*) FROM public.{t}")).scalar_one()==1
                        for t in ("users","quizzes","questions")),"source seed")
    finally:
        engine.dispose()


def source_hash():
    engine, marker = engine_for(SOURCE)
    try:
        with engine.begin() as conn:
            conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            guard(conn,SOURCE,marker)
            require(namespaces(conn)==["public"],"source version metadata forbidden")
            structure(conn)
            print("SOURCE_SHA256="+fingerprint(conn))
    finally:
        engine.dispose()


class AdoptionTests(unittest.TestCase):
    def setUp(self):
        self.engine,self.marker=engine_for(TARGET)
        self.addCleanup(self.engine.dispose)
        self.expected=os.environ.get("QB_ADOPTION_EXPECTED","")
        require(re.fullmatch(r"[0-9a-f]{64}",self.expected) is not None,"source fingerprint required")

    def preflight(self,conn):
        require(namespaces(conn)==["public"],"metadata or unexpected schema present")
        structure(conn)
        require(fingerprint(conn)==self.expected,"public data or ACL differs from source")

    def adopt(self, fault=False):
        load_revision()
        data=REVISION.read_bytes()
        require(hashlib.sha256(data).hexdigest()==DIGEST,"baseline artifact integrity")
        with TemporaryDirectory(prefix="qb-adoption-s04-") as root:
            scripts=Path(root)
            (scripts/"versions").mkdir()
            (scripts/"versions"/REVISION.name).write_bytes(data)
            (scripts/"env.py").write_text(TEST_ENV.replace("qb_test_version",atomic.SCHEMA),encoding="utf-8")
            config=Config()
            config.set_main_option("script_location",str(scripts))
            with self.engine.begin() as conn:
                guard(conn,TARGET,self.marker)
                conn.execute(text("SELECT pg_catalog.pg_advisory_xact_lock(62060503)"))
                guard(conn,TARGET,self.marker)
                self.preflight(conn)
                conn.execute(text("CREATE SCHEMA qb_migration AUTHORIZATION qb_test_migrator"))
                conn.execute(text("REVOKE ALL ON SCHEMA qb_migration FROM PUBLIC"))
                config.attributes["connection"]=conn
                command.stamp(config,"0001_baseline")
                atomic.AtomicStampTests.check_metadata(self,conn)
                structure(conn)
                require(fingerprint(conn)==self.expected,"stamp changed public state")
                if fault:
                    conn.execute(text("SELECT 1 / 0"))
                    self.fail("fault not reached")

    def check(self,stamped=False):
        with self.engine.begin() as conn:
            conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            guard(conn,TARGET,self.marker)
            if stamped:
                self.assertEqual(namespaces(conn),["public","qb_migration"])
                atomic.AtomicStampTests.check_metadata(self,conn)
                structure(conn)
                self.assertEqual(fingerprint(conn),self.expected)
            else:
                self.preflight(conn)

    def reject_drift(self, mutate, restore, label):
        with self.engine.begin() as conn:
            guard(conn,TARGET,self.marker)
            conn.execute(text(mutate))
            observed=atomic.inventory(conn)
            observed_namespaces=namespaces(conn)
            observed_hash=fingerprint(conn)
        with self.assertRaisesRegex(AdoptionRejected,label):
            self.adopt()
        with self.engine.begin() as conn:
            guard(conn,TARGET,self.marker)
            self.assertEqual(namespaces(conn),observed_namespaces)
            self.assertTrue(validate(observed,atomic.inventory(conn)).passed)
            self.assertEqual(fingerprint(conn),observed_hash)
            conn.execute(text(restore))
        self.check()

    def test_copy_adoption(self):
        self.check()
        self.reject_drift("CREATE TABLE public.alembic_version(version_num varchar(32))",
                          "DROP TABLE public.alembic_version","public structure")
        self.reject_drift("DROP INDEX public.ix_users_id",
                          "CREATE INDEX ix_users_id ON public.users USING btree (id)","public structure")
        self.reject_drift("CREATE SCHEMA qb_migration","DROP SCHEMA qb_migration",
                          "metadata or unexpected schema")
        self.reject_drift("UPDATE public.users SET password_hash='wrong-copy'",
                          "UPDATE public.users SET password_hash='synthetic'","public data or ACL")
        print("PASS A04-S04: public version table, missing index, partial metadata and changed data rejected without repair")
        with self.assertRaises(DBAPIError) as caught:
            self.adopt(fault=True)
        self.assertEqual(caught.exception.orig.pgcode,"22012")
        self.check()
        print("PASS A04-S04: post-stamp fault rolled back metadata; restored public fingerprint unchanged")
        self.adopt()
        self.check(stamped=True)
        with self.assertRaisesRegex(AdoptionRejected,"metadata or unexpected schema"):
            self.adopt()
        self.check(stamped=True)
        print("PASS A04-S04: stamp-only existing synthetic copy; 297/297 and all rows/sequences/ACL unchanged; repeat rejected")


if __name__=="__main__":
    if sys.argv[1:]==["seed-source"]:
        seed_source()
    elif sys.argv[1:]==["source-hash"]:
        source_hash()
    elif sys.argv[1:]==["adopt-copy"]:
        result=unittest.TextTestRunner(verbosity=2).run(AdoptionTests("test_copy_adoption"))
        sys.exit(0 if result.wasSuccessful() else 1)
    else:
        sys.exit("Explicit CI fixture mode required")
