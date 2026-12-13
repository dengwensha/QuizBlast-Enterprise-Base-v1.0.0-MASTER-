"""Explicit, read-only schema validation CLI. No migration execution."""
import json
import os
import sys

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

from .core import MetadataError
from .postgres_inspector import InspectorError, InspectorSecurityError, inspect_schema
from .quizblast_profile import load_contract, validate


def _engine():
    raw = os.environ.get("SCHEMA_VALIDATION_DB_URL")
    if not raw:
        raise MetadataError("Dedicated validation URL required")
    try:
        url = make_url(raw)
        if (url.drivername not in ("postgresql", "postgresql+psycopg2")
                or not all((url.host, url.database, url.username, url.password))
                or url.query):
            raise MetadataError("Unsupported validation URL")
        for key in ("DATABASE_URL", "MIGRATION_DB_URL"):
            other = os.environ.get(key)
            if other and make_url(other).username == url.username:
                raise InspectorSecurityError("Separate validation role required")
        return create_engine(url, poolclass=NullPool,
                             connect_args={"connect_timeout": 5, "sslmode": "verify-full"},
                             echo=False, hide_parameters=True)
    except (MetadataError, InspectorSecurityError):
        raise
    except Exception:
        raise MetadataError("Invalid validation configuration") from None


def run():
    engine = None
    try:
        expected = load_contract()
        engine = _engine()
        result = validate(expected, inspect_schema(engine))
        report = {"status": "PASS" if result.passed else "FAIL",
                  "matched": result.matched,
                  "differences": [{"section": d.section, "kind": d.kind,
                                   "fields": list(d.fields)} for d in result.differences]}
        code = 0 if result.passed else 1
    except InspectorSecurityError:
        code, report = 4, {"status": "ERROR", "reason": "SECURITY_PRECONDITION"}
    except InspectorError:
        code, report = 3, {"status": "ERROR", "reason": "DATABASE_INSPECTION"}
    except MetadataError:
        code, report = 2, {"status": "ERROR", "reason": "INVALID_METADATA_OR_CONFIG"}
    except Exception:
        code, report = 2, {"status": "ERROR", "reason": "VALIDATION_ERROR"}
    finally:
        if engine is not None:
            try:
                engine.dispose()
            except Exception:
                code, report = 3, {"status": "ERROR", "reason": "DATABASE_CLEANUP"}
    print(json.dumps(report, sort_keys=True))
    return code


def main():
    # No connection unless explicitly requested; no CLI credential arguments.
    if sys.argv[1:] != ["--validate-existing"]:
        print('{"status":"ERROR","reason":"EXPLICIT_MODE_REQUIRED"}')
        return 2
    return run()


if __name__ == "__main__":
    sys.exit(main())
