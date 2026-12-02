# SR03 F-13 — Survey schema evolution policy

**Decision:** Keep the current additive, narrowly reviewed Survey migration mechanism for the pre-release phase, with a fail-closed PostgreSQL contract. Do not introduce an unreviewed auto-migration framework or silently modify historical Survey, Poll or Event data.

## The issue
`Base.metadata.create_all()` only creates missing tables and cannot modify existing column definitions or add constraints on existing tables. F-04 explicitly adds PostgreSQL composite FKs to pre-existing `survey_answers`. The reviewed `ensure_survey_answer_integrity` performs that one narrow idempotent upgrade. F-13 requires **detecting** schema drift so a future deployment cannot appear healthy with the wrong constraints/columns.

## Order (startup)
1. `create_all` creates missing Survey tables. It does **not** rewrite pre-existing rows.
2. `ensure_survey_answer_integrity` makes the explicit F-04 PostgreSQL changes and checks frozen session-question membership. Existing unreviewed answer records prevent unsafe upgrading.
3. `verify_survey_schema` introspects each of the seven Survey tables, every declared column's presence and NOT NULL policy, and named foreign-key, unique and check constraints that enforce Survey row integrity. Missing pieces raise `survey_integrity_schema_drift` and abort application startup, instead of a silent start or infinite database retry.
4. Repeated verification is read-only. Unsupported SQLite migrations are not presented as PostgreSQL production readiness.

## Future schema changes
Any new Survey column, index, constraint or table requires an **explicit, independently reviewed, idempotent migration**, with:
- proposed forward/backward compatibility and planned rollout sequence;
- existing-row backfill or documented fail-closed manual intervention;
- backup and verified restore procedure;
- PostgreSQL tests for empty and populated old schemas, repeat runs, a mismatched schema, and partial failure rollback;
- tagged deploy commit and recorded database schema state.

Use Alembic for more substantial multi-version evolution **only after** an architecture decision and baseline migration audit; `create_all` alone is not an upgrade plan.

## Boundaries
This F-13 micro-PR adds introspection + tests only; it does **not** alter the Live Poll API, perform a production migration, deploy, or confirm the F-04 independent-review gate. Database load and 12 December Live Poll operational readiness are separate work.
