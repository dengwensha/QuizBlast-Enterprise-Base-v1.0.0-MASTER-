# Schema validation V1

Structural public-schema comparison only. No data queries, automatic repair, migration execution, or application startup. Role/ACL/RLS checks are separate. PASS is not deployment authorization.

Run from backend with Python and existing SQLAlchemy/psycopg2 dependencies:

    python -m migrations.validation.cli --validate-existing

Requires SCHEMA_VALIDATION_DB_URL supplied through a secure environment, a dedicated least-privilege login, PostgreSQL 16, and TLS verify-full with trusted CA and matching hostname. Do not put credentials in CLI arguments or logs. No connection URL query parameters accepted. Engine uses NullPool and 5-second connect timeout. Inspector checks read-only repeatable read and per-statement timeout.

Do not run against production until explicitly authorized after physical tests and role verification. Current profile rejects alembic_version; isolated migration-test profile remains deferred to MP06-03. Parameterless functions are reported as unexpected objects. Public-schema comparison covers only the fields in V1, not all PostgreSQL objects or attributes; a match does not establish role or ACL safety. Reports intentionally omit object identities and raw values. Exit codes: 0 match, 1 drift, 2 invalid configuration/metadata, 3 inspection/cleanup error, 4 security precondition. No new dependencies.
