"""CI-only restricted runtime identity and denial probes."""
import os
import re
import sys

from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from ci_tools.provision_database import configuration
from ci_tools.test_physical_runtime_guard import verify_identity, check_contract, require
from app.services.runtime_schema_guard import verify_runtime_schema

ROLE = "qb_ci_runtime"


def engine_for(url):
    return create_engine(url, poolclass=NullPool, hide_parameters=True,
                         connect_args={"connect_timeout": 5})


def event_operator(mode, url, marker, runtime_password):
    """One disposable Compose operator for the existing event regression."""
    password = os.getenv("QB_CI_OPERATOR_PASSWORD", "")
    require(re.fullmatch(r"[0-9a-f]{64}", password) is not None, "Invalid operator credential")
    require(password not in (url.password, marker, runtime_password), "Operator credential collision")
    admin = engine_for(url)
    try:
        with admin.begin() as conn:
            verify_identity(conn, marker)
            if mode == "operator-setup":
                conn.execute(text("CREATE ROLE qb_ci_operator LOGIN NOSUPERUSER NOCREATEDB "
                                  "NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD :password"),
                             {"password": password})
                statements = (
                    "GRANT CONNECT ON DATABASE quizblast TO qb_ci_operator",
                    "GRANT USAGE ON SCHEMA public TO qb_ci_operator",
                    "GRANT SELECT ON public.event_reports, public.event_step_reports, public.event_step_sessions TO qb_ci_operator",
                    "GRANT UPDATE(expires_at) ON public.event_reports TO qb_ci_operator",
                    "GRANT UPDATE(expires_at) ON public.event_step_reports TO qb_ci_operator",
                )
            else:
                require(mode == "operator-cleanup", "Unexpected operator mode")
                statements = (
                    "REVOKE UPDATE(expires_at) ON public.event_step_reports FROM qb_ci_operator",
                    "REVOKE UPDATE(expires_at) ON public.event_reports FROM qb_ci_operator",
                    "REVOKE SELECT ON public.event_reports, public.event_step_reports, public.event_step_sessions FROM qb_ci_operator",
                    "REVOKE USAGE ON SCHEMA public FROM qb_ci_operator",
                    "REVOKE CONNECT ON DATABASE quizblast FROM qb_ci_operator",
                    "DROP ROLE qb_ci_operator",
                )
            for sql in statements:
                conn.execute(text(sql))
        print("PASS A03-S08-F01: disposable event operator " + mode)
    finally:
        admin.dispose()


def main(mode):
    url, marker = configuration()
    password = os.getenv("QB_CI_RUNTIME_PASSWORD", "")
    require(re.fullmatch(r"[0-9a-f]{64}", password) is not None, "Invalid test credential")
    require(password != url.password and password != marker, "Credential collision")
    if mode in ("operator-setup", "operator-cleanup"):
        event_operator(mode, url, marker, password)
        return
    admin = engine_for(url)
    runtime = engine_for(url.set(username=ROLE, password=password))
    try:
        with admin.begin() as conn:
            verify_identity(conn, marker)
            if mode == "setup":
                conn.execute(text("CREATE ROLE qb_ci_runtime LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD :password"), {"password": password})
                conn.execute(text("REVOKE CREATE, TEMPORARY ON DATABASE quizblast FROM PUBLIC"))
                conn.execute(text("REVOKE CREATE ON SCHEMA public FROM PUBLIC"))
                for sql in (
                    "GRANT CONNECT ON DATABASE quizblast TO qb_ci_runtime",
                    "GRANT USAGE ON SCHEMA public TO qb_ci_runtime",
                    "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO qb_ci_runtime",
                    "GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO qb_ci_runtime",
                ):
                    conn.execute(text(sql))
        with runtime.begin() as conn:
            row = conn.execute(text("""
                SELECT current_user, session_user, r.rolsuper, r.rolcreatedb,
                       r.rolcreaterole, r.rolreplication, r.rolbypassrls,
                       has_schema_privilege(current_user,'public','CREATE'),
                       has_database_privilege(current_user,current_database(),'CREATE'),
                       has_database_privilege(current_user,current_database(),'TEMP'),
                       pg_has_role(current_user,'quizblast','MEMBER')
                FROM pg_catalog.pg_roles r WHERE r.rolname=current_user
            """)).one()
            require(tuple(row) == (ROLE, ROLE, False, False, False, False, False,
                                   False, False, False, False), "Runtime role unsafe")
            owned = conn.execute(text("""
                SELECT count(*) FROM pg_catalog.pg_class c
                JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname='public' AND c.relowner=(SELECT oid FROM pg_roles WHERE rolname=current_user)
            """)).scalar_one()
            require(owned == 0, "Runtime owns schema objects")
        verify_runtime_schema(runtime)
        if mode == "setup":
            probes = (
                ("SEC-11", "CREATE TABLE public.qb_denied (id integer)"),
                ("SEC-12", "ALTER TABLE public.users ADD COLUMN qb_denied integer"),
                ("SEC-13", "DROP TABLE public.users"),
                ("SEC-14", "CREATE INDEX qb_denied ON public.users (email)"),
                ("SEC-15", "TRUNCATE TABLE public.users"),
                ("SEC-16", "CREATE ROLE qb_denied"),
                ("SEC-17a", "SET ROLE quizblast"),
                ("SEC-17b", "CREATE SCHEMA qb_denied"),
                ("SEC-17c", "CREATE TEMP TABLE qb_denied (id integer)"),
            )
            for name, sql in probes:
                # Never commit a negative probe, even if unexpectedly permitted.
                with runtime.connect() as conn:
                    tx = conn.begin()
                    try:
                        conn.execute(text(sql))
                    except DBAPIError as error:
                        require(error.orig.pgcode == "42501", "Unexpected denial SQLSTATE")
                    else:
                        raise AssertionError("Unexpected permission granted: " + name)
                    finally:
                        tx.rollback()
                print("PASS " + name + ": denied 42501")
            print("PASS: restricted CI login and guard")
        elif mode == "final":
            check_contract(admin)
            print("PASS SEC-18: final schema equivalence 297/297")
        else:
            raise AssertionError("Unknown mode")
    finally:
        runtime.dispose()
        admin.dispose()


if __name__ == "__main__":
    try:
        require(len(sys.argv) == 2 and sys.argv[1] in ("setup", "final", "operator-setup", "operator-cleanup"), "Invalid mode")
        main(sys.argv[1])
    except Exception:
        raise SystemExit("Restricted runtime CI verification failed") from None
