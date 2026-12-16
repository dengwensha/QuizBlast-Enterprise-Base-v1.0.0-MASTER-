"""Startup guard unit tests; no database connection."""
import unittest
from unittest.mock import MagicMock, Mock

from sqlalchemy.exc import OperationalError
from app.services import runtime_schema_guard as guard


class RuntimeSchemaGuardTests(unittest.TestCase):
    def setUp(self):
        self.engine = MagicMock()
        self.engine.dialect.name = "postgresql"
        self.conn = self.engine.connect.return_value
        self.conn.__enter__.return_value = self.conn
        self.sleep = Mock()
        self.columns = [(t, c) for t, cs in guard.REQUIRED_COLUMNS.items() for c in cs.split()]
        self.keys = list(guard.REQUIRED_UNIQUE_KEYS)

        def execute(statement):
            sql = str(statement)
            result = MagicMock()
            if sql == "SHOW transaction_read_only":
                result.scalar_one.return_value = "on"
            elif sql == "SHOW server_version_num":
                result.scalar_one.return_value = "160000"
            elif "pg_index" in sql:
                return self.keys
            elif "pg_attribute a" in sql:
                return self.columns
            return result
        self.conn.execute.side_effect = execute

    def run_guard(self):
        guard.verify_runtime_schema(self.engine, sleep=self.sleep)

    def test_valid_schema(self):
        self.run_guard()
        self.sleep.assert_not_called()
        self.assertEqual(self.engine.connect.call_count, 1)
        sql = [str(c.args[0]) for c in self.conn.execute.call_args_list]
        self.assertEqual(sql[0], "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        self.assertTrue(all(s.strip().split()[0] in ("SET", "SHOW", "SELECT") for s in sql))

    def test_missing_column(self):
        self.columns.pop()
        with self.assertRaisesRegex(guard.StartupGuardError, "schema missing"):
            self.run_guard()
        self.sleep.assert_not_called()

    def test_missing_unique_key(self):
        self.keys.pop()
        with self.assertRaisesRegex(guard.StartupGuardError, "unique keys missing"):
            self.run_guard()
        self.sleep.assert_not_called()

    def test_compatible_extra_column(self):
        self.columns.append(("users", "future_column"))
        self.run_guard()

    def test_non_postgres(self):
        self.engine.dialect.name = "sqlite"
        with self.assertRaises(guard.StartupGuardError):
            self.run_guard()
        self.engine.connect.assert_not_called()

    def test_connection_retries_bounded(self):
        self.engine.connect.side_effect = OperationalError(None, None, Exception("sensitive"))
        with self.assertRaisesRegex(guard.StartupGuardError, "^Runtime database unavailable$"):
            self.run_guard()
        self.assertEqual(self.engine.connect.call_count, 5)
        self.assertEqual(self.sleep.call_count, 4)
        self.sleep.assert_called_with(2)

    def test_connection_recovers(self):
        self.engine.connect.side_effect = [OperationalError(None, None, Exception()), self.conn]
        self.run_guard()
        self.sleep.assert_called_once_with(2)

    def test_known_auth_error_not_retried(self):
        error = Mock()
        error.pgcode = "28P01"
        self.engine.connect.side_effect = OperationalError(None, None, error)
        with self.assertRaisesRegex(guard.StartupGuardError, "connection rejected"):
            self.run_guard()
        self.sleep.assert_not_called()

    def test_schema_error_not_retried_or_leaked(self):
        self.conn.execute.side_effect = OperationalError(None, None, Exception("sensitive"))
        with self.assertRaisesRegex(guard.StartupGuardError, "^Runtime schema check failed$"):
            self.run_guard()
        self.assertEqual(self.engine.connect.call_count, 1)
        self.sleep.assert_not_called()

    def test_readonly_guard_rejected(self):
        self.conn.execute.side_effect = None
        self.conn.execute.return_value.scalar_one.return_value = "off"
        with self.assertRaisesRegex(guard.StartupGuardError, "read-only"):
            self.run_guard()

    def test_wrong_server_version(self):
        self.conn.execute.side_effect = None
        self.conn.execute.return_value.scalar_one.side_effect = ["on", "150000"]
        with self.assertRaisesRegex(guard.StartupGuardError, "PostgreSQL 16"):
            self.run_guard()

    def test_contract_inventory(self):
        self.assertEqual(len(guard.REQUIRED_COLUMNS), 25)
        self.assertEqual(len(self.columns), 149)
        self.assertEqual(len(self.keys), 38)


if __name__ == "__main__":
    unittest.main()
