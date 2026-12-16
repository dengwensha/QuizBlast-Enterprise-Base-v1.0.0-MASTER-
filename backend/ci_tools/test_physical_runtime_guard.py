"""Physical guard probes on a marked disposable Compose CI database.

Schema probes use explicit inverse operations on a disposable CI database.
The final structural contract is checked after all probes. No production or app.main import.
"""
import time
from contextlib import contextmanager

from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from app.services.runtime_schema_guard import StartupGuardError, verify_runtime_schema
from ci_tools.provision_database import configuration, provision, ProvisionError
from migrations.validation.postgres_inspector import inspect_schema
from migrations.validation.quizblast_profile import load_contract, validate


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def reject(engine, expected):
    try:
        verify_runtime_schema(engine, sleep=lambda _: require(False, "Unexpected retry"))
    except StartupGuardError as error:
        require(str(error) == expected, "Unexpected guard rejection")
    else:
        raise AssertionError("Guard accepted incompatible schema")


MISSING = "Runtime required schema missing or shadowed"
UNIQUE = "Runtime required unique keys missing"


def verify_identity(conn, marker):
    row = conn.execute(text("""
        SELECT current_database(), current_user, session_user,
               current_setting('server_version_num')::integer,
               pg_catalog.shobj_description(d.oid, 'pg_database'),
               pg_catalog.inet_server_addr() IS NOT NULL
        FROM pg_catalog.pg_database d WHERE d.datname=current_database()
    """)).one()
    require(tuple(row[:3]) == ("quizblast", "quizblast", "quizblast")
            and row[3] // 10000 == 16
            and row[4] == "qb-ci-provision:" + marker
            and row[5] is True, "Disposable database identity mismatch")


def check_contract(engine):
    result = validate(load_contract(), inspect_schema(engine))
    require(result.passed and result.matched == 297, "Baseline drift")


@contextmanager
def changed(engine, marker, *statements):
    # Committed changes are visible to the actual guard's separate connection.
    # Each caller supplies explicit inverse operations through the outer fixture.
    with engine.begin() as conn:
        verify_identity(conn, marker)
        for sql in statements:
            conn.execute(text(sql))
    yield


def execute(engine, marker, *statements):
    with changed(engine, marker, *statements):
        pass


@contextmanager
def probe(engine, marker, before, after):
    execute(engine, marker, *before)
    try:
        yield
    finally:
        execute(engine, marker, *after)


def run():
    url, marker = configuration()
    engine = create_engine(url, poolclass=NullPool, hide_parameters=True,
                           connect_args={"connect_timeout": 5})
    try:
        with engine.begin() as conn:
            verify_identity(conn, marker)
        check_contract(engine)
        # PG-01 and PG-14: measure independent actual connections.
        elapsed = []
        for _ in range(5):
            started = time.perf_counter()
            verify_runtime_schema(engine)
            elapsed.append((time.perf_counter() - started) * 1000)
        print("PASS PG-01: baseline accepted")
        print("PASS PG-14: guard_ms=" + ",".join(f"{x:.2f}" for x in elapsed))

        # A second disposable database on the same CI server is used for PG-02.
        # Creation uses a verified admin connection, not a supplied alternate URL.
        empty_name = "qb_guard_empty"
        with engine.connect() as conn:
            verify_identity(conn, marker)
            conn.rollback()
            conn.execution_options(isolation_level="AUTOCOMMIT")
            conn.execute(text("CREATE DATABASE qb_guard_empty"))
        empty = create_engine(url.set(database=empty_name), poolclass=NullPool,
                              hide_parameters=True, connect_args={"connect_timeout": 5})
        try:
            reject(empty, MISSING)
            print("PASS PG-02: empty database rejected")
        finally:
            empty.dispose()
            with engine.connect() as conn:
                verify_identity(conn, marker)
                conn.rollback()
                conn.execution_options(isolation_level="AUTOCOMMIT")
                conn.execute(text("DROP DATABASE qb_guard_empty"))

        with probe(engine, marker,
                   ["ALTER TABLE public.users RENAME TO qb_guard_users"],
                   ["ALTER TABLE public.qb_guard_users RENAME TO users"]):
            reject(engine, MISSING)
        print("PASS PG-03: missing table rejected")
        with probe(engine, marker,
                   ["ALTER TABLE public.questions RENAME COLUMN explanation TO qb_guard_explanation"],
                   ["ALTER TABLE public.questions RENAME COLUMN qb_guard_explanation TO explanation"]):
            reject(engine, MISSING)
        print("PASS PG-04: missing column rejected")
        index = "CREATE UNIQUE INDEX ix_import_history_session_id ON public.import_history USING btree (session_id)"
        with probe(engine, marker, ["DROP INDEX public.ix_import_history_session_id"], [index]):
            reject(engine, UNIQUE)
        print("PASS PG-05: missing unique index rejected")

        # Real invalid index: a failed concurrent unique build on duplicate data.
        # Duplicate fixture rows use explicit negative IDs; no sequence advance.
        with probe(engine, marker,
                   ["DROP INDEX public.ix_import_history_session_id",
                    "INSERT INTO public.import_history (id, session_id, quiz_id, created_at) VALUES (-1, 'qb-guard-duplicate', 0, now()), (-2, 'qb-guard-duplicate', 0, now())"],
                   ["DELETE FROM public.import_history WHERE session_id='qb-guard-duplicate'", index]):
            try:
                with engine.connect() as conn:
                    verify_identity(conn, marker)
                    conn.rollback()
                    conn.execution_options(isolation_level="AUTOCOMMIT")
                    try:
                        conn.execute(text("CREATE UNIQUE INDEX CONCURRENTLY qb_guard_invalid ON public.import_history (session_id)"))
                    except DBAPIError as error:
                        require(error.orig.pgcode == "23505", "Unexpected index failure")
                    else:
                        raise AssertionError("Invalid index fixture not created")
                with engine.begin() as conn:
                    verify_identity(conn, marker)
                    invalid = conn.execute(text("""
                        SELECT NOT i.indisvalid FROM pg_catalog.pg_index i
                        JOIN pg_catalog.pg_class c ON c.oid=i.indexrelid
                        WHERE c.relname='qb_guard_invalid'
                    """)).scalar_one()
                    require(invalid is True, "Invalid index fixture missing")
                reject(engine, UNIQUE)
            finally:
                execute(engine, marker, "DROP INDEX IF EXISTS public.qb_guard_invalid")
        print("PASS PG-06: invalid unique index rejected")

        with probe(engine, marker,
                   ["DROP INDEX public.ix_import_history_session_id",
                    "CREATE UNIQUE INDEX qb_guard_partial ON public.import_history (session_id) WHERE quiz_id=0"],
                   ["DROP INDEX public.qb_guard_partial", index]):
            reject(engine, UNIQUE)
        print("PASS PG-07: partial unique index rejected")

        with probe(engine, marker,
                   ["CREATE SCHEMA qb_guard_shadow", "CREATE TABLE qb_guard_shadow.users (id integer)"],
                   ["DROP TABLE qb_guard_shadow.users", "DROP SCHEMA qb_guard_shadow"]):
            shadow = create_engine(url, poolclass=NullPool, hide_parameters=True,
                                   connect_args={"connect_timeout": 5,
                                                 "options": "-c search_path=qb_guard_shadow,public"})
            try:
                reject(shadow, MISSING)
            finally:
                shadow.dispose()
        print("PASS PG-08: shadowed table rejected")

        with probe(engine, marker,
                   ["ALTER TABLE public.questions ADD COLUMN qb_guard_extra integer"],
                   ["ALTER TABLE public.questions DROP COLUMN qb_guard_extra"]):
            verify_runtime_schema(engine)
        print("PASS PG-09: compatible extra column accepted")

        # Actual login role; no ownership, no CREATE, no superuser or membership.
        # The disposable password never appears in printed output.
        import secrets
        password = secrets.token_hex(32)
        with probe(engine, marker,
                   ["CREATE ROLE qb_guard_runtime LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD '" + password + "'",
                    "GRANT CONNECT ON DATABASE quizblast TO qb_guard_runtime",
                    "GRANT USAGE ON SCHEMA public TO qb_guard_runtime",
                    "GRANT SELECT ON ALL TABLES IN SCHEMA public TO qb_guard_runtime"],
                   ["DROP OWNED BY qb_guard_runtime", "DROP ROLE qb_guard_runtime"]):
            limited = create_engine(url.set(username="qb_guard_runtime", password=password),
                                    poolclass=NullPool, hide_parameters=True,
                                    connect_args={"connect_timeout": 5})
            try:
                with limited.begin() as conn:
                    actual = conn.execute(text("""
                        SELECT current_user,
                               has_schema_privilege(current_user,'public','CREATE'),
                               has_table_privilege(current_user,'public.users','SELECT')
                    """)).one()
                    require(tuple(actual) == ("qb_guard_runtime", False, True), "Role fixture invalid")
                verify_runtime_schema(limited)
                try:
                    with limited.begin() as conn:
                        conn.execute(text("CREATE TABLE public.qb_guard_forbidden (id integer)"))
                except DBAPIError as error:
                    require(error.orig.pgcode == "42501", "Unexpected permission error")
                else:
                    raise AssertionError("Restricted role allowed DDL")
            finally:
                limited.dispose()
        print("PASS PG-10: restricted login accepted; DDL denied 42501")

        try:
            with engine.begin() as conn:
                conn.execute(text("SET TRANSACTION READ ONLY"))
                conn.execute(text("CREATE TABLE public.qb_guard_readonly (id integer)"))
        except DBAPIError as error:
            require(error.orig.pgcode == "25006", "Unexpected read-only error")
        else:
            raise AssertionError("Read-only transaction allowed DDL")
        print("PASS PG-11: read-only DDL denied 25006")

        try:
            provision()
        except ProvisionError as error:
            require(str(error) == "Disposable public schema is not empty", "Unexpected provisioning rejection")
        else:
            raise AssertionError("Second provisioning succeeded")
        print("PASS PG-12: repeated provisioning rejected")
        check_contract(engine)
        print("PASS PG-13: final strict schema equivalence 297/297")
    finally:
        engine.dispose()


if __name__ == "__main__":
    try:
        run()
    except Exception:
        raise SystemExit("Physical runtime guard verification failed") from None
