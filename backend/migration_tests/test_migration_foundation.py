"""Verify the fail-closed migration foundation."""

import builtins
import os
import runpy
import unittest

from pathlib import Path
from unittest.mock import patch


BACKEND = Path(__file__).resolve().parents[1]

# Existing CI mounts backend/tests at /ci-tests.
# Migration files must be mounted separately in CI.
ENV_FILE = BACKEND / "migrations" / "env.py"

if not ENV_FILE.is_file():
    ENV_FILE = Path("/ci-migrations/env.py")

MIGRATION_URL = (
    "postgresql://qb_migrator:"
    "synthetic-migration-secret@invalid.example/qb_test"
)

RUNTIME_URL = (
    "postgresql://qb_runtime:"
    "synthetic-runtime-secret@invalid.example/qb_test"
)


class MigrationFoundationSecurity(unittest.TestCase):

    def execute(self, variables, expected, offline=False):
        self.assertTrue(
            ENV_FILE.is_file(),
            "Migration environment file is missing.",
        )

        with (
            patch.dict(os.environ, variables, clear=True),
            patch(
                "alembic.context.is_offline_mode",
                return_value=offline,
                create=True,
            ),
            patch("sqlalchemy.create_engine") as engine,
            self.assertRaisesRegex(RuntimeError, expected) as error,
        ):
            runpy.run_path(str(ENV_FILE))

        engine.assert_not_called()
        return str(error.exception)

    def test_001_missing_migration_url(self):
        self.execute(
            {},
            "MIGRATION_DB_URL is required",
        )

    def test_002_no_runtime_fallback(self):
        self.execute(
            {"DATABASE_URL": RUNTIME_URL},
            "MIGRATION_DB_URL is required",
        )

    def test_003_invalid_migration_url(self):
        self.execute(
            {"MIGRATION_DB_URL": "invalid-url"},
            "Invalid migration database configuration",
        )

    def test_004_non_postgresql_rejected(self):
        self.execute(
            {"MIGRATION_DB_URL": "sqlite:///test.db"},
            "Only PostgreSQL migrations are supported",
        )

    def test_005_incomplete_configuration(self):
        self.execute(
            {
                "MIGRATION_DB_URL":
                    "postgresql://qb_migrator@invalid.example/qb_test"
            },
            "Incomplete migration database configuration",
        )

    def test_006_same_role_rejected(self):
        self.execute(
            {
                "MIGRATION_DB_URL": MIGRATION_URL,
                "DATABASE_URL": MIGRATION_URL,
            },
            "Migration and runtime database roles must differ",
        )

    def test_007_offline_migration_rejected(self):
        self.execute(
            {"MIGRATION_DB_URL": MIGRATION_URL},
            "Offline SQL generation is disabled",
            offline=True,
        )

    def test_008_valid_configuration_remains_locked(self):
        self.execute(
            {
                "MIGRATION_DB_URL": MIGRATION_URL,
                "DATABASE_URL": RUNTIME_URL,
            },
            "Database migrations are disabled in Foundation phase",
        )

    def test_009_no_engine_creation(self):
        # execute() explicitly verifies create_engine is never called.
        self.execute(
            {"MIGRATION_DB_URL": MIGRATION_URL},
            "Database migrations are disabled in Foundation phase",
        )

    def test_010_no_application_startup_import(self):
        original_import = builtins.__import__

        def guarded_import(name, *args, **kwargs):
            if name == "app" or name.startswith("app."):
                raise AssertionError(
                    "Application import is prohibited."
                )

            return original_import(name, *args, **kwargs)

        with patch("builtins.__import__", side_effect=guarded_import):
            self.execute(
                {"MIGRATION_DB_URL": MIGRATION_URL},
                "Database migrations are disabled in Foundation phase",
            )

    def test_011_credentials_not_in_error(self):
        message = self.execute(
            {
                "MIGRATION_DB_URL": MIGRATION_URL,
                "DATABASE_URL": RUNTIME_URL,
            },
            "Database migrations are disabled in Foundation phase",
        )

        for secret in (
            MIGRATION_URL,
            RUNTIME_URL,
            "synthetic-migration-secret",
            "synthetic-runtime-secret",
        ):
            self.assertNotIn(secret, message)

    def test_012_invalid_runtime_configuration(self):
        self.execute(
            {
                "MIGRATION_DB_URL": MIGRATION_URL,
                "DATABASE_URL": "invalid-url",
            },
            "Invalid runtime database configuration",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
