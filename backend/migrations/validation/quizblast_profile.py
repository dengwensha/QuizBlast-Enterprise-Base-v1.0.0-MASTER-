"""QuizBlast V1 structural contract; no database dependencies."""
import hashlib
import json
from pathlib import Path

from .core import MetadataError, SectionSpec, compare

CONTRACT = Path(__file__).resolve().parents[1] / "baseline/schema_contract_v1.json"
DIGEST = "398f42cfea2c6f0d4e9f11932b3f26ce1fb04c34230b855cbc4ac1a71c11d9ff"

# Empty baseline sections still have explicit adapter field definitions.
LAYOUT = {
    "tables": ("table_name", "table_name relation_type"),
    "columns": ("table_name column_name", "table_name column_name ordinal_position data_type not_null default_expression identity_type generated_type"),
    "constraints": ("table_name constraint_name", "table_name constraint_name constraint_type definition validated deferrable initially_deferred"),
    "indexes": ("table_name index_name", "table_name index_name definition is_primary is_unique is_valid is_ready"),
    "sequences": ("schemaname sequencename", "schemaname sequencename data_type start_value min_value max_value increment_by cycle cache_size"),
    "sequence_dependencies": ("sequence_name table_name column_name", "sequence_name table_name column_name dependency_type"),
    "triggers": ("table_name trigger_name", "table_name trigger_name definition"),
    "functions": ("function_name identity_arguments", "function_name function_kind identity_arguments security_definer"),
    "extensions": ("extname", "extname extversion"),
    "additional_relations": ("schema_name relation_name", "schema_name relation_name relation_type"),
}
SPECS = {name: SectionSpec(tuple(keys.split()), frozenset(fields.split()),
                           frozenset({"identity_arguments"}) if name == "functions" else frozenset())
         for name, (keys, fields) in LAYOUT.items()}
BOOL_FIELDS = frozenset("not_null validated deferrable initially_deferred is_primary is_unique is_valid is_ready cycle security_definer".split())
INT_FIELDS = frozenset("ordinal_position start_value min_value max_value increment_by cache_size".split())


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise MetadataError("Duplicate contract JSON key")
        result[key] = value
    return result


def _validate_types(inventory):
    # Core performs strict section/field/identity validation first.
    for rows in inventory.values():
        for row in rows:
            for name, value in row.items():
                if name in BOOL_FIELDS:
                    valid = type(value) is bool
                elif name in INT_FIELDS:
                    valid = type(value) is int
                elif name == "default_expression":
                    valid = value is None or type(value) is str
                else:
                    valid = type(value) is str
                if not valid:
                    raise MetadataError("Invalid profile metadata type")


def load_contract():
    try:
        data = CONTRACT.read_bytes()
        if hashlib.sha256(data).hexdigest() != DIGEST:
            raise MetadataError("Contract integrity mismatch")
        contract = json.loads(data, object_pairs_hook=_unique_object)
        if (contract["contract_id"] != "QB-SBC-V1"
                or type(contract["contract_version"]) is not int
                or contract["contract_version"] != 1
                or contract["database_engine"] != "postgresql"
                or contract["postgresql_major_version"] != 16
                or contract["schema"] != "public"):
            raise MetadataError("Unsupported contract")
        inventory = contract["structure"]
        compare(inventory, inventory, SPECS)
        _validate_types(inventory)
        if contract["counts"] != {k: len(v) for k, v in inventory.items()}:
            raise MetadataError("Contract counts mismatch")
        return inventory
    except MetadataError:
        raise
    except Exception:
        raise MetadataError("Contract unavailable or invalid") from None


def validate(expected, actual):
    result = compare(expected, actual, SPECS)
    _validate_types(expected)
    _validate_types(actual)
    return result
