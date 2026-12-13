"""Database-free regression tests for the generic comparison engine."""
import copy
import importlib.util
import sys
import unittest
from pathlib import Path

FILE = Path(__file__).resolve().parents[1] / "migrations/validation/core.py"
SPEC = importlib.util.spec_from_file_location("qb_schema_validation_core", FILE)
core = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = core
SPEC.loader.exec_module(core)


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.specs = {"objects": core.SectionSpec(("name",), frozenset({"name", "value"}))}
        self.expected = {"objects": [{"name": "a", "value": 1}, {"name": "b", "value": [1, 2]}]}
        self.actual = copy.deepcopy(self.expected)

    def result(self):
        return core.compare(self.expected, self.actual, self.specs)

    def invalid(self):
        with self.assertRaises(core.MetadataError):
            self.result()

    def test_equal(self):
        self.assertTrue(self.result().passed)
        self.assertEqual(self.result().matched, 2)

    def test_row_order(self):
        self.actual["objects"].reverse()
        self.assertTrue(self.result().passed)

    def test_missing(self):
        self.actual["objects"].pop()
        self.assertEqual(self.result().differences[0].kind, "MISSING")

    def test_unexpected(self):
        self.actual["objects"].append({"name": "c", "value": 1})
        self.assertEqual(self.result().differences[0].kind, "UNEXPECTED")

    def test_modified(self):
        self.actual["objects"][0]["value"] = 2
        self.assertEqual(self.result().differences[0].fields, ("value",))
        self.assertFalse(self.result().passed)

    def test_list_order(self):
        self.actual["objects"][1]["value"].reverse()
        self.assertFalse(self.result().passed)

    def test_bool_int_distinction(self):
        self.actual["objects"][0]["value"] = True
        self.assertFalse(self.result().passed)

    def test_int_float_distinction(self):
        self.actual["objects"][0]["value"] = 1.0
        self.assertFalse(self.result().passed)

    def test_duplicate_actual(self):
        self.actual["objects"].append(copy.deepcopy(self.actual["objects"][0]))
        self.invalid()

    def test_duplicate_expected(self):
        self.expected["objects"].append(copy.deepcopy(self.expected["objects"][0]))
        self.invalid()

    def test_missing_section(self):
        self.actual = {}
        self.invalid()

    def test_extra_section(self):
        self.actual["extra"] = []
        self.invalid()

    def test_missing_field(self):
        del self.actual["objects"][0]["value"]
        self.invalid()

    def test_extra_field(self):
        self.actual["objects"][0]["extra"] = 1
        self.invalid()

    def test_invalid_identity(self):
        for value in ("", " ", None, 1, True):
            with self.subTest(value=value):
                self.actual["objects"][0]["name"] = value
                self.invalid()

    def test_invalid_section_type(self):
        self.actual["objects"] = {}
        self.invalid()

    def test_non_json_value(self):
        for value in (float("nan"), float("inf"), object(), {1: "x"}):
            with self.subTest(value=type(value)):
                self.actual["objects"][0]["value"] = value
                self.invalid()

    def test_redacted_result(self):
        self.actual["objects"][0] = {"name": "synthetic-secret-id", "value": "synthetic-secret-value"}
        self.assertNotIn("synthetic-secret", repr(self.result()))

    def test_composite_identity(self):
        self.specs = {"objects": core.SectionSpec(("name", "scope"), frozenset({"name", "scope"}))}
        self.expected = {"objects": [{"name": "a", "scope": "x"}, {"name": "a", "scope": "y"}]}
        self.actual = copy.deepcopy(self.expected)
        self.assertTrue(self.result().passed)

    def test_empty_or_invalid_specs(self):
        for specs in ({}, {"objects": core.SectionSpec((), frozenset({"name"}))},
                      {"objects": core.SectionSpec(("unknown",), frozenset({"name"}))}):
            with self.subTest(specs=specs):
                self.specs = specs
                self.invalid()


if __name__ == "__main__":
    unittest.main()
