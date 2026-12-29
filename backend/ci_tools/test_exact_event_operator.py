"""A03-S14: original report acceptance with distinct CI-only credentials.

The exchange carries only synthetic fixture identifiers, CLI arguments and
return codes. Neither container gets the other's password, Docker socket,
owner credential or network. The fixture-expiry operation is test-only.
"""
import json
import os
from pathlib import Path
import re
import secrets
import sys
import time
import unittest
from unittest.mock import patch
from uuid import UUID

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.pool import NullPool

from ci_tools.runtime_acl_candidate import expected_columns, verify_effective_acl
from local_tools import provision_database as p

EXCHANGE = Path("/s14")
TOTAL = 11
CASES = (
    "test_live_multi_quiz_display_follows_active_step_and_requires_its_result",
    "test_step_sessions_are_independent_and_report_by_room_instance",
    "test_host_player_display_and_completed_restart_guard",
)
PASSWORDS = {"QB_LOCAL_TEST_OPERATOR_PASSWORD", "QB_LOCAL_TEST_RUNTIME_PASSWORD"}


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def isolated_url(mode):
    require(os.getenv("GITHUB_ACTIONS") == "true" and
            os.getenv("RUNNER_ENVIRONMENT") == "github-hosted", "Hosted CI required")
    key = "QB_LOCAL_TEST_" + mode.upper() + "_PASSWORD"
    require(PASSWORDS.intersection(os.environ) == {key}, "S14 credential separation")
    require(not {"DATABASE_URL", "MIGRATION_DB_URL", "SCHEMA_VALIDATION_DB_URL",
                 "QB_LOCAL_MIGRATOR_PASSWORD", "QB_OPERATOR_DATABASE_URL",
                 "QB_OPERATOR_DATABASE_ROLE"}.intersection(os.environ), "S14 unexpected credential")
    password = os.environ[key]
    require(re.fullmatch(r"[0-9a-f]{64}", password) is not None, "S14 credential format")
    return URL.create("postgresql+psycopg2", username="qb_local_" + mode,
                      password=password, database=p.DATABASE,
                      query={"host": p.SOCKET, "port": "5432"})


def put(path, value):
    temporary = path.with_suffix(".tmp")
    require(not path.exists() and not temporary.exists(), "S14 exchange replay")
    with temporary.open("x", encoding="utf-8") as output:
        json.dump(value, output)
    temporary.rename(path)


def get(path, seconds):
    deadline = time.monotonic() + seconds
    while not path.exists():
        require(time.monotonic() < deadline, "S14 exchange timeout")
        time.sleep(0.05)
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 4096,
            "S14 invalid exchange message")
    return json.loads(path.read_text(encoding="utf-8"))


def operator():
    url = isolated_url("operator")
    from app.services import extend_event_report as cli
    os.environ[cli.OPERATOR_URL_ENV] = url.render_as_string(hide_password=False)
    os.environ[cli.OPERATOR_ROLE_ENV] = url.username
    engine = create_engine(url, poolclass=NullPool, hide_parameters=True,
                           connect_args={"connect_timeout": 5})

    def verify(conn):
        cli.verify_operator(conn, url)
        target = conn.execute(text("""
            SELECT inet_server_addr() IS NULL AND inet_client_addr() IS NULL,
                   pg_catalog.shobj_description(d.oid,'pg_database'),
                   pg_catalog.pg_get_userbyid(d.datdba)
            FROM pg_catalog.pg_database d WHERE d.datname=current_database()
        """)).one()
        require(tuple(target) == (True, p.INSTALLED_MARKER, p.ROLE),
                "S14 operator target rejected")

    counts = {"extended": 0, "rejected": 0, "expired": 0}
    try:
        with engine.begin() as conn:
            verify(conn)
        for index in range(1, TOTAL + 1):
            request = get(EXCHANGE / f"request-{index}.json", 90)
            require(isinstance(request, dict), "S14 invalid request")
            if set(request) == {"argv"}:
                argv = request["argv"]
                require(isinstance(argv, list) and len(argv) in (3, 5)
                        and all(isinstance(v, str) and len(v) <= 100 for v in argv)
                        and argv[0] == "extend_event_report"
                        and (len(argv) == 3 or argv[3] == "--step-id"),
                        "S14 invalid CLI request")
                with engine.begin() as conn:
                    verify(conn)
                with patch("sys.argv", argv):
                    try:
                        cli.main()
                    except SystemExit as error:
                        require(error.code == 2, "S14 unexpected CLI exit")
                        result = 2
                    else:
                        result = 0
                counts["extended" if result == 0 else "rejected"] += 1
            elif set(request) == {"expire", "identity"}:
                table = request["expire"]
                identity = request["identity"]
                require(table in cli.REPORT_TABLES and isinstance(identity, str),
                        "S14 unsupported expiry fixture")
                UUID(identity)
                key = "event_id" if table == "event_reports" else "instance_id"
                with engine.begin() as conn:
                    verify(conn)
                    updated = conn.execute(text(
                        f"UPDATE public.{table} SET expires_at=CURRENT_TIMESTAMP - interval '1 second' "
                        f"WHERE {key}=:identity AND expires_at>CURRENT_TIMESTAMP"
                    ), {"identity": identity})
                    require(updated.rowcount == 1, "S14 expiry fixture did not update one report")
                counts["expired"] += 1
                result = 0
            else:
                raise AssertionError("S14 unsupported request")
            put(EXCHANGE / f"response-{index}.json", {"code": result})
        require(counts == {"extended": 2, "rejected": 6, "expired": 3},
                "S14 operator operation inventory changed")
        print("PASS A03-S14: distinct operator process: 2 extensions, 6 rejections, 3 expiry fixtures")
    finally:
        engine.dispose()


def runtime():
    url = isolated_url("runtime")
    os.environ["DATABASE_URL"] = url.render_as_string(hide_password=False)
    os.environ["SECRET_KEY"] = secrets.token_hex(32)
    os.environ["QB_POLL_ENABLED"] = "0"
    os.environ["QB_PUBLISH_INITIAL_CONTENT"] = ""
    import app.main as app
    from app.tests.test_event_sessions import EventSessionsAcceptance

    kwargs = dict(database=p.DATABASE, role=url.username, owner=p.ROLE,
                  installed_marker=p.INSTALLED_MARKER)
    expected = (25, len(expected_columns()), 5)
    index = 0

    def exchange(request):
        nonlocal index
        index += 1
        require(index <= TOTAL, "S14 unexpected fixture operation")
        put(EXCHANGE / f"request-{index}.json", request)
        response = get(EXCHANGE / f"response-{index}.json", 40)
        require(response in ({"code": 0}, {"code": 2}), "S14 invalid fixture response")
        return response["code"]

    class ExactEventReports(EventSessionsAcceptance):
        def tearDown(self):
            # Immutable rows remain in the disposable cluster.
            pass

        def extend_report_fixture(self, argv):
            code = exchange({"argv": argv})
            if code:
                raise SystemExit(code)

        def expire_report_fixture(self, model, identity):
            require(model in (app.EventReport, app.EventStepReport), "S14 unsupported report")
            require(exchange({"expire": model.__tablename__, "identity": str(identity)}) == 0,
                    "S14 expiry fixture failed")

    try:
        require(verify_effective_acl(app.engine, **kwargs) == expected,
                "S14 initial runtime ACL not exact")
        suite = unittest.TestSuite(ExactEventReports(name) for name in CASES)
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        require(result.wasSuccessful() and result.testsRun == 3 and not result.skipped
                and index == TOTAL, "S14 exact Event report acceptance failed")
        require(verify_effective_acl(app.engine, **kwargs) == expected,
                "S14 final runtime ACL drift")
        print("PASS A03-S14: all 3 remaining original Event acceptance cases; exact ACL unchanged")
    finally:
        app.engine.dispose()


if __name__ == "__main__":
    try:
        require(len(sys.argv) == 2 and sys.argv[1] in ("runtime", "operator"), "S14 mode required")
        (runtime if sys.argv[1] == "runtime" else operator)()
    except Exception as error:
        print("S14_FAILURE:" + type(error).__name__)
        sys.exit(1)
