# QuizBlast Migration Foundation

Status: FOUNDATION ONLY

This directory provides the independent Alembic
configuration for QuizBlast.

## Security requirements

- MIGRATION_DB_URL is the migration connection variable.
- DATABASE_URL must never be used as a migration fallback.
- Runtime and migration database roles must be separate.
- Database credentials must not be stored in source code.
- Connection strings must not be printed in logs.
- Application startup modules must not be imported.
- Offline SQL generation is disabled.
- Database migration execution is disabled.
- Automatic production migrations are prohibited.

## Current scope

Configuration and revision templates only.

No baseline revision is included.
No database ownership changes are included.
No production migration is authorized.

## Safe inspection

From the backend directory:

    python -m alembic -c alembic.ini heads
    python -m alembic -c alembic.ini history

These commands inspect the revision directory
without connecting to the database.

## Activation requirements

Before enabling database migrations:

1. Verify production schema baseline.
2. Implement and verify migration role enforcement.
3. Verify runtime secret isolation.
4. Complete isolated PostgreSQL migration tests.
5. Complete rollback rehearsal.
6. Obtain Independent Senior Review approval.
7. Obtain explicit production deployment approval.
