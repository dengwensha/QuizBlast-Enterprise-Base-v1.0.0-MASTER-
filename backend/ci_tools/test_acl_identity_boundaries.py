"""S10: role/ownership fault tests in the marked networkless CI cluster.

The workflow's separate postgres admin session injects faults. No admin
credential enters this test process. Validation phases use only runtime login.
"""
import os
import re
import sys

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.pool import NullPool

from ci_tools.runtime_acl_candidate import (
    ACLMismatch, LOCK_COLUMN, LOCK_TABLES, SEQUENCES, TABLE_POLICY,
    expected_columns, verify_effective_acl,
)
from local_tools import provision_database as p
from migrations.validation.postgres_inspector import inspect_schema
from migrations.validation.quizblast_profile import load_contract, validate

ROLE = "qb_local_runtime"


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def engine_for(url):
    return create_engine(url, poolclass=NullPool, hide_parameters=True,
                         connect_args={"connect_timeout": 5})


def owner_identity(conn):
    row = conn.execute(text("""
        SELECT current_database(),current_user,session_user,
               current_setting('server_version_num')::integer,
               pg_catalog.inet_server_addr() IS NULL AND pg_catalog.inet_client_addr() IS NULL,
               pg_catalog.shobj_description(d.oid,'pg_database'),
               d.datdba=(SELECT oid FROM pg_catalog.pg_roles WHERE rolname=current_user)
        FROM pg_catalog.pg_database d WHERE d.datname=current_database()
    """)).one()
    require(tuple(row[:3]) == (p.DATABASE, p.ROLE, p.ROLE)
            and row[3] // 10000 == 16 and tuple(row[4:]) == (True,p.INSTALLED_MARKER,True),
            "S10 owner fixture identity")


def structural_check(engine):
    result = validate(load_contract(), inspect_schema(engine))
    require(result.passed and result.matched == 297, "S10 baseline mismatch")


def candidate_fixture(engine, mode):
    """Install/remove only the temporary V04 ACL variant after LP-11."""
    if mode == "setup":
        structural_check(engine)
    with engine.begin() as conn:
        owner_identity(conn)
        require(conn.execute(text("""
            SELECT count(*) FROM public.users WHERE email='local-ci@example.invalid'
        """)).scalar_one() == 1, "S10 synthetic LP-11 row missing")
        if mode == "setup":
            # Normalize the broad LP-11 fixture before granting the candidate.
            conn.execute(text(f"REVOKE SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public FROM {ROLE}"))
            conn.execute(text(f"REVOKE USAGE ON ALL SEQUENCES IN SCHEMA public FROM {ROLE}"))
            conn.execute(text(f"GRANT CONNECT ON DATABASE quizblast_local TO {ROLE}"))
            conn.execute(text(f"GRANT USAGE ON SCHEMA public TO {ROLE}"))
            for table in sorted(LOCK_TABLES):
                conn.execute(text(f"ALTER TABLE public.{table} ADD COLUMN {LOCK_COLUMN} "
                                  f"boolean NOT NULL DEFAULT true CHECK ({LOCK_COLUMN} = true)"))
        verb, direction = ("GRANT","TO") if mode == "setup" else ("REVOKE","FROM")
        for table, (delete, updates) in TABLE_POLICY.items():
            privilege = "SELECT, INSERT" + (", DELETE" if delete else "")
            conn.execute(text(f"{verb} {privilege} ON public.{table} {direction} {ROLE}"))
            if updates:
                columns = ",".join(updates)
                conn.execute(text(f"{verb} UPDATE({columns}) ON public.{table} {direction} {ROLE}"))
        for sequence in sorted(SEQUENCES):
            conn.execute(text(f"{verb} USAGE ON SEQUENCE public.{sequence} {direction} {ROLE}"))
        if mode == "cleanup":
            for table in sorted(LOCK_TABLES):
                conn.execute(text(f"ALTER TABLE public.{table} DROP COLUMN {LOCK_COLUMN}"))
            conn.execute(text(f"REVOKE USAGE ON SCHEMA public FROM {ROLE}"))
            conn.execute(text(f"REVOKE CONNECT ON DATABASE quizblast_local FROM {ROLE}"))
    if mode == "cleanup":
        structural_check(engine)
        with engine.begin() as conn:
            owner_identity(conn)
            require(conn.execute(text("""
                SELECT count(*) FROM public.users
                WHERE email='local-ci@example.invalid' AND password_hash='synthetic'
            """)).scalar_one() == 1, "Synthetic record changed")
            require(not conn.execute(text("""
                SELECT EXISTS (
                    SELECT 1 FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                    WHERE n.nspname='public' AND c.relkind='r'
                      AND (pg_catalog.has_any_column_privilege('qb_local_runtime',c.oid,'SELECT')
                           OR pg_catalog.has_any_column_privilege('qb_local_runtime',c.oid,'INSERT')
                           OR pg_catalog.has_any_column_privilege('qb_local_runtime',c.oid,'UPDATE')
                           OR pg_catalog.has_table_privilege('qb_local_runtime',c.oid,'DELETE'))
                    UNION ALL
                    SELECT 1 FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                    WHERE n.nspname='public' AND c.relkind='S'
                      AND (pg_catalog.has_sequence_privilege('qb_local_runtime',c.oid,'USAGE')
                           OR pg_catalog.has_sequence_privilege('qb_local_runtime',c.oid,'SELECT')
                           OR pg_catalog.has_sequence_privilege('qb_local_runtime',c.oid,'UPDATE'))
                )
            """)).scalar_one(), "S10 cleanup retained runtime privilege")
        print("PASS A03-S10: restored immutable schema 297/297; candidate grants removed; record unchanged")
    else:
        print("PASS A03-S10: exact candidate fixture installed")


def validate_fault(engine, mode):
    kwargs = dict(database=p.DATABASE, role=ROLE, owner=p.ROLE, installed_marker=p.INSTALLED_MARKER)
    if mode == "valid":
        require(verify_effective_acl(engine, **kwargs) == (25,len(expected_columns()),5),
                "S10 positive ACL candidate rejected")
        print("PASS A03-S10: recovered exact candidate ACL")
        return
    # Independently observe the injected defect before invoking the validator.
    queries = {
        "membership": """SELECT pg_catalog.pg_has_role(current_user,'qb_local_acl_parent','MEMBER')
                            AND pg_catalog.has_column_privilege(current_user,'public.quizzes','title','UPDATE')""",
        "ownership": """SELECT c.relowner=(SELECT oid FROM pg_catalog.pg_roles WHERE rolname=current_user)
                         FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                         WHERE n.nspname='public' AND c.relname='users'""",
        "elevated": "SELECT rolcreatedb FROM pg_catalog.pg_roles WHERE rolname=current_user",
    }
    expected = "runtime object ownership" if mode == "ownership" else "role or target identity"
    for _ in range(2):
        with engine.begin() as conn:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            require(conn.execute(text(queries[mode])).scalar_one() is True, "S10 injected fault missing")
        try:
            verify_effective_acl(engine, **kwargs)
        except ACLMismatch as error:
            require(str(error) == expected, "S10 wrong rejection: " + str(error))
        else:
            raise AssertionError("S10 validator accepted " + mode)
    print("PASS A03-S10: rejected " + mode + " twice without repair")


def main():
    require(os.getenv("GITHUB_ACTIONS") == "true" and
            os.getenv("RUNNER_ENVIRONMENT") == "github-hosted", "Hosted CI required")
    require(len(sys.argv) == 2 and sys.argv[1] in
            ("setup","cleanup","valid","membership","ownership","elevated"), "S10 mode")
    mode = sys.argv[1]
    if mode in ("setup","cleanup"):
        url, _ = p.configuration([p.CONFIRM], dict(os.environ))
        engine = engine_for(url)
        try:
            candidate_fixture(engine, mode)
        finally:
            engine.dispose()
    else:
        require("QB_LOCAL_MIGRATOR_PASSWORD" not in os.environ, "Validator received migrator credential")
        password = os.environ["QB_LOCAL_TEST_RUNTIME_PASSWORD"]
        require(re.fullmatch(r"[0-9a-f]{64}", password) is not None, "S10 runtime credential")
        engine = engine_for(URL.create("postgresql+psycopg2",username=ROLE,password=password,
                                      host=p.SOCKET,port=5432,database=p.DATABASE))
        try:
            validate_fault(engine, mode)
        finally:
            engine.dispose()


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("S10_ACL_IDENTITY_FAILURE:" + type(error).__name__)
        sys.exit(1)
