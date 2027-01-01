"""A07-07-S01 database-free pinned fixture/package tests."""
import ast
import copy
import json
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from alembic.script import ScriptDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from migration_integration import synthetic_v3_contract as v3
from migrations.validation import quizblast_profile as v1, quizblast_successor as v2
from migrations.validation.core import MetadataError


class SyntheticV3ContractTests(unittest.TestCase):
    def setUp(self):
        self.v2 = v2.load_contract()
        self.expected = v3.expected_contract()

    def test_pinned_chain_only_in_temporary_directory(self):
        blobs = v3.package_bytes()
        product = ScriptDirectory(str(v3.VERSIONS.parent))
        self.assertEqual(product.get_heads(), [v3.PREDECESSOR])
        self.assertNotIn(v3.FIXTURE.name, {p.name for p in v3.VERSIONS.glob("*.py")})
        with TemporaryDirectory(prefix="qb-v3-static-") as folder:
            root = Path(folder)
            versions = root / "versions"
            versions.mkdir()
            for src in (v3.BASELINE, v3.SUCCESSOR, v3.FIXTURE):
                (versions / src.name).write_bytes(blobs[src])
            chain = ScriptDirectory(str(root))
            # Resolve the complete chain, not merely inspect the head string.
            self.assertEqual(chain.get_heads(), [v3.REVISION])
            self.assertEqual(
                [r.revision for r in chain.walk_revisions()],
                [v3.REVISION, v3.PREDECESSOR, "0001_baseline"])
            self.assertEqual(chain.get_revision(v3.REVISION).down_revision, v3.PREDECESSOR)
            self.assertEqual(chain.get_revision(v3.PREDECESSOR).down_revision, "0001_baseline")
            self.assertIsNone(chain.get_revision("0001_baseline").down_revision)

    def test_each_artifact_pin_and_missing_or_modified_bytes(self):
        for src, digest in v3.PINS.items():
            with self.subTest(src=src.name), TemporaryDirectory() as folder:
                target = Path(folder) / src.name
                with self.assertRaises(MetadataError):
                    v3.pinned(target, digest)
                target.write_bytes(v3.pinned(src, digest) + b"\n")
                with self.assertRaises(MetadataError):
                    v3.pinned(target, digest)

    def test_wrong_product_inventory_rejected_before_package(self):
        with TemporaryDirectory() as folder:
            versions = Path(folder)
            for names in (("0001_production_baseline.py",),
                          ("0001_production_baseline.py", "0002_runtime_lock_columns.py", "0003_test.py")):
                for f in versions.glob("*.py"):
                    f.unlink()
                for name in names:
                    (versions / name).touch()
                with patch.object(v3, "VERSIONS", versions), self.assertRaises(MetadataError):
                    v3.package_bytes()

    def test_independent_delta_and_historical_contracts(self):
        baseline = v1.load_contract()
        self.assertEqual(sum(map(len, baseline.values())), 297)
        self.assertEqual(sum(map(len, self.v2.values())), 305)
        expected_counts = {"tables": 1, "columns": 2, "constraints": 1, "indexes": 1}
        for section in self.v2:
            self.assertEqual(self.expected[section][:len(self.v2[section])], self.v2[section])
            self.assertEqual(len(self.expected[section]) - len(self.v2[section]), expected_counts.get(section, 0))
        count = sum(map(len, self.expected.values()))
        self.assertEqual(count, 305 + sum(expected_counts.values()))
        self.assertEqual(v1.validate(self.expected, self.expected).matched, count)
        self.assertFalse(v2.validate(self.expected).passed)
        self.assertFalse(v1.validate(self.expected, self.v2).passed)

    def test_delta_drift_rejected(self):
        for section, key, value in (("columns", "not_null", False),
                                    ("constraints", "definition", "PRIMARY KEY (probe_value)"),
                                    ("indexes", "is_unique", False),
                                    ("tables", "relation_type", "p")):
            with self.subTest(section=section):
                actual = copy.deepcopy(self.expected)
                actual[section][-1][key] = value
                self.assertFalse(v1.validate(self.expected, actual).passed)
        missing = copy.deepcopy(self.expected)
        missing["columns"].pop()
        self.assertFalse(v1.validate(self.expected, missing).passed)

    def test_ddl_matches_independent_contract_and_fixed_grants(self):
        tree = ast.parse(v3.FIXTURE.read_text(encoding="utf-8"))
        ddl = next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign)
                   and any(isinstance(t, ast.Name) and t.id == "DDL" for t in n.targets))
        new = {k: rows[len(self.v2[k]):] for k, rows in self.expected.items()}
        tab = new["tables"][0]["table_name"]
        fields = [f"{c['column_name']} {c['data_type']}" + (" NOT NULL" if c["not_null"] else "")
                  for c in new["columns"]]
        pk = new["constraints"][0]
        fields.append(f"CONSTRAINT {pk['constraint_name']} {pk['definition']}")
        self.assertEqual(ddl, (f"CREATE TABLE public.{tab} (" + ", ".join(fields) + ")",))
        grants = v3.package_bytes()[v3.GRANTS].decode()
        self.assertIn("GRANT UPDATE (probe_value)", grants)
        for banned in ("GRANT ALL", "GRANT UPDATE ON", "GRANT DELETE", "WITH GRANT OPTION",
                       "DEFAULT PRIVILEGES", "ALTER ROLE", "GRANT USAGE"):
            self.assertNotIn(banned, grants)
        self.assertEqual(json.loads(v3.package_bytes()[v3.DELTA])["acl_delta"], v3.ACL)

    def test_pg16_guard_and_no_downgrade(self):
        revision = runpy.run_path(str(v3.FIXTURE))
        bind = Mock()
        with patch("alembic.op.get_bind", return_value=bind, create=True), \
                patch("alembic.op.execute", create=True) as execute:
            for dialect, version in (("sqlite", "160001"), ("postgresql", "150005"),
                                     ("postgresql", "invalid")):
                bind.dialect.name = dialect
                bind.execute.return_value.scalar_one.return_value = version
                with self.assertRaises(RuntimeError):
                    revision["upgrade"]()
                execute.assert_not_called()
            bind.dialect.name = "postgresql"
            bind.execute.return_value.scalar_one.return_value = "160006"
            revision["upgrade"]()
            self.assertEqual([c.args[0] for c in execute.call_args_list], list(revision["DDL"]))
            execute.reset_mock()
            with self.assertRaises(RuntimeError):
                revision["downgrade"]()
            execute.assert_not_called()


if __name__ == "__main__":
    unittest.main()
