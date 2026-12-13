"""Physical PostgreSQL smoke tests; run only on disposable hosted CI."""
import unittest

from sqlalchemy import create_engine, event, text
from sqlalchemy.pool import NullPool

from migration_integration.runner import (
    apply_baseline, configuration, isolated_transaction, verify_connection,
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
        apply_baseline()
        with isolated_transaction() as conn:
            counts = dict(conn.execute(query).tuples().all())
            self.assertEqual(counts, {"r": 25, "i": 54, "S": 5})
        print("PASS: baseline physical relations: tables=25 indexes=54 sequences=5")
        self.check_schema_equivalence()

    def check_schema_equivalence(self):
        expected = load_contract()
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
        result = validate(expected, actual)
        for name in sorted(expected):
            print(f"SCHEMA_COUNT {name}: expected={len(expected[name])} actual={len(actual[name])}")
        for difference in result.differences:
            print(f"SCHEMA_DRIFT {difference.section} {difference.kind} {difference.fields}")
        self.assertTrue(result.passed, "Physical schema differs from V1")
        self.assertEqual(result.matched, 297)
        print("PASS: strict physical schema equivalence 297/297")


if __name__ == "__main__":
    unittest.main()
