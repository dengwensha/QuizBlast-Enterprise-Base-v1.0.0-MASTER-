"""A03-S11: existing Poll acceptance under the exact candidate runtime ACL.

Run only after S10's positive candidate verification, on the same disposable
networkless fixture. The application/test process receives no owner credential.
The original tests' privileged cleanup is intentionally not executed here;
all data is synthetic and the workflow destroys the entire fixture afterward.
The original broad-role regression continues to run unchanged separately.
"""
import os
import re
import secrets
import sys
import unittest

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from ci_tools.runtime_acl_candidate import expected_columns, verify_effective_acl
from local_tools import provision_database as p

ROLE = "qb_local_runtime"


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def main():
    require(os.getenv("GITHUB_ACTIONS") == "true" and
            os.getenv("RUNNER_ENVIRONMENT") == "github-hosted", "Hosted CI required")
    require(not {"DATABASE_URL","MIGRATION_DB_URL","SCHEMA_VALIDATION_DB_URL",
                 "QB_LOCAL_MIGRATOR_PASSWORD","QB_LOCAL_TEST_OPERATOR_PASSWORD",
                 "QB_OPERATOR_DATABASE_URL"}.intersection(os.environ),
            "Unexpected database credential in S11 process")
    password = os.environ["QB_LOCAL_TEST_RUNTIME_PASSWORD"]
    require(re.fullmatch(r"[0-9a-f]{64}", password) is not None, "S11 runtime credential")
    url = URL.create("postgresql+psycopg2", username=ROLE, password=password,
                     database=p.DATABASE, query={"host":p.SOCKET,"port":"5432"})
    kwargs = dict(database=p.DATABASE, role=ROLE, owner=p.ROLE, installed_marker=p.INSTALLED_MARKER)
    engine = create_engine(url, poolclass=NullPool, hide_parameters=True,
                           connect_args={"connect_timeout":5})
    tables = ("poll_definitions","poll_sessions","poll_participants","poll_votes","poll_import_batches")
    try:
        require(verify_effective_acl(engine, **kwargs) == (25,len(expected_columns()),5),
                "S11 candidate ACL not exact")
        with engine.begin() as conn:
            for table in tables:
                require(conn.execute(text(f"SELECT count(*) FROM public.{table}")).scalar_one() == 0,
                        "S11 needs empty poll fixture")
        print("PASS A03-S11: pre-test exact runtime ACL; empty poll fixture")
    finally:
        engine.dispose()

    # Set only this process's application configuration, never provision/repair.
    os.environ["DATABASE_URL"] = url.render_as_string(hide_password=False)
    os.environ["SECRET_KEY"] = secrets.token_hex(32)
    os.environ["QB_POLL_ENABLED"] = "1"
    os.environ["POLL_JOIN_MAX_NEW_IDENTITIES"] = "200"
    os.environ["POLL_JOIN_WINDOW_SECONDS"] = "60"
    import app.main as app
    from app.tests.test_poll_voting import PollVoteAcceptance
    from app.tests.test_poll_definitions import PollDefinitionsAcceptance
    from app.tests.test_poll_registration import PollRegistrationAcceptance
    from app.tests.test_poll_results import PollResultsAcceptance
    from app.tests.test_poll_excel_preview import PollExcelPreviewAcceptance

    class DisposableFixture:
        def tearDown(self):
            # Original tearDown deletes immutable ballots/users/import history.
            # Do not elevate runtime or patch the application's DB session.
            pass

    class ExactVoting(DisposableFixture, PollVoteAcceptance):
        pass

    class ExactDefinitions(DisposableFixture, PollDefinitionsAcceptance):
        pass

    class ExactRegistration(DisposableFixture, PollRegistrationAcceptance):
        pass

    class ExactResults(DisposableFixture, PollResultsAcceptance):
        pass

    class ExactImport(DisposableFixture, PollExcelPreviewAcceptance):
        pass

    try:
        # Confirm the actual app engine (not just the helper connection) matches
        # the candidate role and effective ACL before starting the HTTP server.
        require(verify_effective_acl(app.engine, **kwargs) == (25,len(expected_columns()),5),
                "S11 application runtime ACL not exact")
        loader = unittest.TestLoader()
        suite = unittest.TestSuite()
        # This existing test asserts the GLOBAL vote count is zero. Run first
        # against the empty fixture; other tests assert participant/session scope.
        first = "test_cross_session_invalid_token_and_invalid_choice"
        suite.addTest(ExactVoting(first))
        for name in loader.getTestCaseNames(ExactVoting):
            if name != first:
                suite.addTest(ExactVoting(name))
        for case in (ExactDefinitions,ExactRegistration,ExactResults,ExactImport):
            suite.addTests(loader.loadTestsFromTestCase(case))
        require(suite.countTestCases() == 42, "S11 chosen original test inventory changed")
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        require(result.wasSuccessful() and result.testsRun == 42 and not result.skipped,
                "S11 exact ACL Poll regression failed")

        # The actual API has written records. Check database-level immutability
        # on existing rows, with rollback even if a denial unexpectedly fails.
        with app.engine.begin() as conn:
            before = {table:conn.execute(text(f"SELECT count(*) FROM public.{table}")).scalar_one()
                      for table in tables}
        require(all(n > 0 for n in before.values()), "S11 expected durable poll records missing")
        for sql in (
            "UPDATE public.poll_votes SET option_index=option_index",
            "DELETE FROM public.poll_votes",
            "DELETE FROM public.poll_participants",
            "DELETE FROM public.poll_definitions",
            "DELETE FROM public.poll_sessions",
            "DELETE FROM public.poll_import_batches",
        ):
            with app.engine.connect() as conn:
                tx = conn.begin()
                try:
                    try:
                        conn.execute(text(sql))
                    except DBAPIError as error:
                        require(getattr(error.orig,"pgcode",None) == "42501",
                                "Unexpected Poll denial SQLSTATE")
                    else:
                        raise AssertionError("S11 immutable data mutation allowed")
                finally:
                    tx.rollback()
        with app.engine.begin() as conn:
            after = {table:conn.execute(text(f"SELECT count(*) FROM public.{table}")).scalar_one()
                     for table in tables}
        require(after == before, "S11 denied statements changed durable records")
        require(verify_effective_acl(app.engine, **kwargs) == (25,len(expected_columns()),5),
                "S11 final application runtime ACL drift")
        print("PASS A03-S11: 42 actual Poll tests under exact runtime ACL; no skips")
        print("PASS A03-S11: immutable poll records denied 42501; counts and effective ACL unchanged")
    finally:
        app.engine.dispose()


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("S11_EXACT_POLL_FAILURE:" + type(error).__name__)
        sys.exit(1)
