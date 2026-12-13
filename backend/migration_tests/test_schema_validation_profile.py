"""QuizBlast profile tests; no database access."""
import copy
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from migrations.validation import quizblast_profile as profile
from migrations.validation.core import MetadataError


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.expected = profile.load_contract()
        self.actual = copy.deepcopy(self.expected)

    def test_contract(self):
        self.assertEqual(sum(map(len, self.expected.values())), 297)

    def test_match(self):
        self.assertTrue(profile.validate(self.expected, self.actual).passed)

    def test_hash(self):
        with patch.object(profile, "DIGEST", "0" * 64), self.assertRaises(MetadataError):
            profile.load_contract()

    def test_missing_file(self):
        with patch.object(profile, "CONTRACT", Path("nonexistent-contract.json")), self.assertRaises(MetadataError):
            profile.load_contract()

    def test_column_type(self):
        self.actual["columns"][0]["ordinal_position"] = True
        with self.assertRaises(MetadataError):
            profile.validate(self.expected, self.actual)

    def test_default_type(self):
        self.actual["columns"][0]["default_expression"] = 1
        with self.assertRaises(MetadataError):
            profile.validate(self.expected, self.actual)

    def test_drift(self):
        self.actual["columns"][0]["data_type"] = "text"
        self.assertFalse(profile.validate(self.expected, self.actual).passed)

    def test_version_table_not_ignored(self):
        self.actual["tables"].append({"table_name": "alembic_version", "relation_type": "r"})
        self.assertFalse(profile.validate(self.expected, self.actual).passed)

    def test_extra_function(self):
        self.actual["functions"].append({"function_name": "f", "function_kind": "f",
                                         "identity_arguments": "", "security_definer": False})
        # Empty signatures are valid PostgreSQL metadata but not yet supported
        # by the generic nonempty identity rule: fail closed, never PASS.
        with self.assertRaises(MetadataError):
            profile.validate(self.expected, self.actual)

    def test_duplicate_json(self):
        with self.assertRaises(MetadataError):
            profile._unique_object([("x", 1), ("x", 2)])
