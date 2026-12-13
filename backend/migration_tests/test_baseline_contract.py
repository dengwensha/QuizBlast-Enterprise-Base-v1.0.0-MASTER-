"""Frozen baseline contract and database-free execution guard tests."""
import ast
import hashlib
import json
import re
import runpy
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1] / "migrations"
CONTRACT = ROOT / "baseline/schema_contract_v1.json"
REVISION = ROOT / "versions/0001_production_baseline.py"
CONTRACT_HASH = "398f42cfea2c6f0d4e9f11932b3f26ce1fb04c34230b855cbc4ac1a71c11d9ff"
REVISION_HASH = "f7f3d60fe72750eb34504841262cea54dce3178ab720aa15b28c7aba6681a0c7"


def qualified(name):
    if not re.fullmatch(r"[a-z_][a-z0-9_]*", name):
        raise ValueError("Unexpected identifier")
    return f'"public"."{name}"'


class BaselineContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.contract = json.loads(CONTRACT.read_bytes())
        cls.structure = cls.contract["structure"]
        tree = ast.parse(REVISION.read_text(encoding="utf-8"))
        cls.values = {}
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id in {
                        "revision", "down_revision", "branch_labels",
                        "depends_on", "DDL"
                    }:
                        cls.values[target.id] = ast.literal_eval(node.value)
        cls.ddl = cls.values["DDL"]

    def test_001_contract_integrity(self):
        self.assertEqual(hashlib.sha256(CONTRACT.read_bytes()).hexdigest(), CONTRACT_HASH)
        self.assertEqual(CONTRACT.with_suffix(".sha256").read_text().split(),
                         [CONTRACT_HASH, CONTRACT.name])
        self.assertIs(self.contract["security_boundary"]["production_execution_authorized"], False)

    def test_002_revision_integrity(self):
        self.assertEqual(hashlib.sha256(REVISION.read_bytes()).hexdigest(), REVISION_HASH)

    def test_003_revision_identity(self):
        self.assertEqual(self.values["revision"], "0001_baseline")
        for name in ("down_revision", "branch_labels", "depends_on"):
            self.assertIsNone(self.values[name])

    def test_004_table_inventory(self):
        actual = [re.match(r'CREATE TABLE "public"\."([^"]+)" \(', x).group(1)
                  for x in self.ddl if x.startswith("CREATE TABLE ")]
        self.assertEqual(Counter(actual), Counter(x["table_name"] for x in self.structure["tables"]))
        self.assertEqual(len(actual), 25)

    def test_005_column_definitions(self):
        expected = []
        for table in self.structure["tables"]:
            name = table["table_name"]
            rows = sorted((x for x in self.structure["columns"] if x["table_name"] == name),
                          key=lambda x: x["ordinal_position"])
            fields = []
            for row in rows:
                default = row["default_expression"]
                if default:
                    default = default.replace("nextval('", "nextval('public.", 1)
                fields.append(f'    "{row["column_name"]}" {row["data_type"]}'
                              + (" DEFAULT " + default if default else "")
                              + (" NOT NULL" if row["not_null"] else ""))
            expected.append(f"CREATE TABLE {qualified(name)} (\n" + ",\n".join(fields) + "\n)")
        self.assertEqual(Counter(expected), Counter(x for x in self.ddl if x.startswith("CREATE TABLE ")))
        self.assertEqual(len(self.structure["columns"]), 149)

    def check_constraints(self, kind, prefix, count):
        expected = []
        for row in self.structure["constraints"]:
            if row["constraint_type"] != kind:
                continue
            definition = re.sub(r"REFERENCES ([a-z_][a-z0-9_]*)\(",
                                lambda m: "REFERENCES " + qualified(m[1]) + "(",
                                row["definition"])
            expected.append(f'ALTER TABLE {qualified(row["table_name"])} ADD CONSTRAINT '
                            f'"{row["constraint_name"]}" {definition}')
            self.assertTrue(row["validated"])
            self.assertFalse(row["deferrable"])
            self.assertFalse(row["initially_deferred"])
        actual = [x for x in self.ddl if x.startswith("ALTER TABLE ") and prefix in x]
        self.assertEqual(len(expected), count)
        self.assertEqual(Counter(actual), Counter(expected))

    def test_006_primary_keys(self):
        self.check_constraints("p", " PRIMARY KEY (", 25)

    def test_007_foreign_keys(self):
        self.check_constraints("f", " FOREIGN KEY (", 21)

    def test_008_unique_constraints(self):
        self.check_constraints("u", " UNIQUE (", 12)

    def test_009_indexes(self):
        owned = {(x["table_name"], x["constraint_name"]) for x in self.structure["constraints"]
                 if x["constraint_type"] in ("p", "u")}
        expected = [x["definition"] for x in self.structure["indexes"]
                    if (x["table_name"], x["index_name"]) not in owned]
        actual = [x for x in self.ddl if x.startswith(("CREATE INDEX ", "CREATE UNIQUE INDEX "))]
        self.assertEqual(len(expected), 17)
        self.assertEqual(Counter(expected), Counter(actual))
        self.assertEqual(len(self.structure["indexes"]), 54)

    def test_010_sequences(self):
        expected = []
        for x in self.structure["sequences"]:
            expected.append(f'CREATE SEQUENCE {qualified(x["sequencename"])} AS {x["data_type"]}'
                            f' START WITH {x["start_value"]} INCREMENT BY {x["increment_by"]}'
                            f' MINVALUE {x["min_value"]} MAXVALUE {x["max_value"]}'
                            f' CACHE {x["cache_size"]} ' + ("CYCLE" if x["cycle"] else "NO CYCLE"))
        self.assertEqual(len(expected), 5)
        self.assertEqual(Counter(expected), Counter(x for x in self.ddl if x.startswith("CREATE SEQUENCE ")))

    def test_011_sequence_dependencies(self):
        expected = [f'ALTER SEQUENCE {qualified(x["sequence_name"])} OWNED BY '
                    f'{qualified(x["table_name"])}."{x["column_name"]}"'
                    for x in self.structure["sequence_dependencies"]]
        self.assertEqual(len(expected), 5)
        self.assertEqual(Counter(expected), Counter(x for x in self.ddl if x.startswith("ALTER SEQUENCE ")))

    def test_012_defaults_and_scope(self):
        defaults = [x for x in self.structure["columns"] if x["default_expression"] is not None]
        self.assertEqual(len(defaults), 5)
        self.assertEqual(sum(x.count(" DEFAULT ") for x in self.ddl), 5)
        self.assertEqual(len(self.ddl), 110)
        self.assertTrue(all(x.startswith(("CREATE TABLE ", "CREATE SEQUENCE ", "ALTER SEQUENCE ",
                                         "ALTER TABLE ", "CREATE INDEX ", "CREATE UNIQUE INDEX "))
                            for x in self.ddl))

    def test_013_existing_schema_rejected(self):
        module = runpy.run_path(str(REVISION))
        bind = Mock()
        bind.dialect.name = "postgresql"
        bind.execute.return_value.scalar_one.return_value = True
        with patch("alembic.op.get_bind", return_value=bind, create=True), \
             patch("alembic.op.execute", create=True) as execute:
            with self.assertRaisesRegex(RuntimeError, "empty application schema"):
                module["upgrade"]()
            execute.assert_not_called()

    def test_014_other_database_rejected(self):
        module = runpy.run_path(str(REVISION))
        bind = Mock()
        bind.dialect.name = "sqlite"
        with patch("alembic.op.get_bind", return_value=bind, create=True), \
             patch("alembic.op.execute", create=True) as execute:
            with self.assertRaisesRegex(RuntimeError, "requires PostgreSQL"):
                module["upgrade"]()
            bind.execute.assert_not_called()
            execute.assert_not_called()

    def test_015_downgrade_rejected(self):
        module = runpy.run_path(str(REVISION))
        with patch("alembic.op.execute", create=True) as execute:
            with self.assertRaisesRegex(RuntimeError, "downgrade is prohibited"):
                module["downgrade"]()
            execute.assert_not_called()

    def test_016_foundation_lock(self):
        import os
        with patch.dict(os.environ, {"MIGRATION_DB_URL":
                 "postgresql://migrator:synthetic@invalid.example/test"}, clear=True), \
             patch("alembic.context.is_offline_mode", return_value=False, create=True), \
             patch("sqlalchemy.create_engine") as engine:
            with self.assertRaisesRegex(RuntimeError, "Database migrations are disabled in Foundation phase"):
                runpy.run_path(str(ROOT / "env.py"))
            engine.assert_not_called()


if __name__ == "__main__":
    unittest.main()
