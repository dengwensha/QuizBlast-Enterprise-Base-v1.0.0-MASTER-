"""A04-S07: actual pinned product successor on disposable fresh/restored PG16."""
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import time
import unittest
from uuid import uuid4

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from migration_integration import test_atomic_stamp as atomic
from migration_integration import test_existing_adoption as adoption
from migration_integration import test_synthetic_successor as synthetic
from migration_integration.runner import configuration, load_revision, REVISION, DIGEST, TEST_ENV
from migrations.validation import quizblast_profile as v1, quizblast_successor as v2

PRODUCT = REVISION.parent/"0002_runtime_lock_columns.py"
PRODUCT_DIGEST = "75358bc39848b6182f85a58f02beb24c471933b9edf350bd2ac6ad0398659802"
FRESH = "qb_product_fresh"
COPY = "qb_product_copy"
LOCK_SQL = "SELECT pg_catalog.pg_advisory_xact_lock(62060503)"
OWNER = "qb_test_migrator"


class ProductSuccessorTests(unittest.TestCase):
    def setUp(self):
        self.baseline=v1.load_contract()
        self.successor=v2.load_contract()

    def guard(self,conn,db,marker):
        conn.execute(text("SET LOCAL statement_timeout = '30s'"))
        conn.execute(text("SET LOCAL lock_timeout = '5s'"))
        conn.execute(text("SET LOCAL search_path = pg_catalog, public"))
        row=conn.execute(text("""
            SELECT current_database(),current_user,session_user,current_setting('server_version_num')::int,
                   pg_catalog.shobj_description(d.oid,'pg_database'),pg_catalog.pg_get_userbyid(d.datdba),
                   pg_catalog.inet_server_addr() IS NOT NULL,
                   r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls,
                   EXISTS(SELECT 1 FROM pg_catalog.pg_auth_members m WHERE m.member=r.oid)
            FROM pg_catalog.pg_database d JOIN pg_catalog.pg_roles r ON r.rolname=current_user
            WHERE d.datname=current_database()
        """)).one()
        self.assertIn(db,(FRESH,COPY))
        self.assertEqual(tuple(row[:3]),(db,OWNER,OWNER))
        self.assertEqual(row[3]//10000,16)
        self.assertEqual(tuple(row[4:]),("qb-product-"+("fresh" if db==FRESH else "copy")+":"+marker,
                                          OWNER,True,False,False))

    def revision(self,conn):
        return synthetic.SyntheticSuccessorTests.revision(self,conn)

    def structure(self,conn,after=False):
        result=v1.validate(self.successor if after else self.baseline,atomic.inventory(conn))
        self.assertTrue(result.passed)
        self.assertEqual(result.matched,305 if after else 297)

    def snapshot(self,conn):
        # Reuse sequence, ownership and ACL inventory; project the new fixed
        # column out of the public data comparison, preserving every old field.
        state=synthetic.SyntheticSuccessorTests.snapshot(self,conn)
        rows={}
        for table in sorted(r["table_name"] for r in self.baseline["tables"]):
            rows[table]=conn.execute(text(
                f"SELECT to_jsonb(t)-'qb_lock_constant' FROM public.{table} t "
                "ORDER BY (to_jsonb(t)-'qb_lock_constant')::text"
            )).scalars().all()
        metadata=conn.execute(text("""
            SELECT a.attname,pg_catalog.format_type(a.atttypid,a.atttypmod),a.attnotnull,
                   a.attidentity::text,a.attgenerated::text
            FROM pg_catalog.pg_attribute a WHERE a.attrelid='qb_migration.alembic_version'::regclass
                   AND a.attnum>0 AND NOT a.attisdropped ORDER BY a.attnum
        """)).tuples().all()
        return (rows,*state[1:],metadata)

    def seed_full(self,conn,restored):
        if restored:
            owner,email=conn.execute(text("SELECT id,email FROM public.users")).one()
            quiz=conn.execute(text("SELECT id FROM public.quizzes")).scalar_one()
            self.assertEqual(conn.execute(text("SELECT count(*) FROM public.questions")).scalar_one(),1)
        else:
            email="product-s07-synthetic@test"
            owner=conn.execute(text("INSERT INTO public.users(email,password_hash) VALUES (:e,'synthetic') RETURNING id"),{"e":email}).scalar_one()
            quiz=conn.execute(text("INSERT INTO public.quizzes(title,owner_email) VALUES ('Product revision',:e) RETURNING id"),{"e":email}).scalar_one()
            conn.execute(text("""
                INSERT INTO public.questions(quiz_id,question,option1,option2,option3,option4,correct,time)
                VALUES (:id,'Synthetic?','A','B','C','D',0,15)
            """),{"id":quiz})
        event_id=uuid4().hex
        conn.execute(text("""
            INSERT INTO public.event_drafts(id,owner_id,title,revision,created_at,updated_at)
            VALUES (:id,:owner,'S07 fixture',1,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)
        """),{"id":event_id,"owner":owner})
        conn.execute(text("""
            INSERT INTO public.event_game_sessions(event_id,pin,instance_id,quiz_id,created_at)
            VALUES (:id,'123456',:instance,:quiz,CURRENT_TIMESTAMP)
        """),{"id":event_id,"instance":uuid4().hex,"quiz":quiz})
        conn.execute(text("""
            INSERT INTO public.event_step_sessions(event_id,step_id,pin,instance_id,quiz_id)
            VALUES (:id,:step,'654321',:instance,:quiz)
        """),{"id":event_id,"step":str(uuid4()),"instance":uuid4().hex,"quiz":quiz})
        conn.execute(text("""
            INSERT INTO public.published_quiz_sets(quiz_id,slug,topic,audience,difficulty,version,is_published)
            VALUES (:quiz,'s07-fixture','Synthetic','General','Easy',1,true)
        """),{"quiz":quiz})
        for table in v2.TABLES:
            self.assertEqual(conn.execute(text(f"SELECT count(*) FROM public.{table}")).scalar_one(),1)

    def config(self,scripts,conn):
        cfg=Config()
        cfg.set_main_option("script_location",str(scripts))
        cfg.attributes["connection"]=conn
        return cfg

    def initialize(self,engine,db,marker,scripts):
        with engine.begin() as conn:
            self.guard(conn,db,marker)
            conn.execute(text(LOCK_SQL))
            self.guard(conn,db,marker)
            if db==FRESH:
                atomic.AtomicStampTests.check_empty(self,conn)
                with Operations.context(MigrationContext.configure(conn)):
                    load_revision()["upgrade"]()
            else:
                self.assertEqual(adoption.namespaces(conn),["public"])
                self.structure(conn)
                self.assertEqual(adoption.fingerprint(conn),os.environ["QB_ADOPTION_EXPECTED"])
                self.seed_full(conn,True)
            self.structure(conn)
            before=adoption.fingerprint(conn)
            conn.execute(text("CREATE SCHEMA qb_migration AUTHORIZATION qb_test_migrator"))
            conn.execute(text("REVOKE ALL ON SCHEMA qb_migration FROM PUBLIC"))
            command.stamp(self.config(scripts,conn),"0001_baseline")
            atomic.AtomicStampTests.check_metadata(self,conn)
            self.assertEqual(adoption.fingerprint(conn),before)
            return self.snapshot(conn)

    def check(self,engine,db,marker,snapshot,after=False):
        with engine.begin() as conn:
            conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            self.guard(conn,db,marker)
            self.structure(conn,after)
            self.assertEqual(self.revision(conn),(v2.REVISION if after else "0001_baseline",))
            self.assertEqual(self.snapshot(conn),snapshot)
            if after:
                for table in v2.TABLES:
                    self.assertEqual(conn.execute(text(
                        f"SELECT count(*) FROM public.{table} WHERE qb_lock_constant IS DISTINCT FROM true"
                    )).scalar_one(),0)

    def migrate(self,engine,db,marker,scripts,snapshot,fault=None):
        with engine.begin() as conn:
            self.guard(conn,db,marker)
            conn.execute(text(LOCK_SQL))
            self.guard(conn,db,marker)
            self.assertEqual(self.revision(conn),("0001_baseline",))
            self.structure(conn)
            self.assertEqual(self.snapshot(conn),snapshot)
            hits=[]

            @event.listens_for(conn,"after_cursor_execute")
            def track(connection,cursor,statement,parameters,context,executemany):
                if statement.startswith("ALTER TABLE public.") and "ADD COLUMN qb_lock_constant " in statement:
                    hits.append(statement)
                    if fault=="ddl" and len(hits)==2:
                        cursor.execute("SELECT 1 / 0")
            started=time.monotonic()
            try:
                command.upgrade(self.config(scripts,conn),v2.REVISION)
                self.assertEqual(len(hits),4)
                self.structure(conn,after=True)
                self.assertEqual(self.revision(conn),(v2.REVISION,))
                self.assertEqual(self.snapshot(conn),snapshot)
                if fault=="version":
                    conn.execute(text("SELECT 1 / 0"))
                self.assertIsNone(fault)
            finally:
                event.remove(conn,"after_cursor_execute",track)
            elapsed=(time.monotonic()-started)*1000
        print(f"PASS A04-S07: {db} actual 0002 305/305; isolated migration+checks {elapsed:.1f} ms")

    def check_constants(self,engine,db,marker):
        if db==FRESH:
            with engine.begin() as conn:
                self.guard(conn,db,marker)
                self.seed_full(conn,False)
        with engine.begin() as conn:
            self.guard(conn,db,marker)
            snapshot=self.snapshot(conn)
            for table in v2.TABLES:
                self.assertEqual(conn.execute(text(f"SELECT qb_lock_constant FROM public.{table}")).scalars().all(),[True])
        for table in sorted(v2.TABLES):
            for value,state in (("false","23514"),("NULL","23502")):
                with self.assertRaises(DBAPIError) as caught:
                    with engine.begin() as conn:
                        self.guard(conn,db,marker)
                        conn.execute(text(f"UPDATE public.{table} SET qb_lock_constant={value}"))
                self.assertEqual(caught.exception.orig.pgcode,state)
        self.check(engine,db,marker,snapshot,after=True)
        print(f"PASS A04-S07: {db} four true constants, all eight invalid updates denied; state unchanged")

    def test_product_successor(self):
        url,marker=configuration()
        load_revision()
        base_data=synthetic.pinned(REVISION,DIGEST)
        product_data=synthetic.pinned(PRODUCT,PRODUCT_DIGEST)
        with TemporaryDirectory(prefix="qb-product-s07-") as root:
            scripts=Path(root)
            (scripts/"versions").mkdir()
            (scripts/"versions"/REVISION.name).write_bytes(base_data)
            (scripts/"versions"/PRODUCT.name).write_bytes(product_data)
            (scripts/"env.py").write_text(TEST_ENV.replace("qb_test_version","qb_migration"),encoding="utf-8")
            for db in (FRESH,COPY):
                with self.subTest(db=db):
                    engine=create_engine(url.set(database=db),poolclass=NullPool,hide_parameters=True,
                                         connect_args={"connect_timeout":5,"sslmode":"disable"})
                    try:
                        snapshot=self.initialize(engine,db,marker,scripts)
                        self.check(engine,db,marker,snapshot)
                        for fault in ("ddl","version"):
                            with self.assertRaises(DBAPIError) as caught:
                                self.migrate(engine,db,marker,scripts,snapshot,fault)
                            self.assertEqual(caught.exception.orig.pgcode,"22012")
                            self.check(engine,db,marker,snapshot)
                            print(f"PASS A04-S07: {db} fault {fault}; exact 297/297 and version/data/ACL rollback")
                        self.migrate(engine,db,marker,scripts,snapshot)
                        self.check(engine,db,marker,snapshot,after=True)
                        with self.assertRaises(AssertionError):
                            self.migrate(engine,db,marker,scripts,snapshot)
                        self.check(engine,db,marker,snapshot,after=True)
                        self.check_constants(engine,db,marker)
                    finally:
                        engine.dispose()


if __name__=="__main__":
    unittest.main()
