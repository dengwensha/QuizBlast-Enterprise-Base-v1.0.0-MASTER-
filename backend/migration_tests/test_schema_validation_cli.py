"""CLI tests use synthetic configuration and mocked database access."""
import contextlib
import io
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from migrations.validation import cli
from migrations.validation.core import Comparison, Difference, MetadataError
from migrations.validation.postgres_inspector import InspectorError, InspectorSecurityError


class CliTests(unittest.TestCase):
    def invoke(self, result=None, error=None):
        engine = MagicMock()
        with (patch.object(cli, "load_contract", return_value={}),
              patch.object(cli, "_engine", return_value=engine),
              patch.object(cli, "inspect_schema", return_value={}, side_effect=error),
              patch.object(cli, "validate", return_value=result),
              contextlib.redirect_stdout(io.StringIO()) as output):
            code = cli.run()
        engine.dispose.assert_called_once()
        self.assertNotIn("synthetic-secret", output.getvalue())
        return code

    def test_pass(self):
        self.assertEqual(self.invoke(Comparison(1, ())), 0)

    def test_fail(self):
        self.assertEqual(self.invoke(Comparison(0, (Difference("tables", "MISSING"),))), 1)

    def test_database_error(self):
        self.assertEqual(self.invoke(error=InspectorError("synthetic-secret")), 3)

    def test_security_error(self):
        self.assertEqual(self.invoke(error=InspectorSecurityError("synthetic-secret")), 4)

    def test_missing_url(self):
        with patch.dict(os.environ, {}, clear=True), self.assertRaises(MetadataError):
            cli._engine()

    def test_url_query_rejected(self):
        with patch.dict(os.environ, {"SCHEMA_VALIDATION_DB_URL": "postgresql://audit:p@invalid.example/db?sslmode=disable"}, clear=True), self.assertRaises(MetadataError):
            cli._engine()

    def test_role_reuse(self):
        url = "postgresql://audit:p@invalid.example/db"
        with patch.dict(os.environ, {"SCHEMA_VALIDATION_DB_URL": url, "DATABASE_URL": url}, clear=True), self.assertRaises(InspectorSecurityError):
            cli._engine()

    def test_explicit_mode(self):
        with patch.object(sys, "argv", ["cli"]), patch.object(cli, "run") as run, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(), 2)
            run.assert_not_called()

    def test_bad_contract_prevents_connection(self):
        with (patch.object(cli, "load_contract", side_effect=MetadataError("synthetic-secret")),
              patch.object(cli, "_engine") as engine,
              contextlib.redirect_stdout(io.StringIO()) as output):
            self.assertEqual(cli.run(), 2)
        engine.assert_not_called()
        self.assertNotIn("synthetic-secret", output.getvalue())

    def test_cleanup_failure_overrides_pass(self):
        engine = MagicMock()
        engine.dispose.side_effect = RuntimeError("synthetic-secret")
        with (patch.object(cli, "load_contract", return_value={}),
              patch.object(cli, "_engine", return_value=engine),
              patch.object(cli, "inspect_schema", return_value={}),
              patch.object(cli, "validate", return_value=Comparison(1, ())),
              contextlib.redirect_stdout(io.StringIO()) as output):
            self.assertEqual(cli.run(), 3)
        self.assertNotIn("synthetic-secret", output.getvalue())
        self.assertNotIn('"status": "PASS"', output.getvalue())

    def test_engine_security_options(self):
        with (patch.dict(os.environ, {"SCHEMA_VALIDATION_DB_URL":
                    "postgresql://audit:p@invalid.example/db"}, clear=True),
              patch.object(cli, "create_engine") as create):
            cli._engine()
        kwargs = create.call_args.kwargs
        self.assertEqual(kwargs["connect_args"], {"connect_timeout": 5, "sslmode": "verify-full"})
        self.assertIs(kwargs["poolclass"], cli.NullPool)
        self.assertFalse(kwargs["echo"])
        self.assertTrue(kwargs["hide_parameters"])
