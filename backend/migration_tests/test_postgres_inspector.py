"""Database-free tests of PostgreSQL catalog adapter."""
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import MagicMock

FILE = Path(__file__).resolve().parents[1] / "migrations/validation/postgres_inspector.py"
SPEC = importlib.util.spec_from_file_location("qb_postgres_inspector", FILE)
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)


class InspectorTests(unittest.TestCase):
    def setUp(self):
        self.engine = MagicMock()
        self.engine.dialect.name = "postgresql"
        self.conn = self.engine.connect.return_value.__enter__.return_value
        self.answers = {
            "SHOW transaction_read_only": "on",
            "SHOW transaction_isolation": "repeatable read",
            "SHOW statement_timeout": "10s",
            "SHOW lock_timeout": "5s",
            "SHOW search_path": "pg_catalog, public",
            "SHOW server_version_num": "160011",
        }
        self.calls = []
        self.conn.execute.side_effect = self.execute

    def execute(self, statement):
        sql = str(statement)
        self.calls.append(sql)
        result = MagicMock()
        result.scalar_one.return_value = self.answers.get(sql)
        result.mappings.return_value = [{"example": "metadata"}]
        return result

    def test_success(self):
        actual = module.inspect_schema(self.engine)
        self.assertEqual(set(actual), set(module.QUERIES))
        self.assertEqual(actual["tables"], [{"example": "metadata"}])

    def test_other_database(self):
        self.engine.dialect.name = "sqlite"
        with self.assertRaises(module.InspectorSecurityError):
            module.inspect_schema(self.engine)
        self.engine.connect.assert_not_called()

    def check_guard(self, key, value):
        self.answers[key] = value
        with self.assertRaises(module.InspectorSecurityError):
            module.inspect_schema(self.engine)
        self.assertFalse(any(sql in module.QUERIES.values() for sql in self.calls))

    def test_read_only(self):
        self.check_guard("SHOW transaction_read_only", "off")

    def test_isolation(self):
        self.check_guard("SHOW transaction_isolation", "read committed")

    def test_statement_timeout(self):
        self.check_guard("SHOW statement_timeout", "0")

    def test_lock_timeout(self):
        self.check_guard("SHOW lock_timeout", "0")

    def test_search_path(self):
        self.check_guard("SHOW search_path", "public")

    def test_version(self):
        self.check_guard("SHOW server_version_num", "150000")

    def test_connection_error_redacted(self):
        self.engine.connect.side_effect = RuntimeError("synthetic-secret")
        with self.assertRaisesRegex(module.InspectorError, "^Catalog inspection failed$"):
            module.inspect_schema(self.engine)

    def test_query_error_closes_contexts(self):
        original = self.execute
        def fail(statement):
            if str(statement) == module.QUERIES["tables"]:
                raise RuntimeError("synthetic-secret")
            return original(statement)
        self.conn.execute.side_effect = fail
        with self.assertRaisesRegex(module.InspectorError, "^Catalog inspection failed$"):
            module.inspect_schema(self.engine)
        self.conn.begin.return_value.__exit__.assert_called_once()
        self.engine.connect.return_value.__exit__.assert_called_once()

    def test_success_closes_contexts(self):
        module.inspect_schema(self.engine)
        self.conn.begin.return_value.__exit__.assert_called_once()
        self.engine.connect.return_value.__exit__.assert_called_once()

    def test_catalog_only(self):
        module.inspect_schema(self.engine)
        self.assertEqual(self.calls[-len(module.QUERIES):], list(module.QUERIES.values()))
        for sql in module.QUERIES.values():
            self.assertTrue(sql.startswith("SELECT "))
            self.assertIn("pg_catalog.", sql)
            self.assertNotIn("last_value", sql)


if __name__ == "__main__":
    unittest.main()
