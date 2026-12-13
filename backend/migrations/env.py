"""Independent QuizBlast migration environment.

Never import application startup modules.
Never fall back to the runtime database URL.
"""

import os

from alembic import context
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool


TARGET_METADATA = None


def migration_url():
    raw = os.environ.get("MIGRATION_DB_URL", "").strip()

    if not raw:
        raise RuntimeError("MIGRATION_DB_URL is required.")

    try:
        url = make_url(raw)
    except Exception:
        raise RuntimeError(
            "Invalid migration database configuration."
        ) from None

    if url.drivername not in (
        "postgresql",
        "postgresql+psycopg2",
    ):
        raise RuntimeError(
            "Only PostgreSQL migrations are supported."
        )

    if not all((
        url.host,
        url.database,
        url.username,
        url.password,
    )):
        raise RuntimeError(
            "Incomplete migration database configuration."
        )

    runtime_raw = os.environ.get("DATABASE_URL", "").strip()

    if runtime_raw:
        try:
            runtime_url = make_url(runtime_raw)
        except Exception:
            raise RuntimeError(
                "Invalid runtime database configuration."
            ) from None

        if runtime_url.username == url.username:
            raise RuntimeError(
                "Migration and runtime database roles must differ."
            )

    return url


def run_migrations_online():
    url = migration_url()

    # Foundation-only gate: database execution remains disabled
    # until baseline, role checks and migration tests are approved.
    raise RuntimeError(
        "Database migrations are disabled in Foundation phase."
    )


if context.is_offline_mode():
    raise RuntimeError(
        "Offline SQL generation is disabled."
    )
else:
    run_migrations_online()
