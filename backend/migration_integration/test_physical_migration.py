"""Physical PostgreSQL smoke tests; run only on disposable hosted CI."""
import unittest

from sqlalchemy import text

from migration_integration.runner import apply_baseline, isolated_transaction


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


if __name__ == "__main__":
    unittest.main()
