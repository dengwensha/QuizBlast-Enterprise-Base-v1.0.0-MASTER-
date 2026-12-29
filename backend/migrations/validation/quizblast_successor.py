"""Pinned V2 contract candidate: immutable V1 plus independently specified delta."""
import hashlib
import json
from pathlib import Path

from .core import MetadataError
from . import quizblast_profile as v1

DELTA = Path(__file__).resolve().parents[1] / "successor/schema_contract_v2_delta.json"
DIGEST = "aff3fec76cc1190c973b350e0ec0befb3a77d3a6f8e5666ceb5bb020782b95c3"
REVISION = "0002_runtime_lock_columns"
TABLES = frozenset({"event_game_sessions","event_step_sessions","published_quiz_sets","quizzes"})


def load_contract():
    try:
        data = DELTA.read_bytes()
        if hashlib.sha256(data).hexdigest() != DIGEST:
            raise MetadataError("Successor contract integrity mismatch")
        delta = json.loads(data,object_pairs_hook=v1._unique_object)
        if (set(delta) != {"contract_id","contract_version","source_revision","target_revision",
                           "baseline_digest","expected_matches","added_columns","added_constraints"}
                or delta["contract_id"] != "QB-SBC-V2"
                or type(delta["contract_version"]) is not int or delta["contract_version"] != 2
                or delta["source_revision"] != "0001_baseline" or delta["target_revision"] != REVISION
                or delta["baseline_digest"] != v1.DIGEST
                or type(delta["expected_matches"]) is not int or delta["expected_matches"] != 305):
            raise MetadataError("Unsupported successor contract")
        expected = v1.load_contract()
        columns, constraints = delta["added_columns"], delta["added_constraints"]
        if (type(columns) is not list or type(constraints) is not list
                or len(columns) != 4 or len(constraints) != 4
                or {row["table_name"] for row in columns} != TABLES
                or {row["table_name"] for row in constraints} != TABLES):
            raise MetadataError("Successor delta inventory mismatch")
        for row in columns:
            table = row["table_name"]
            ordinal = max(c["ordinal_position"] for c in expected["columns"] if c["table_name"] == table)+1
            if row != dict(table_name=table,column_name="qb_lock_constant",ordinal_position=ordinal,
                           data_type="boolean",not_null=True,default_expression="true",
                           identity_type="",generated_type=""):
                raise MetadataError("Successor column contract mismatch")
        for row in constraints:
            table = row["table_name"]
            if row != dict(table_name=table,constraint_name=f"ck_{table}_qb_lock_constant",
                           constraint_type="c",definition="CHECK ((qb_lock_constant = true))",
                           validated=True,deferrable=False,initially_deferred=False):
                raise MetadataError("Successor constraint contract mismatch")
        expected["columns"].extend(columns)
        expected["constraints"].extend(constraints)
        result = v1.validate(expected,expected)
        if not result.passed or result.matched != 305:
            raise MetadataError("Successor contract count mismatch")
        return expected
    except MetadataError:
        raise
    except Exception:
        raise MetadataError("Successor contract unavailable or invalid") from None


def validate(actual):
    """Read-only comparison against exact V2; no V1 fallback or repair."""
    return v1.validate(load_contract(),actual)
