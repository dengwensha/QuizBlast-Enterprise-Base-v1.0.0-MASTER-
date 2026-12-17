"""Local provisioning safety contract; no database connections."""
import unittest
from unittest.mock import patch

from local_tools import provision_database as p


class LocalProvisionTests(unittest.TestCase):
    def setUp(self):
        self.env = {"QB_LOCAL_MARKER": "a" * 64,
                    "QB_LOCAL_MIGRATOR_PASSWORD": "b" * 64}

    def test_explicit_confirmation(self):
        with self.assertRaises(p.LocalProvisionError):
            p.configuration([], self.env)

    def test_fixed_socket_target(self):
        url, marker = p.configuration([p.CONFIRM], self.env)
        self.assertEqual((url.host, url.port, url.database, url.username),
                         ("/var/run/postgresql", 5432, "quizblast_local", "qb_local_migrator"))
        self.assertEqual(marker, "a" * 64)
        self.assertFalse(url.query)

    def test_reject_alternate_urls(self):
        for key in ("DATABASE_URL", "MIGRATION_DB_URL", "SCHEMA_VALIDATION_DB_URL",
                    "PGHOST", "PGSERVICE", "PGOPTIONS"):
            with self.subTest(key=key), self.assertRaises(p.LocalProvisionError):
                p.configuration([p.CONFIRM], dict(self.env, **{key: "remote"}))

    def test_bad_marker(self):
        with self.assertRaises(p.LocalProvisionError):
            p.configuration([p.CONFIRM], dict(self.env, QB_LOCAL_MARKER="bad"))

    def test_bad_password(self):
        with self.assertRaises(p.LocalProvisionError):
            p.configuration([p.CONFIRM], dict(self.env, QB_LOCAL_MIGRATOR_PASSWORD="bad"))

    def test_collision(self):
        with self.assertRaises(p.LocalProvisionError):
            p.configuration([p.CONFIRM], dict(self.env, QB_LOCAL_MIGRATOR_PASSWORD="a" * 64))

    def test_revision_identity(self):
        self.assertEqual(p.load_revision()["revision"], "0001_baseline")

    def test_tampered_baseline(self):
        with patch.object(p, "DIGEST", "0" * 64):
            with self.assertRaises(p.LocalProvisionError):
                p.load_revision()

    def test_rejected_config_never_connects(self):
        with patch.object(p, "create_engine") as connect:
            with self.assertRaises(p.LocalProvisionError):
                p.initialize([], self.env)
            connect.assert_not_called()

    def test_bad_revision_never_connects(self):
        with patch.object(p, "DIGEST", "0" * 64), patch.object(p, "create_engine") as connect:
            with self.assertRaises(p.LocalProvisionError):
                p.initialize([p.CONFIRM], self.env)
            connect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
