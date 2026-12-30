"""A04-S08: exact V2 runtime and metadata ACL on marked CI-only PostgreSQL."""
import os
import re
import sys

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from ci_tools.runtime_acl_candidate import TABLE_POLICY, LOCK_COLUMN, SEQUENCES
from migration_integration.test_atomic_stamp import inventory
from migrations.validation import quizblast_successor as v2

ROLE = "qb_test_product_runtime"
OWNER = "qb_test_migrator"
DB = "qb_product_fresh"
POLICY = {t: (delete, {"qb_lock_constant" if c == LOCK_COLUMN else c for c in updates})
          for t, (delete, updates) in TABLE_POLICY.items()}


class Rejected(RuntimeError):
    pass


def require(condition, label):
    if not condition:
        raise Rejected(label)


def configuration():
    require(os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("RUNNER_ENVIRONMENT") == "github-hosted"
            and os.getenv("QB_PHYSICAL_TEST") == "1", "hosted CI only")
    require(not {"DATABASE_URL","MIGRATION_DB_URL","SCHEMA_VALIDATION_DB_URL","QB_TEST_PASSWORD",
                 "QB_OPERATOR_DATABASE_URL","QB_REVISION_RUNTIME_PASSWORD","QB_LOCAL_MIGRATOR_PASSWORD"}
            .intersection(os.environ) and not any(k.startswith("PG") for k in os.environ),
            "unexpected credential or connection setting")
    password = os.environ.get("QB_PRODUCT_RUNTIME_PASSWORD", "")
    marker = os.environ.get("QB_TEST_MARKER", "")
    port = os.environ.get("QB_TEST_PORT", "")
    require(all(re.fullmatch(r"[0-9a-f]{64}", v) for v in (password, marker))
            and password != marker and re.fullmatch(r"[0-9]{1,5}", port)
            and 1024 <= int(port) <= 65535, "fixture configuration")
    return URL.create("postgresql+psycopg2", username=ROLE, password=password,
                      host="127.0.0.1", port=int(port), database=DB), marker


def guard(conn, marker):
    conn.execute(text("SET LOCAL statement_timeout = '10s'"))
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
    require(tuple(row[:3]) == (DB, ROLE, ROLE) and row[3]//10000 == 16 and
            tuple(row[4:]) == ("qb-product-fresh:"+marker,OWNER,True,True,False,False,False,True,False,False,False),
            "identity")


def verify(engine, marker):
    expected = v2.load_contract()
    columns = {(row["table_name"], row["column_name"]) for row in expected["columns"]}
    updates = {(t,c) for t,(_,cs) in POLICY.items() for c in cs}
    require(len(POLICY)==25 and len(columns)==153 and len(updates)==36 and updates<=columns
            and sum(d for d,_ in POLICY.values())==14, "policy inventory")
    with engine.begin() as conn:
        conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        guard(conn,marker)
        result = v2.validate(inventory(conn))
        require(result.passed and result.matched==305,"V2 structure")
        schemas = conn.execute(text("""
            SELECT nspname,pg_catalog.pg_get_userbyid(nspowner),
                   pg_catalog.has_schema_privilege(current_user,oid,'USAGE'),
                   pg_catalog.has_schema_privilege(current_user,oid,'USAGE WITH GRANT OPTION'),
                   pg_catalog.has_schema_privilege(current_user,oid,'CREATE')
            FROM pg_catalog.pg_namespace WHERE nspname NOT LIKE 'pg_%' AND nspname<>'information_schema'
            ORDER BY nspname
        """)).tuples().all()
        require(schemas==[("public","pg_database_owner",True,False,False),
                          ("qb_migration",OWNER,True,False,False)],"schema effective ACL")
        schema_acl=conn.execute(text("""
            SELECT n.nspname,pg_catalog.pg_get_userbyid(a.grantee),a.privilege_type,a.is_grantable
            FROM pg_catalog.pg_namespace n CROSS JOIN LATERAL pg_catalog.aclexplode(n.nspacl) a
            WHERE n.nspname IN ('public','qb_migration') AND a.grantee<>n.nspowner
        """)).tuples().all()
        require(set(schema_acl)=={(n,ROLE,"USAGE",False) for n in ("public","qb_migration")},"schema direct ACL")
        db_acl=conn.execute(text("""
            SELECT pg_catalog.pg_get_userbyid(a.grantee),a.privilege_type,a.is_grantable
            FROM pg_catalog.pg_database d CROSS JOIN LATERAL pg_catalog.aclexplode(d.datacl) a
            WHERE d.datname=current_database() AND a.grantee<>d.datdba
        """)).tuples().all()
        require(db_acl==[(ROLE,"CONNECT",False)],"database direct ACL")
        require(not conn.execute(text("""
            SELECT EXISTS(SELECT 1 FROM pg_catalog.pg_default_acl d
                CROSS JOIN LATERAL pg_catalog.aclexplode(d.defaclacl) a
                WHERE d.defaclnamespace=0 OR d.defaclnamespace IN
                         ('public'::regnamespace,'qb_migration'::regnamespace))
        """)).scalar_one(),"unexpected default ACL")
        require(not conn.execute(text("""
            SELECT EXISTS(SELECT 1 FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                          WHERE n.nspname IN ('public','qb_migration') AND
                                pg_catalog.pg_get_userbyid(c.relowner)<>:owner)
        """),{"owner":OWNER}).scalar_one(),"object ownership")
        metadata=conn.execute(text("""
            SELECT c.relname,c.relkind::text FROM pg_catalog.pg_class c
            JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='qb_migration'
            ORDER BY c.relname
        """)).tuples().all()
        require(metadata==[("alembic_version","r"),("alembic_version_pkc","i")],"metadata inventory")
        require(conn.execute(text("""
            SELECT a.attname,pg_catalog.format_type(a.atttypid,a.atttypmod),a.attnotnull,
                   a.attidentity::text,a.attgenerated::text
            FROM pg_catalog.pg_attribute a WHERE a.attrelid='qb_migration.alembic_version'::regclass
              AND a.attnum>0 AND NOT a.attisdropped
        """)).tuples().all()==[("version_num","character varying(32)",True,"","")],"metadata shape")
        require(conn.execute(text("""
            SELECT conname,contype::text,pg_catalog.pg_get_constraintdef(oid),convalidated,condeferrable,condeferred
            FROM pg_catalog.pg_constraint WHERE conrelid='qb_migration.alembic_version'::regclass
        """)).tuples().all()==[("alembic_version_pkc","p","PRIMARY KEY (version_num)",True,False,False)],"metadata PK")
        require(not conn.execute(text("""
            SELECT EXISTS(SELECT 1 FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
                          WHERE n.nspname='qb_migration'
            UNION ALL SELECT 1 FROM pg_catalog.pg_trigger WHERE tgrelid='qb_migration.alembic_version'::regclass
            UNION ALL SELECT 1 FROM pg_catalog.pg_attrdef WHERE adrelid='qb_migration.alembic_version'::regclass)
        """)).scalar_one(),"metadata extras")
        direct=conn.execute(text("""
            SELECT n.nspname,c.relname,pg_catalog.pg_get_userbyid(a.grantee),a.privilege_type,a.is_grantable
            FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
            CROSS JOIN LATERAL pg_catalog.aclexplode(c.relacl) a
            WHERE n.nspname IN ('public','qb_migration') AND a.grantee<>c.relowner
        """)).tuples().all()
        direct_expected={("public",t,ROLE,p,False) for t,(delete,_) in POLICY.items()
                         for p in (("SELECT","INSERT","DELETE") if delete else ("SELECT","INSERT"))}
        direct_expected|={("public",s,ROLE,"USAGE",False) for s in SEQUENCES}
        direct_expected.add(("qb_migration","alembic_version",ROLE,"SELECT",False))
        require(set(direct)==direct_expected,"relation direct ACL")
        direct_columns=conn.execute(text("""
            SELECT n.nspname,c.relname,b.attname,pg_catalog.pg_get_userbyid(a.grantee),a.privilege_type,a.is_grantable
            FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
            JOIN pg_catalog.pg_attribute b ON b.attrelid=c.oid
            CROSS JOIN LATERAL pg_catalog.aclexplode(b.attacl) a
            WHERE n.nspname IN ('public','qb_migration') AND b.attnum>0 AND NOT b.attisdropped
        """)).tuples().all()
        require(set(direct_columns)=={("public",t,c,ROLE,"UPDATE",False) for t,c in updates},"column direct ACL")
        tables=conn.execute(text("""
            SELECT n.nspname,c.relname,p.priv,
                   pg_catalog.has_table_privilege(current_user,c.oid,p.priv),
                   pg_catalog.has_table_privilege(current_user,c.oid,p.priv||' WITH GRANT OPTION')
            FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
            CROSS JOIN (VALUES ('SELECT'),('INSERT'),('UPDATE'),('DELETE'),('TRUNCATE'),('REFERENCES'),('TRIGGER')) p(priv)
            WHERE n.nspname IN ('public','qb_migration') AND c.relkind='r'
        """)).tuples().all()
        require(len(tables)==26*7,"table effective inventory")
        for schema,t,priv,allowed,grantable in tables:
            want=(priv=="SELECT") if schema=="qb_migration" else (
                priv in ("SELECT","INSERT") or (priv=="DELETE" and POLICY[t][0]))
            require((allowed,grantable)==(want,False),"table effective ACL")
        effective_columns=conn.execute(text("""
            SELECT n.nspname,c.relname,a.attname,p.priv,
                   pg_catalog.has_column_privilege(current_user,c.oid,a.attnum,p.priv),
                   pg_catalog.has_column_privilege(current_user,c.oid,a.attnum,p.priv||' WITH GRANT OPTION')
            FROM pg_catalog.pg_attribute a JOIN pg_catalog.pg_class c ON c.oid=a.attrelid
            JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
            CROSS JOIN (VALUES ('SELECT'),('INSERT'),('UPDATE'),('REFERENCES')) p(priv)
            WHERE n.nspname IN ('public','qb_migration') AND c.relkind='r'
              AND a.attnum>0 AND NOT a.attisdropped
        """)).tuples().all()
        require(len(effective_columns)==154*4,"column effective inventory")
        for schema,t,c,priv,allowed,grantable in effective_columns:
            want=(priv=="SELECT") if schema=="qb_migration" else (
                priv in ("SELECT","INSERT") or (priv=="UPDATE" and (t,c) in updates))
            require((allowed,grantable)==(want,False),"column effective ACL")
        seq=conn.execute(text("""
            SELECT c.relname,p.priv,pg_catalog.has_sequence_privilege(current_user,c.oid,p.priv),
                   pg_catalog.has_sequence_privilege(current_user,c.oid,p.priv||' WITH GRANT OPTION')
            FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
            CROSS JOIN (VALUES ('USAGE'),('SELECT'),('UPDATE')) p(priv)
            WHERE n.nspname='public' AND c.relkind='S'
        """)).tuples().all()
        require(len(seq)==15 and {r[0] for r in seq}==SEQUENCES,"sequence inventory")
        require(all((a,g)==(p=="USAGE",False) for _,p,a,g in seq),"sequence ACL")
        require(conn.execute(text("SELECT version_num FROM qb_migration.alembic_version")).scalars().all()==[v2.REVISION],
                "revision state")


def probes(engine,marker):
    for table in sorted(v2.TABLES):
        with engine.connect() as conn:
            tx=conn.begin()
            try:
                guard(conn,marker)
                require(conn.execute(text(f"SELECT qb_lock_constant FROM public.{table} FOR UPDATE NOWAIT"))
                        .scalars().all()==[True],"permitted row lock")
                require(conn.execute(text(f"UPDATE public.{table} SET qb_lock_constant=true")).rowcount==1,
                        "permitted constant update")
            finally:
                tx.rollback()
    for sql,state in (
        ("UPDATE public.quizzes SET title=title","42501"),
        ("UPDATE public.event_game_sessions SET quiz_id=quiz_id","42501"),
        ("UPDATE public.event_step_sessions SET quiz_id=quiz_id","42501"),
        ("UPDATE public.published_quiz_sets SET slug=slug","42501"),
        ("UPDATE public.users SET password_hash=password_hash","42501"),
        ("UPDATE public.event_reports SET expires_at=expires_at","42501"),
        ("UPDATE qb_migration.alembic_version SET version_num=version_num","42501"),
        ("DELETE FROM qb_migration.alembic_version","42501"),
        ("CREATE TABLE public.forbidden(id int)","42501"),
        ("CREATE TEMP TABLE forbidden(id int)","42501"),
        ("SET ROLE qb_test_migrator","42501"),
        ("UPDATE public.quizzes SET qb_lock_constant=false","23514"),
        ("UPDATE public.quizzes SET qb_lock_constant=NULL","23502"),
    ):
        with engine.connect() as conn:
            tx=conn.begin()
            try:
                guard(conn,marker)
                try:
                    conn.execute(text(sql))
                except DBAPIError as error:
                    require(getattr(error.orig,"pgcode",None)==state,"unexpected SQLSTATE")
                else:
                    raise Rejected("forbidden statement unexpectedly allowed")
            finally:
                tx.rollback()


def main():
    modes={"valid","column","metadata","public"}
    require(len(sys.argv)==2 and sys.argv[1] in modes,"mode")
    mode=sys.argv[1]
    url,marker=configuration()
    engine=create_engine(url,poolclass=NullPool,hide_parameters=True,
                         connect_args={"connect_timeout":5,"sslmode":"disable"})
    try:
        if mode=="valid":
            verify(engine,marker)
            probes(engine,marker)
            verify(engine,marker)
            print("PASS A04-S08: V2 305/305; exact 25 tables, 153 columns, 36 update columns, five sequences and version read")
            print("PASS A04-S08: four permitted row locks and constant updates; 13 forbidden/invalid SQL probes rejected")
        else:
            expected={"column":"column direct ACL","metadata":"relation direct ACL","public":"schema direct ACL"}[mode]
            for _ in range(2):
                try:
                    verify(engine,marker)
                except Rejected as error:
                    require(str(error)==expected,"unexpected injected fault rejection")
                else:
                    raise Rejected("fault accepted")
            print("PASS A04-S08: rejected "+mode+" twice without repair")
    finally:
        engine.dispose()


if __name__=="__main__":
    try:
        main()
    except Exception as error:
        print("A04_S08_FAILURE:"+type(error).__name__)
        sys.exit(1)
