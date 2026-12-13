"""Physical PostgreSQL smoke tests; run only on disposable hosted CI."""
import os
import unittest
from unittest.mock import patch

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.exc import DBAPIError

from sqlalchemy import create_engine, event, text
from sqlalchemy.pool import NullPool

from migration_integration.runner import (
    IsolationError, apply_baseline, configuration, isolated_transaction,
    load_revision, run_versioned_baseline, verify_connection,
)
from migrations.validation.postgres_inspector import inspect_schema
from migrations.validation.quizblast_profile import load_contract, validate


class PhysicalMigrationTests(unittest.TestCase):
    def test_01_baseline_creation(self):
        query = text("""
            SELECT c.relkind::text, count(*)
            FROM pg_catalog.pg_class c
            JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname='public'
            GROUP BY c.relkind
        """)
        with isolated_transaction() as conn:
            self.assertEqual(dict(conn.execute(query).tuples().all()), {})
        print("PASS: isolated PostgreSQL 16 and empty public relations")
        self.check_transaction_rollback()
        self.assertEqual(run_versioned_baseline(), 110)
        self.check_version_state()
        self.assertEqual(run_versioned_baseline(), 0)
        self.check_version_state()
        print("PASS: Alembic upgrade and repeated upgrade revision lifecycle")
        with isolated_transaction() as conn:
            counts = dict(conn.execute(query).tuples().all())
            self.assertEqual(counts, {"r": 25, "i": 54, "S": 5})
        print("PASS: baseline physical relations: tables=25 indexes=54 sequences=5")
        self.check_schema_equivalence()
        self.check_negative_cases()
        self.check_version_state()
        self.check_schema_equivalence()


    def check_transaction_rollback(self):
        before = self.inspect_actual()
        with self.assertRaises(DBAPIError) as caught:
            run_versioned_baseline(inject_failure=True)
        self.assertEqual(caught.exception.orig.pgcode, "22012")
        after = self.inspect_actual()
        self.assertTrue(validate(before, after).passed)
        with isolated_transaction() as conn:
            self.assertIsNone(conn.execute(text(
                "SELECT pg_catalog.to_regnamespace('qb_test_version')"
            )).scalar_one())
            self.assertEqual(conn.execute(text("""
                SELECT count(*) FROM pg_catalog.pg_class c
                JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname='public'
            """)).scalar_one(), 0)
        print("PASS: injected SQLSTATE 22012 after ten baseline DDL statements")
        print("PASS: full DDL and version schema rollback; initial inventory preserved")

    def check_version_state(self):
        with isolated_transaction() as conn:
            self.assertEqual(conn.execute(text("""
                SELECT version_num FROM qb_test_version.alembic_version
            """)).scalars().all(), ["0001_baseline"])
            ctx = MigrationContext.configure(
                conn, opts={"version_table_schema": "qb_test_version"}
            )
            self.assertEqual(ctx.get_current_heads(), ("0001_baseline",))
            self.assertEqual(conn.execute(text("""
                SELECT c.relname, c.relkind::text
                FROM pg_catalog.pg_class c
                JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname='qb_test_version'
                ORDER BY c.relname
            """)).tuples().all(), [
                ("alembic_version", "r"), ("alembic_version_pkc", "i"),
            ])
            self.assertEqual(conn.execute(text("""
                SELECT column_name, data_type, character_maximum_length, is_nullable
                FROM information_schema.columns
                WHERE table_schema='qb_test_version' AND table_name='alembic_version'
            """)).tuples().all(), [("version_num", "character varying", 32, "NO")])
        print("PASS: dedicated Alembic version table and revision verified")

    def inspect_actual(self):
        url, marker = configuration()
        engine = create_engine(url, poolclass=NullPool, echo=False,
                               hide_parameters=True,
                               connect_args={"connect_timeout": 5, "sslmode": "disable"})

        # Guard every physical checkout before handing it to the inspector.
        @event.listens_for(engine, "engine_connect")
        def guard(conn):
            with conn.begin():
                conn.execute(text("SET TRANSACTION READ ONLY"))
                conn.execute(text("SET LOCAL statement_timeout = '5s'"))
                verify_connection(conn, marker)

        try:
            actual = inspect_schema(engine)
        finally:
            engine.dispose()
        return actual

    def check_schema_equivalence(self):
        expected = load_contract()
        actual = self.inspect_actual()
        result = validate(expected, actual)
        for name in sorted(expected):
            print(f"SCHEMA_COUNT {name}: expected={len(expected[name])} actual={len(actual[name])}")
        for difference in result.differences:
            print(f"SCHEMA_DRIFT {difference.section} {difference.kind} {difference.fields}")
        self.assertTrue(result.passed, "Physical schema differs from V1")
        self.assertEqual(result.matched, 297)
        print("PASS: strict physical schema equivalence 297/297")


    def check_negative_cases(self):
        # All mutations below are restricted to the guarded disposable database.
        for name, value in (
            ("GITHUB_ACTIONS", "false"),
            ("RUNNER_ENVIRONMENT", "self-hosted"),
            ("QB_PHYSICAL_TEST", "0"),
            ("DATABASE_URL", "synthetic-forbidden"),
            ("MIGRATION_DB_URL", "synthetic-forbidden"),
            ("SCHEMA_VALIDATION_DB_URL", "synthetic-forbidden"),
            ("PGHOST", "synthetic-forbidden"),
            ("QB_TEST_PORT", "0"),
            ("QB_TEST_PASSWORD", "invalid"),
        ):
            with self.subTest(environment=name):
                with patch.dict(os.environ, {name: value}):
                    with self.assertRaises(IsolationError):
                        configuration()
        print("PASS: nine invalid environment configurations rejected")

        wrong = "0" * 64 if os.environ["QB_TEST_MARKER"] != "0" * 64 else "1" * 64
        with patch.dict(os.environ, {"QB_TEST_MARKER": wrong}):
            with self.assertRaisesRegex(IsolationError, "identity mismatch"):
                with isolated_transaction():
                    self.fail("Wrong marker reached transaction body")
        print("PASS: wrong physical database marker rejected")

        with self.assertRaisesRegex(RuntimeError, "empty application schema"):
            apply_baseline()
        print("PASS: existing schema migration rejected")

        with isolated_transaction() as conn:
            with Operations.context(MigrationContext.configure(conn)):
                with self.assertRaisesRegex(RuntimeError, "downgrade is prohibited"):
                    load_revision()["downgrade"]()
        print("PASS: downgrade rejected")

        # A physical mutation is committed, inspected via a different read-only
        # connection, then reversed. The container is discarded on any failure.
        self.check_drift(
            "CREATE TABLE public.qb_test_extra (id integer)",
            "DROP TABLE public.qb_test_extra",
            "tables", "UNEXPECTED",
        )
        self.check_drift(
            "DROP INDEX public.ix_users_id",
            "CREATE INDEX ix_users_id ON public.users USING btree (id)",
            "indexes", "MISSING",
        )
        self.check_drift(
            "ALTER TABLE public.users ALTER COLUMN email DROP NOT NULL",
            "ALTER TABLE public.users ALTER COLUMN email SET NOT NULL",
            "columns", "MODIFIED", "not_null",
        )

        with self.assertRaises(DBAPIError) as caught:
            with isolated_transaction() as conn:
                conn.execute(text("SET TRANSACTION READ ONLY"))
                conn.execute(text("CREATE TABLE public.qb_readonly_probe (id integer)"))
        self.assertEqual(caught.exception.orig.pgcode, "25006")
        print("PASS: PostgreSQL rejected DDL in read-only transaction (25006)")

    def check_drift(self, mutation, reversal, section, kind, field=None):
        expected = load_contract()
        with isolated_transaction() as conn:
            conn.execute(text(mutation))
        try:
            result = validate(expected, self.inspect_actual())
            self.assertFalse(result.passed)
            self.assertTrue(any(
                d.section == section and d.kind == kind
                and (field is None or field in d.fields)
                for d in result.differences
            ), "Expected physical drift was not detected")
            print(f"PASS: physical drift detected {section} {kind}")
        finally:
            with isolated_transaction() as conn:
                conn.execute(text(reversal))
        self.assertTrue(validate(expected, self.inspect_actual()).passed)


if __name__ == "__main__":
    unittest.main()
