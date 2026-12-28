"""Exercise the actual local provisioner on a dedicated networkless CI cluster."""
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep
from unittest.mock import patch

from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool
from local_tools import provision_database as p
from app.services.runtime_schema_guard import verify_runtime_schema
from migrations.validation.postgres_inspector import inspect_schema
from migrations.validation.quizblast_profile import load_contract, validate


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def run():
    require(os.getenv("GITHUB_ACTIONS") == "true" and
            os.getenv("RUNNER_ENVIRONMENT") == "github-hosted", "Hosted CI required")
    env = dict(os.environ)
    url, marker = p.configuration([p.CONFIRM], env)
    engine = create_engine(url, poolclass=NullPool, hide_parameters=True)
    runtime_password = env["QB_LOCAL_TEST_RUNTIME_PASSWORD"]
    runtime = create_engine(url.set(username="qb_local_runtime", password=runtime_password),
                            poolclass=NullPool, hide_parameters=True)
    def empty():
        with engine.connect() as conn:
            return conn.execute(text("""
                SELECT count(*) FROM pg_catalog.pg_class c
                JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname='public'
            """)).scalar_one() == 0
    def comment():
        with engine.connect() as conn:
            return conn.execute(text("""
                SELECT pg_catalog.shobj_description(oid, 'pg_database')
                FROM pg_catalog.pg_database WHERE datname=current_database()
            """)).scalar_one()

    pending = p.PENDING_PREFIX + marker
    try:
        require(empty() and comment() == pending, "Fresh marked cluster required")
        for label, altered in (
            ("LP-03", dict(env, QB_LOCAL_MARKER="0"*64)),
            ("LP-04", dict(env, QB_LOCAL_MIGRATOR_PASSWORD=runtime_password)),
        ):
            try:
                p.initialize([p.CONFIRM], altered)
            except (p.LocalProvisionError, DBAPIError):
                require(empty(), "Rejected target was modified")
                print("PASS " + label + ": invalid target rejected")
            else:
                raise AssertionError("Invalid target accepted")
        # Standalone types are nonempty even when there are no relations.
        with engine.begin() as conn:
            conn.execute(text("CREATE TYPE public.qb_empty_probe AS ENUM ('synthetic')"))
        require(empty(), "Standalone type fixture unexpectedly has relations")
        try:
            p.initialize([p.CONFIRM], env)
        except p.LocalProvisionError as error:
            require(str(error) == "Local database is not empty" and comment() == pending,
                    "Nonrelation object rejection changed the target")
        else:
            raise AssertionError("Standalone object accepted")
        with engine.begin() as conn:
            require(conn.execute(text("SELECT to_regtype('public.qb_empty_probe') IS NOT NULL")).scalar_one(),
                    "Existing type was not preserved")
            conn.execute(text("DROP TYPE public.qb_empty_probe"))
        print("PASS: nonrelation object rejected before baseline")
        # An actual server error after ten successful DDLs, without modifying
        # the immutable revision or adding a fault hook to the provisioner.
        original = p.create_engine
        ddl = set(p.load_revision()["DDL"])
        completed = []
        def instrumented(*args, **kwargs):
            e = original(*args, **kwargs)
            @event.listens_for(e, "after_cursor_execute")
            def fail(connection, cursor, statement, parameters, context, executemany):
                if statement in ddl:
                    completed.append(statement)
                    if len(completed) == 10:
                        cursor.execute("SELECT 1 / 0")
            return e
        with patch.object(p, "create_engine", instrumented):
            try:
                p.initialize([p.CONFIRM], env)
            except DBAPIError as error:
                require(getattr(error.orig, "pgcode", None) == "22012", "Wrong injected error")
            else:
                raise AssertionError("Injected fault not reached")
        require(len(completed) == 10 and empty() and comment() == pending, "DDL rollback incomplete")
        print("PASS LP-08: ten DDLs rolled back")
        # Inject after the marker COMMENT succeeds but before transaction
        # commit; both the already validated DDL and marker must roll back.
        marker_written = []
        def after_marker(*args, **kwargs):
            e = original(*args, **kwargs)
            @event.listens_for(e, "after_cursor_execute")
            def fail(connection, cursor, statement, parameters, context, executemany):
                if statement == p._CONSUME_SQL:
                    marker_written.append(True)
                    cursor.execute("SELECT 1 / 0")
            return e
        with patch.object(p, "create_engine", after_marker):
            try:
                p.initialize([p.CONFIRM], env)
            except DBAPIError as error:
                require(getattr(error.orig, "pgcode", None) == "22012", "Wrong marker fault")
            else:
                raise AssertionError("Marker fault not reached")
        require(marker_written == [True] and empty() and comment() == pending,
                "Marker/DDL rollback incomplete")
        print("PASS: marker and DDL roll back together")
        # BOOT-06: use the real transaction advisory lock. A separate
        # fixture connection holds it so both installers must pass their
        # pre-lock checks and queue before either can execute DDL.
        lock_sql = text("SELECT pg_catalog.pg_advisory_xact_lock(62060503)")
        waiting_sql = text("""
            SELECT count(*) FROM pg_catalog.pg_locks
            WHERE locktype='advisory' AND database=(
                SELECT oid FROM pg_catalog.pg_database
                WHERE datname=current_database())
              AND classid=0 AND objid=62060503 AND objsubid=1
              AND mode='ExclusiveLock' AND NOT granted
        """)
        with engine.begin() as gate:
            gate.execute(lock_sql)
            try:
                p.initialize([p.CONFIRM], env)
            except DBAPIError as error:
                require(getattr(error.orig, "pgcode", None) == "55P03",
                        "Wrong lock timeout SQLSTATE")
            else:
                raise AssertionError("Contended installation did not time out")
            require(empty() and comment() == pending,
                    "Lock timeout modified target")
        print("PASS BOOT-06: real lock timeout 55P03; target unchanged")

        def competing_install():
            try:
                p.initialize([p.CONFIRM], env)
            except p.LocalProvisionError as error:
                require(str(error) == "Local database already initialized",
                        "Competing installer rejected for wrong reason")
                return "rejected"
            return "installed"

        with ThreadPoolExecutor(max_workers=2) as pool:
            with engine.begin() as gate:
                gate.execute(lock_sql)
                attempts = [pool.submit(competing_install) for _ in range(2)]
                deadline = monotonic() + 3.5
                with engine.connect() as observer:
                    while observer.execute(waiting_sql).scalar_one() != 2:
                        require(not any(f.done() for f in attempts),
                                "Installer finished before real contention")
                        require(monotonic() < deadline,
                                "Two queued installers not observed")
                        sleep(0.025)
                require(empty() and comment() == pending,
                        "Queued installers modified target before lock")
            # Gate transaction releases the lock before waiting for workers.
            outcomes = sorted(f.result(timeout=45) for f in attempts)
        require(outcomes == ["installed", "rejected"],
                "Expected exactly one committed installer and one replay denial")
        print("PASS BOOT-06: two queued installers; one commit, one rejection")
        require(comment() == p.INSTALLED_MARKER, "Marker was not consumed")
        result = validate(load_contract(), inspect_schema(engine))
        require(result.passed and result.matched == 297, "Schema mismatch")
        print("PASS LP-07/10: fresh installation 297/297")
        try:
            p.initialize([p.CONFIRM], env)
        except p.LocalProvisionError as error:
            require(str(error) == "Local database already initialized" and comment() == p.INSTALLED_MARKER,
                    "Wrong repeat rejection")
        else:
            raise AssertionError("Repeat provisioning accepted")
        print("PASS LP-06/09: consumed marker rejects replay")
        with engine.begin() as conn:
            conn.execute(text("REVOKE CREATE, TEMPORARY ON DATABASE quizblast_local FROM PUBLIC"))
            conn.execute(text("REVOKE CREATE ON SCHEMA public FROM PUBLIC"))
            conn.execute(text("GRANT USAGE ON SCHEMA public TO qb_local_runtime"))
            conn.execute(text("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO qb_local_runtime"))
            conn.execute(text("GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO qb_local_runtime"))
        verify_runtime_schema(runtime)
        with runtime.begin() as conn:
            require(conn.execute(text("SELECT current_user")).scalar_one() == "qb_local_runtime", "Wrong runtime identity")
            conn.execute(text("INSERT INTO public.users(email,password_hash) VALUES ('local-ci@example.invalid','synthetic')"))
            require(conn.execute(text("SELECT count(*) FROM public.users")).scalar_one() == 1, "Runtime DML failed")
        with runtime.connect() as conn:
            tx = conn.begin()
            try:
                conn.execute(text("CREATE TABLE public.qb_denied(id integer)"))
            except DBAPIError as error:
                require(error.orig.pgcode == "42501", "Wrong denial")
            else:
                raise AssertionError("Runtime DDL allowed")
            finally:
                tx.rollback()
        print("PASS LP-11: restricted runtime guard, DML and DDL denial")
        result = validate(load_contract(), inspect_schema(engine))
        require(result.passed and result.matched == 297, "Final schema mismatch")
        print("PASS: final local installation schema 297/297")
    finally:
        runtime.dispose()
        engine.dispose()


if __name__ == "__main__":
    try:
        run()
    except Exception as error:
        print("LOCAL_INSTALL_FAILURE:" + type(error).__name__)
        sys.exit(1)
