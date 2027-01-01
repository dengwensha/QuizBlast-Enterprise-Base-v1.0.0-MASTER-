"""Pinned test-only V3 package. No database connections or migration execution."""
import hashlib
import json
from pathlib import Path

from migrations.validation import quizblast_profile as v1, quizblast_successor as v2
from migrations.validation.core import MetadataError

HERE = Path(__file__).resolve().parent
FIXTURES = HERE / "revision_fixtures"
VERSIONS = HERE.parent / "migrations" / "versions"
BASELINE = VERSIONS / "0001_production_baseline.py"
SUCCESSOR = VERSIONS / "0002_runtime_lock_columns.py"
FIXTURE = FIXTURES / "0003_test.py"
DELTA = FIXTURES / "schema_delta_0003_test.json"
GRANTS = FIXTURES / "runtime_grants_0003_test.sql"
V2_GRANTS = HERE / "product_runtime_grants.sql"
PINS = {
    BASELINE: "f7f3d60fe72750eb34504841262cea54dce3178ab720aa15b28c7aba6681a0c7",
    SUCCESSOR: "75358bc39848b6182f85a58f02beb24c471933b9edf350bd2ac6ad0398659802",
    FIXTURE: "168ee7ec2b38d82fac9968b59ac5e5a1c194fa45e1bcd37e1f55bb0721c34f23",
    DELTA: "a8651bd3237dccccdace6b9b7da1e52439c5717689cb19da5a1d7d87b1055621",
    GRANTS: "b20db1e242634abb0a5412868b2c8cd3c86be0c33a72400d4d745f1414bc72f6",
    V2_GRANTS: "26f6e6b6582659edae03edd09776991e7c98de21cf8f7dd8d0c89bd27bdf5ef1",
}
PREDECESSOR = "0002_runtime_lock_columns"
REVISION = "0003_test"
TABLE = "qb_ci_revision_probe"
ACL = {"relation": "public.qb_ci_revision_probe", "table_verbs": ["SELECT", "INSERT"],
       "column_update": ["probe_value"], "sequence_usage": [], "delete": False,
       "grant_option": False}


def pinned(path, digest):
    try:
        data = path.read_bytes()
    except OSError:
        raise MetadataError("Synthetic artifact unavailable") from None
    if hashlib.sha256(data).hexdigest() != digest:
        raise MetadataError("Synthetic artifact integrity mismatch")
    return data


def package_bytes():
    if {p.name for p in VERSIONS.glob("*.py")} != {BASELINE.name, SUCCESSOR.name}:
        raise MetadataError("Product revision inventory mismatch")
    return {p: pinned(p, digest) for p, digest in PINS.items()}


def expected_contract():
    data = package_bytes()
    try:
        delta = json.loads(data[DELTA], object_pairs_hook=v1._unique_object)
        if (set(delta) != {"contract_id", "source_revision", "target_revision",
                           "predecessor_digest", "additions", "acl_delta"}
                or delta["contract_id"] != "QB-SBC-TEST-0003"
                or delta["source_revision"] != PREDECESSOR or delta["target_revision"] != REVISION
                or delta["predecessor_digest"] != v2.DIGEST
                or delta["acl_delta"] != ACL
                or type(delta["acl_delta"]["delete"]) is not bool
                or type(delta["acl_delta"]["grant_option"]) is not bool):
            raise MetadataError("Synthetic package boundary mismatch")
        expected = v2.load_contract()
        additions = delta["additions"]
        if (set(additions) != {"tables", "columns", "constraints", "indexes"}
                or {k: len(rows) for k, rows in additions.items()} !=
                   {"tables": 1, "columns": 2, "constraints": 1, "indexes": 1}
                or any(row["table_name"] != TABLE for rows in additions.values() for row in rows)
                or any(row["table_name"] == TABLE for row in expected["tables"])):
            raise MetadataError("Synthetic delta inventory mismatch")
        for section, rows in additions.items():
            expected[section].extend(rows)
        result = v1.validate(expected, expected)
        count = sum(map(len, expected.values()))
        if not result.passed or result.matched != count:
            raise MetadataError("Synthetic delta count mismatch")
        grant = data[GRANTS].decode("utf-8")
        statements = [line for line in grant.splitlines() if line and not line.startswith("--")]
        if statements != [
            "GRANT SELECT, INSERT ON TABLE public.qb_ci_revision_probe TO qb_test_product_runtime;",
            "GRANT UPDATE (probe_value) ON TABLE public.qb_ci_revision_probe TO qb_test_product_runtime;",
        ]:
            raise MetadataError("Synthetic grant boundary mismatch")
        return expected
    except MetadataError:
        raise
    except Exception:
        raise MetadataError("Synthetic contract unavailable or invalid") from None
