"""Database-free contract tests for the approved successor artifact."""
import ast
import copy
import hashlib
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import Mock, patch

from alembic.config import Config
from alembic.script import ScriptDirectory

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from migrations.validation import quizblast_profile as v1
from migrations.validation import quizblast_successor as v2
from migrations.validation.core import MetadataError

ROOT = Path(__file__).resolve().parents[1]/"migrations"
REVISION = ROOT/"versions/0002_runtime_lock_columns.py"
REVISION_DIGEST = "75358bc39848b6182f85a58f02beb24c471933b9edf350bd2ac6ad0398659802"


class SuccessorContractTests(unittest.TestCase):
    def setUp(self):
        self.baseline=v1.load_contract()
        self.expected=v2.load_contract()

    def test_pinned_linear_chain_and_revision_bytes(self):
        data=REVISION.read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(),REVISION_DIGEST)
        config=Config()
        config.set_main_option("script_location",str(ROOT))
        scripts=ScriptDirectory.from_config(config)
        self.assertEqual(scripts.get_heads(),["0002_runtime_lock_columns"])
        self.assertEqual(scripts.get_revision("0002_runtime_lock_columns").down_revision,"0001_baseline")
        self.assertIsNone(scripts.get_revision("0001_baseline").down_revision)

    def test_independent_delta_and_immutable_baseline(self):
        self.assertEqual(sum(map(len,self.baseline.values())),297)
        self.assertEqual(sum(map(len,self.expected.values())),305)
        for section in self.baseline:
            difference=[row for row in self.expected[section] if row not in self.baseline[section]]
            self.assertTrue(all(row in self.expected[section] for row in self.baseline[section]))
            self.assertEqual(len(difference),4 if section in ("columns","constraints") else 0)
        self.assertEqual(len(self.expected["columns"]),153)
        self.assertEqual(len(self.expected["constraints"]),62)
        self.assertTrue(v2.validate(self.expected).passed)
        self.assertFalse(v2.validate(self.baseline).passed)
        self.assertFalse(v1.validate(self.baseline,self.expected).passed)

    def test_ddl_exactly_matches_independent_contract(self):
        tree=ast.parse(REVISION.read_text(encoding="utf-8"))
        assignments={target.id:ast.literal_eval(node.value) for node in tree.body
                     if isinstance(node,ast.Assign) for target in node.targets
                     if isinstance(target,ast.Name) and target.id=="DDL"}
        cols=[row for row in self.expected["columns"] if row not in self.baseline["columns"]]
        constraints={row["table_name"]:row for row in self.expected["constraints"]
                     if row not in self.baseline["constraints"]}
        expected=[]
        for col in cols:
            table=col["table_name"]
            name=constraints[table]["constraint_name"]
            expected.append(f"ALTER TABLE public.{table} ADD COLUMN {col['column_name']} "
                            f"{col['data_type']} NOT NULL DEFAULT {col['default_expression']}, "
                            f"ADD CONSTRAINT {name} CHECK (qb_lock_constant = true)")
        self.assertEqual(assignments["DDL"],tuple(expected))

    def test_corruption_and_drift(self):
        with patch.object(v2,"DIGEST","0"*64), self.assertRaises(MetadataError):
            v2.load_contract()
        for section,field,value in (("columns","not_null",False),("columns","default_expression","false"),
                                    ("constraints","validated",False),("constraints","definition","CHECK (true)")):
            actual=copy.deepcopy(self.expected)
            actual[section][-1][field]=value
            self.assertFalse(v2.validate(actual).passed)
        actual=copy.deepcopy(self.expected)
        actual["columns"].pop()
        self.assertFalse(v2.validate(actual).passed)

    def test_non_postgresql_or_wrong_version_denied(self):
        module=runpy.run_path(str(REVISION))
        bind=Mock()
        for dialect,version in (("sqlite","160001"),("postgresql","150005"),("postgresql","invalid")):
            bind.dialect.name=dialect
            bind.execute.return_value.scalar_one.return_value=version
            with patch("alembic.op.get_bind",return_value=bind,create=True), \
                    patch("alembic.op.execute",create=True) as execute:
                with self.assertRaisesRegex(RuntimeError,"requires PostgreSQL 16"):
                    module["upgrade"]()
                execute.assert_not_called()

    def test_upgrade_calls_only_four_ddl_and_downgrade_denied(self):
        module=runpy.run_path(str(REVISION))
        bind=Mock()
        bind.dialect.name="postgresql"
        bind.execute.return_value.scalar_one.return_value="160006"
        with patch("alembic.op.get_bind",return_value=bind,create=True), \
                patch("alembic.op.execute",create=True) as execute:
            module["upgrade"]()
            self.assertEqual([call.args[0] for call in execute.call_args_list],list(module["DDL"]))
        with patch("alembic.op.execute",create=True) as execute:
            with self.assertRaisesRegex(RuntimeError,"downgrade is prohibited"):
                module["downgrade"]()
            execute.assert_not_called()


if __name__=="__main__":
    unittest.main()
