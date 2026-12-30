"""A05-S01: verify actual versioned startup guard using the marked S08 fixture."""
import sys

from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from app.services.runtime_schema_guard import (
    StartupGuardError, verify_versioned_runtime_schema,
)
from migration_integration.test_product_runtime_acl import configuration, require

REJECTIONS = {
    "version": "Runtime migration revision rejected",
    "metadata": "Runtime revision privileges rejected",
    "lock": "Runtime lock column privileges rejected",
    "role": "Runtime role or identity rejected",
    "public": "Runtime schema privileges rejected",
}


def no_retry(_):
    raise AssertionError("Unexpected retry")


def main():
    require(len(sys.argv) == 2 and sys.argv[1] in {"valid", *REJECTIONS}, "mode")
    mode = sys.argv[1]
    url, marker = configuration()
    engine = create_engine(url, poolclass=NullPool, hide_parameters=True,
                           connect_args={"connect_timeout": 5, "sslmode": "disable"})
    try:
        with engine.connect() as conn:
            actual = conn.execute(text("""
                SELECT pg_catalog.shobj_description(d.oid,'pg_database')
                FROM pg_catalog.pg_database d WHERE d.datname=current_database()
            """)).scalar_one()
            require(actual == "qb-product-fresh:" + marker, "fixture marker")
        for _ in range(2):
            try:
                verify_versioned_runtime_schema(engine, sleep=no_retry)
            except StartupGuardError as error:
                require(mode in REJECTIONS and str(error) == REJECTIONS[mode],
                        "unexpected guard rejection")
            else:
                require(mode == "valid", "fault accepted")
        print("PASS A05-S01: " + mode + " checked twice")
    finally:
        engine.dispose()


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("A05_S01_FAILURE:" + type(error).__name__)
        sys.exit(1)
