"""A07-07-S03: exact synthetic V3 ACL and independent runtime login evidence."""
import sys

from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from migration_integration import synthetic_v3_contract as v3
from migration_integration import test_product_runtime_acl as v2_acl
from migration_integration import test_synthetic_v3_transition as transition
from migration_integration.runner import configuration as owner_configuration
from migration_integration.test_atomic_stamp import inventory
from migrations.validation import quizblast_profile as v1

ROLE = v2_acl.ROLE
OWNER = transition.OWNER
TABLE = v3.TABLE
require = v2_acl.require


def engine_for(url):
    return create_engine(url.set(database=transition.DB), poolclass=NullPool,
                         hide_parameters=True,
                         connect_args={"connect_timeout": 5, "sslmode": "disable"})


def runtime_guard(conn, marker):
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
    require(tuple(row[:3]) == (transition.DB, ROLE, ROLE) and row[3]//10000 == 16
            and tuple(row[4:]) == (transition.MARK+marker, OWNER, True, True, False,
                                   False, False, True, False, False, False), "V3 runtime identity")


def verify(conn, granted):
    """Independent V2 policy + fixed V3 ACL delta, exact direct and effective sets."""
    def rows(sql):
        return conn.execute(text(sql), {"role": ROLE} if ":role" in sql else {}).tuples().all()

    expected = v3.expected_contract()
    result = v1.validate(expected, inventory(conn))
    require(result.passed and result.matched == 310, "V3 structure")
    require(rows("SELECT version_num FROM qb_migration.alembic_version") == [(v3.REVISION,)],
            "exact V3 version")
    policy = {t: ({"SELECT", "INSERT", "DELETE"} if delete else {"SELECT", "INSERT"}, set(updates))
              for t, (delete, updates) in v2_acl.POLICY.items()}
    require(len(policy) == 25 and TABLE not in policy, "V2 policy inventory")
    policy[TABLE] = (set(v3.ACL["table_verbs"]), set(v3.ACL["column_update"])) if granted else (set(), set())
    require(set(policy) == {r["table_name"] for r in expected["tables"]}, "V3 policy inventory")
    require(rows("""
        SELECT nspname,pg_catalog.pg_get_userbyid(nspowner),
               pg_catalog.has_schema_privilege(CAST(:role AS name),oid,'USAGE'),
               pg_catalog.has_schema_privilege(CAST(:role AS name),oid,'USAGE WITH GRANT OPTION'),
               pg_catalog.has_schema_privilege(CAST(:role AS name),oid,'CREATE')
        FROM pg_catalog.pg_namespace WHERE nspname NOT LIKE 'pg_%' AND nspname<>'information_schema'
        ORDER BY nspname
    """) == [("public","pg_database_owner",True,False,False),
             ("qb_migration",OWNER,True,False,False)], "schema effective ACL")
    require(set(rows("""
        SELECT n.nspname,pg_catalog.pg_get_userbyid(a.grantee),a.privilege_type,a.is_grantable
        FROM pg_catalog.pg_namespace n CROSS JOIN LATERAL pg_catalog.aclexplode(n.nspacl) a
        WHERE n.nspname IN ('public','qb_migration') AND a.grantee<>n.nspowner
    """)) == {(n,ROLE,"USAGE",False) for n in ("public","qb_migration")}, "schema direct ACL")
    require(rows("""
        SELECT pg_catalog.pg_get_userbyid(a.grantee),a.privilege_type,a.is_grantable
        FROM pg_catalog.pg_database d CROSS JOIN LATERAL pg_catalog.aclexplode(d.datacl) a
        WHERE d.datname=current_database() AND a.grantee<>d.datdba
    """) == [(ROLE,"CONNECT",False)], "database direct ACL")
    require(rows("""
        SELECT EXISTS(SELECT 1 FROM pg_catalog.pg_default_acl
            WHERE defaclnamespace=0 OR defaclnamespace IN
                  ('public'::regnamespace,'qb_migration'::regnamespace))
    """) == [(False,)], "no default ACL")
    require(rows("""
        SELECT EXISTS(SELECT 1 FROM pg_catalog.pg_class c
            JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname IN ('public','qb_migration') AND
                  pg_catalog.pg_get_userbyid(c.relowner)<>'qb_test_migrator')
    """) == [(False,)], "object owners")
    require(rows("""
        SELECT c.relname,c.relkind::text FROM pg_catalog.pg_class c
        JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='qb_migration'
        ORDER BY c.relname
    """) == [("alembic_version","r"),("alembic_version_pkc","i")], "metadata relations")

    direct = rows("""
        SELECT n.nspname,c.relname,pg_catalog.pg_get_userbyid(a.grantee),a.privilege_type,a.is_grantable
        FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        CROSS JOIN LATERAL pg_catalog.aclexplode(c.relacl) a
        WHERE n.nspname IN ('public','qb_migration') AND a.grantee<>c.relowner
    """)
    want = {("public",t,ROLE,p,False) for t,(verbs,_) in policy.items() for p in verbs}
    want |= {("public",s,ROLE,"USAGE",False) for s in v2_acl.SEQUENCES}
    want.add(("qb_migration","alembic_version",ROLE,"SELECT",False))
    require(set(direct) == want, "exact relation direct ACL")
    columns = rows("""
        SELECT n.nspname,c.relname,b.attname,pg_catalog.pg_get_userbyid(a.grantee),
               a.privilege_type,a.is_grantable
        FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        JOIN pg_catalog.pg_attribute b ON b.attrelid=c.oid
        CROSS JOIN LATERAL pg_catalog.aclexplode(b.attacl) a
        WHERE n.nspname IN ('public','qb_migration') AND b.attnum>0 AND NOT b.attisdropped
    """)
    require(set(columns) == {("public",t,c,ROLE,"UPDATE",False)
                             for t,(_,updates) in policy.items() for c in updates}, "exact column direct ACL")
    tables = rows("""
        SELECT n.nspname,c.relname,p.priv,
               pg_catalog.has_table_privilege(CAST(:role AS name),c.oid,p.priv),
               pg_catalog.has_table_privilege(CAST(:role AS name),c.oid,p.priv||' WITH GRANT OPTION')
        FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        CROSS JOIN (VALUES ('SELECT'),('INSERT'),('UPDATE'),('DELETE'),('TRUNCATE'),('REFERENCES'),('TRIGGER')) p(priv)
        WHERE n.nspname IN ('public','qb_migration') AND c.relkind='r'
    """)
    require(len(tables) == (len(policy)+1)*7, "table effective count")
    for schema,t,p,allowed,grantable in tables:
        want = p == "SELECT" if schema == "qb_migration" else p in policy[t][0]
        require((allowed,grantable) == (want,False), "table effective ACL")
    cols = rows("""
        SELECT n.nspname,c.relname,a.attname,p.priv,
               pg_catalog.has_column_privilege(CAST(:role AS name),c.oid,a.attnum,p.priv),
               pg_catalog.has_column_privilege(CAST(:role AS name),c.oid,a.attnum,p.priv||' WITH GRANT OPTION')
        FROM pg_catalog.pg_attribute a JOIN pg_catalog.pg_class c ON c.oid=a.attrelid
        JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        CROSS JOIN (VALUES ('SELECT'),('INSERT'),('UPDATE'),('REFERENCES')) p(priv)
        WHERE n.nspname IN ('public','qb_migration') AND c.relkind='r' AND a.attnum>0 AND NOT a.attisdropped
    """)
    require(len(cols) == (len(expected["columns"])+1)*4, "column effective count")
    for schema,t,c,p,allowed,grantable in cols:
        want = p == "SELECT" if schema == "qb_migration" else (
            p in (policy[t][0] & {"SELECT","INSERT"}) or (p == "UPDATE" and c in policy[t][1]))
        require((allowed,grantable) == (want,False), "column effective ACL")
    seq = rows("""
        SELECT c.relname,p.priv,pg_catalog.has_sequence_privilege(CAST(:role AS name),c.oid,p.priv),
               pg_catalog.has_sequence_privilege(CAST(:role AS name),c.oid,p.priv||' WITH GRANT OPTION')
        FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        CROSS JOIN (VALUES ('USAGE'),('SELECT'),('UPDATE')) p(priv)
        WHERE n.nspname='public' AND c.relkind='S'
    """)
    require(len(seq) == len(v2_acl.SEQUENCES)*3 and {r[0] for r in seq} == v2_acl.SEQUENCES
            and all((a,g)==(p=="USAGE",False) for _,p,a,g in seq), "sequence ACL")


def owner_apply(engine, marker):
    grants = v3.package_bytes()[v3.GRANTS].decode("utf-8")
    statements = [line for line in grants.splitlines() if line and not line.startswith("--")]
    v3.expected_contract()  # Validates exact two fixed statements independently.
    for fault in (True, False):
        try:
            with engine.begin() as conn:
                transition.guard_owner(conn, marker)
                conn.execute(text(transition.LOCK))
                transition.guard_owner(conn, marker)
                verify(conn, False)
                for i, sql in enumerate(statements):
                    conn.execute(text(sql))
                    if fault and i == 0:
                        conn.execute(text("SELECT 1 / 0"))
                verify(conn, True)
        except DBAPIError as exc:
            require(fault and getattr(exc.orig,"pgcode",None) == "22012", "grant fault SQLSTATE")
        else:
            require(not fault, "grant fault not reached")
        with engine.begin() as conn:
            conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            transition.guard_owner(conn, marker)
            verify(conn, not fault)
            require(conn.execute(text("SELECT count(*) FROM public.qb_ci_revision_probe")).scalar_one() == 0,
                    "probe remains empty")
        print("PASS A07-07-S03: " + ("partial grant rolled back; no V3 ACL" if fault
                                    else "exact V3 ACL committed; all V2 permissions unchanged"))


def denied(engine, marker, sql):
    with engine.connect() as conn:
        tx = conn.begin()
        try:
            runtime_guard(conn, marker)
            try:
                conn.execute(text(sql))
            except DBAPIError as exc:
                require(getattr(exc.orig,"pgcode",None) == "42501", "unexpected deny SQLSTATE")
            else:
                raise v2_acl.Rejected("forbidden statement succeeded")
        finally:
            tx.rollback()


def runtime_probes(engine, marker, granted):
    with engine.begin() as conn:
        conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        runtime_guard(conn, marker)
        verify(conn, granted)
    if not granted:
        denied(engine, marker, "SELECT * FROM public.qb_ci_revision_probe")
        denied(engine, marker, "INSERT INTO public.qb_ci_revision_probe VALUES ('p','v')")
        print("PASS A07-07-S03: separate runtime login cannot read or insert before grant")
        return
    with engine.connect() as conn:
        tx = conn.begin()
        try:
            runtime_guard(conn, marker)
            require(conn.execute(text("SELECT count(*) FROM public.qb_ci_revision_probe")).scalar_one() == 0,
                    "probe initial state")
            require(conn.execute(text("INSERT INTO public.qb_ci_revision_probe VALUES ('p','v')")).rowcount == 1,
                    "permitted INSERT")
            require(conn.execute(text("UPDATE public.qb_ci_revision_probe SET probe_value='v2' WHERE probe_id='p'"))
                    .rowcount == 1, "permitted column UPDATE")
            require(conn.execute(text("SELECT probe_id,probe_value FROM public.qb_ci_revision_probe"))
                    .tuples().all() == [("p","v2")], "permitted SELECT")
        finally:
            tx.rollback()
    for sql in (
        "UPDATE public.qb_ci_revision_probe SET probe_id='forbidden'",
        "DELETE FROM public.qb_ci_revision_probe",
        "TRUNCATE public.qb_ci_revision_probe",
        "ALTER TABLE public.qb_ci_revision_probe ADD COLUMN forbidden text",
        "CREATE TABLE public.forbidden(id int)",
        "CREATE TEMP TABLE forbidden(id int)",
        "UPDATE qb_migration.alembic_version SET version_num=version_num",
        "DELETE FROM qb_migration.alembic_version",
        "SET ROLE qb_test_migrator",
    ):
        denied(engine, marker, sql)
    with engine.begin() as conn:
        conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        runtime_guard(conn, marker)
        verify(conn, True)
        require(conn.execute(text("SELECT count(*) FROM public.qb_ci_revision_probe")).scalar_one() == 0,
                "probe rollback")
    print("PASS A07-07-S03: SELECT/INSERT/column UPDATE allowed; nine actual denials; catalog and data unchanged")


def main(mode):
    require(mode in ("owner", "before", "after"), "explicit test phase required")
    url, marker = owner_configuration() if mode == "owner" else v2_acl.configuration()
    engine = engine_for(url)
    try:
        if mode == "owner":
            owner_apply(engine, marker)
        else:
            runtime_probes(engine, marker, mode == "after")
    finally:
        engine.dispose()


if __name__ == "__main__":
    require(len(sys.argv) == 2, "explicit test phase required")
    main(sys.argv[1])
