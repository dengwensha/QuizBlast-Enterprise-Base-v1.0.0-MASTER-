"""A03-S13: existing Event Sessions acceptance on the exact candidate ACL.

Original broad-role suite remains unchanged. Three original cases require
operator-only report expiry fixture writes; they are deliberately NOT counted
as candidate-runtime acceptance. Cover these separately with isolated operator
and runtime processes. The disposable cluster owns fixture cleanup.
"""
import os
import re
import secrets
import sys
import unittest

from sqlalchemy import text
from sqlalchemy.engine import URL
from sqlalchemy.exc import DBAPIError

from ci_tools.runtime_acl_candidate import expected_columns, verify_effective_acl
from local_tools import provision_database as p

ROLE = "qb_local_runtime"
OPERATOR_FIXTURES = frozenset({
    "test_live_multi_quiz_display_follows_active_step_and_requires_its_result",
    "test_step_sessions_are_independent_and_report_by_room_instance",
    "test_host_player_display_and_completed_restart_guard",
})


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def main():
    require(os.getenv("GITHUB_ACTIONS") == "true" and
            os.getenv("RUNNER_ENVIRONMENT") == "github-hosted", "Hosted CI required")
    require(not {"DATABASE_URL", "MIGRATION_DB_URL", "SCHEMA_VALIDATION_DB_URL",
                 "QB_LOCAL_MIGRATOR_PASSWORD", "QB_LOCAL_TEST_OPERATOR_PASSWORD",
                 "QB_OPERATOR_DATABASE_URL", "QB_OPERATOR_DATABASE_ROLE"}.intersection(os.environ),
            "Unexpected database credential in S13 process")
    password = os.environ["QB_LOCAL_TEST_RUNTIME_PASSWORD"]
    require(re.fullmatch(r"[0-9a-f]{64}", password) is not None, "S13 runtime credential")
    url = URL.create("postgresql+psycopg2", username=ROLE, password=password,
                     database=p.DATABASE, query={"host": p.SOCKET, "port": "5432"})
    kwargs = dict(database=p.DATABASE, role=ROLE, owner=p.ROLE,
                  installed_marker=p.INSTALLED_MARKER)
    expected = (25, len(expected_columns()), 5)
    os.environ["DATABASE_URL"] = url.render_as_string(hide_password=False)
    os.environ["SECRET_KEY"] = secrets.token_hex(32)
    os.environ["QB_POLL_ENABLED"] = "0"
    os.environ["QB_PUBLISH_INITIAL_CONTENT"] = ""
    import app.main as app
    from app.tests.test_event_sessions import EventSessionsAcceptance

    class ExactEvent(EventSessionsAcceptance):
        def tearDown(self):
            # Original cleanup deletes immutable identities, links and users.
            # Synthetic records stay in the isolated disposable fixture.
            pass

    try:
        require(verify_effective_acl(app.engine, **kwargs) == expected,
                "S13 application runtime ACL not exact")
        loader = unittest.TestLoader()
        names = set(loader.getTestCaseNames(ExactEvent))
        require(len(names) == 21 and OPERATOR_FIXTURES <= names,
                "S13 original Event case inventory changed")
        selected = names - OPERATOR_FIXTURES
        # Exercise restoration before adding the other Event fixtures.
        first = "test_startup_restores_same_event_room"
        require(first in selected and len(selected) == 18, "S13 selected inventory changed")
        suite = unittest.TestSuite([ExactEvent(first)] +
                                   [ExactEvent(name) for name in sorted(selected - {first})])
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        require(result.wasSuccessful() and result.testsRun == 18 and not result.skipped,
                "S13 exact ACL Event regression failed")

        # Verify operator-only expiry mutation and immutable link deletion
        # against the actual runtime session; rollback every attempt.
        tables = ("event_drafts", "event_runs", "event_game_sessions",
                  "event_step_sessions", "event_reports", "event_step_reports")
        with app.engine.begin() as conn:
            before = {table: conn.execute(text(f"SELECT count(*) FROM public.{table}")).scalar_one()
                      for table in tables}
        require(all(before[t] > 0 for t in ("event_drafts", "event_runs", "event_game_sessions")),
                "S13 expected durable Event records missing")
        for sql in (
            "UPDATE public.event_reports SET expires_at=expires_at",
            "UPDATE public.event_step_reports SET expires_at=expires_at",
            "DELETE FROM public.event_game_sessions",
            "DELETE FROM public.event_step_sessions",
            "DELETE FROM public.event_runs",
        ):
            with app.engine.connect() as conn:
                tx = conn.begin()
                try:
                    try:
                        conn.execute(text(sql))
                    except DBAPIError as error:
                        require(getattr(error.orig, "pgcode", None) == "42501",
                                "Unexpected Event denial SQLSTATE")
                    else:
                        raise AssertionError("S13 forbidden Event mutation allowed")
                finally:
                    tx.rollback()
        with app.engine.begin() as conn:
            after = {table: conn.execute(text(f"SELECT count(*) FROM public.{table}")).scalar_one()
                     for table in tables}
        require(after == before, "S13 denied statements changed durable records")
        require(verify_effective_acl(app.engine, **kwargs) == expected,
                "S13 final application runtime ACL drift")
        print("PASS A03-S13: 18 selected original Event tests under exact runtime ACL; no skips")
        print("PASS A03-S13: five forbidden Event mutations denied 42501; counts and ACL unchanged")
        print("OPEN A03-S13: three original operator-expiry fixture cases require separate proof")
    finally:
        app.engine.dispose()


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("S13_EXACT_EVENT_FAILURE:" + type(error).__name__)
        sys.exit(1)
