"""Real app import failures and recovery on disposable hosted CI only."""
import os
import secrets
import subprocess
import sys
import time

from sqlalchemy import text

from ci_tools.provision_database import configuration
from ci_tools.restricted_runtime import engine_for, ROLE
from ci_tools.test_physical_runtime_guard import verify_identity, check_contract, require, probe


def child(url, expected=None, delayed=None):
    env = dict(os.environ)
    env["DATABASE_URL"] = url.render_as_string(hide_password=False)
    # The child receives only its own runtime credential, not admin/test secrets.
    for key in ("QB_CI_RUNTIME_PASSWORD", "QB_CI_PROVISION_MARKER", "QB_DB_PASSWORD"):
        env.pop(key, None)
    started = time.monotonic()
    with subprocess.Popen([sys.executable, "-c", "import app.main; print('QB_STARTUP_OK')"],
                          env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True) as proc:
        try:
            if delayed:
                time.sleep(3)
                require(proc.poll() is None, "Startup did not wait for transient recovery")
                delayed()
            output, _ = proc.communicate(timeout=45)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
    elapsed = time.monotonic() - started
    require(url.password not in output and env["DATABASE_URL"] not in output,
            "Credential leaked in startup output")
    require(os.environ["QB_CI_RUNTIME_PASSWORD"] not in output, "Runtime secret leaked")
    if expected:
        require(proc.returncode != 0 and "QB_STARTUP_OK" not in output,
                "Invalid startup accepted")
        require(any(message in output for message in expected), "Unexpected startup error")
    else:
        require(proc.returncode == 0 and "QB_STARTUP_OK" in output, "Startup recovery failed")
    return elapsed


def run():
    url, marker = configuration()
    password = os.environ["QB_CI_RUNTIME_PASSWORD"]
    runtime = url.set(username=ROLE, password=password)
    admin = engine_for(url)
    def execute(sql):
        with admin.begin() as conn:
            verify_identity(conn, marker)
            conn.execute(text(sql))
    try:
        with admin.begin() as conn:
            verify_identity(conn, marker)
        check_contract(admin)
        child(runtime)
        # Loopback port 1 is unreachable in this isolated backend container.
        seconds = child(runtime.set(host="127.0.0.1", port=1),
                        ("Runtime database unavailable",))
        require(7 <= seconds < 45, "Unexpected retry duration")
        print(f"PASS SFR-01: unavailable endpoint rejected in {seconds:.2f}s")
        wrong = secrets.token_hex(32)
        child(runtime.set(password=wrong),
              ("Runtime database unavailable", "Runtime database connection rejected"))
        print("PASS SFR-02/SFR-09: wrong credential rejected; output sanitized")
        missing = ("Runtime required schema missing or shadowed",)
        unique = ("Runtime required unique keys missing",)
        with admin.connect() as conn:
            verify_identity(conn, marker)
            conn.rollback()
            conn.execution_options(isolation_level="AUTOCOMMIT")
            conn.execute(text("CREATE DATABASE qb_sfr_empty"))
        try:
            child(runtime.set(database="qb_sfr_empty"), missing)
            empty = engine_for(url.set(database="qb_sfr_empty"))
            try:
                with empty.begin() as conn:
                    require(conn.execute(text("SELECT count(*) FROM pg_catalog.pg_tables WHERE schemaname='public'")).scalar_one() == 0,
                            "Empty database was modified")
            finally:
                empty.dispose()
        finally:
            with admin.connect() as conn:
                verify_identity(conn, marker)
                conn.rollback()
                conn.execution_options(isolation_level="AUTOCOMMIT")
                conn.execute(text("DROP DATABASE qb_sfr_empty"))
        print("PASS SFR-03: empty database rejected without repair")
        with probe(admin, marker,
                   ["ALTER TABLE public.questions RENAME COLUMN explanation TO qb_sfr_explanation"],
                   ["ALTER TABLE public.questions RENAME COLUMN qb_sfr_explanation TO explanation"]):
            child(runtime, missing)
            with admin.begin() as conn:
                verify_identity(conn, marker)
                require(conn.execute(text("SELECT count(*) FROM information_schema.columns WHERE table_schema='public' AND table_name='questions' AND column_name='explanation'")).scalar_one() == 0,
                        "Unexpected automatic column repair")
        print("PASS SFR-04/SFR-06: missing column rejected without repair")
        with probe(admin, marker,
                   ["DROP INDEX public.ix_import_history_session_id"],
                   ["CREATE UNIQUE INDEX ix_import_history_session_id ON public.import_history USING btree (session_id)"]):
            child(runtime, unique)
            with admin.begin() as conn:
                verify_identity(conn, marker)
                require(conn.execute(text("SELECT to_regclass('public.ix_import_history_session_id') IS NULL")).scalar_one(),
                        "Unexpected automatic index repair")
        print("PASS SFR-05: missing unique index rejected without repair")
        # Disable only the dedicated runtime login temporarily, restore during retry.
        execute("ALTER ROLE qb_ci_runtime NOLOGIN")
        try:
            seconds = child(runtime, delayed=lambda: execute("ALTER ROLE qb_ci_runtime LOGIN"))
        finally:
            execute("ALTER ROLE qb_ci_runtime LOGIN")
        print(f"PASS SFR-07: temporary login outage recovered in {seconds:.2f}s")
        child(runtime)
        check_contract(admin)
        print("PASS SFR-10: schema equivalence 297/297 after startup failures")
    finally:
        admin.dispose()


if __name__ == "__main__":
    try:
        run()
    except Exception:
        raise SystemExit("Startup failure verification failed") from None
