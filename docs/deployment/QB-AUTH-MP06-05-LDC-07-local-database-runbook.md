# QB-AUTH MP06-05 LDC-07 — Local database installation and recovery runbook

Status: documented CI-verified compatibility boundary; operator execution pending.
Baseline: `51ecd051bfa1e6e261e2ce9843e5fcf94174539a` (LDC-06).
Production Security Gate: NO-GO. This is not a production migration, deployment or credential-rotation authorization.

## 1. Choose the correct path before doing anything

| Situation | Path | Prohibited |
| --- | --- | --- |
| Existing populated database / named volume | Preserve and inspect; verify a restorable backup in a separate environment; assess runtime compatibility | Reinitialization, overwriting, volume removal, automatic baseline application |
| New, deliberately empty local PG16 database | Dedicated socket-only local provisioning path below | Pointing the provisioner at existing data or a shared cluster |
| Recovery from protected backup | Restore into a new isolated database and validate before any cutover | Restoring over source, trusting archive presence alone |
| Hosted / Render / shared database | Separate production owner approval and MP06-06 plan | Executing local or CI scripts against hosted data |

Before operator execution record expected code SHA, environment, Compose project, server/database identity, named-volume identity, current role and prior image identity (without credentials). Stop on any ambiguity. Do not use `docker compose down -v`, volume prune, or database drop as troubleshooting. Confirm a maintenance window and no active game before any authorized change.

## 2. Identity, secrets and current limitations

- `docker-compose.yml` is still the legacy local/CI orchestration example: its normal database is `quizblast`, and both POSTGRES_USER and backend DATABASE_URL refer to `quizblast`. It does **not** implement the separate local installation database/roles described below. A successful disposable CI restricted-role test does not establish that a normal Compose launch uses that role.
- `QB_DB_PASSWORD` is needed by Compose; `SECRET_KEY` must be a real generated secret, not CHANGE_ME. An existing volume does not rotate its role password just because an environment value changes. See [existing credential migration preparation](../SR02-FIX-04-db-credentials.md). That procedure requires separate operator approval.
- Keep credentials in protected local configuration or authorized secret storage; never in Git, archive names, screenshots, copied logs or chat. Restrict Docker administration. Do not print resolved Compose config containing secrets. Do not reuse CI fixture credentials.
- Current single-backend constraint remains in force. Keep PostgreSQL and Redis unpublished and backend diagnostics loopback-only. Do not widen the network exposure to repair a startup failure.
- Existing user password hashes remain intact; this work does not introduce new application encryption, change passwords or validate a production key-management policy.

## 3. Existing database (LDC-04)

Read-only preflight: confirm identity and schema, baseline counts and representative records (user, quiz, question, poll, event and game state); use sanitized evidence and protected storage. Confirm backup and isolated restore before changes. Do not invoke the empty-database provisioner or legacy schema creation on this target.

The CI compatibility test runs a synthetic prepopulated database against restricted application startup, legacy login, quiz access, recovery with frozen clock and new registration; verifies unique new ID, preservation of existing rows, repeat provisioning rejection and schema 297/297. It is not a test against an operator's existing volume.

For any failed startup or schema mismatch stop the rollout, preserve database and logs (redacted), and identify whether the failure is connection, identity, authorization or schema related. Do not grant broad privileges or manually alter schema to force readiness. If a prior compatible image and configuration were recorded, return to those only under the maintenance/rollback plan and reverify data and services; do not automatically restore a backup over current data.

## 4. Fresh isolated local installation (LDC-05)

Reference implementation: [local provisioner](../../backend/local_tools/provision_database.py), [physical test](../../backend/ci_tools/test_local_installation.py) and the workflow step "Verify fresh local installation over isolated Unix socket" in [CI](../../.github/workflows/ci.yml). These are implementation and evidence references, not a turnkey Windows deployment script.

The verified CI sequence is:

1. Create a disposable PostgreSQL 16 cluster with network disabled, SCRAM auth and only a dedicated Unix socket volume. No host ports or TCP. Verify the target before any DDL.
2. Separate admin, `qb_local_migrator` and `qb_local_runtime` identities. Migrator owns the new `quizblast_local` database; neither application identity is superuser, createdb, createrole, replication or bypassrls.
3. Mark the new database `qb-local-provision:<marker>` (a fresh random 64-character lowercase hex marker). Keep the distinct migrator credential protected (also 64 lowercase hex characters).
4. Inside an isolated provisioning container with the source mounted read-only, only the target socket shared and no TCP, invoke `python -m local_tools.provision_database --initialize-empty-local-database` with the protected QB_LOCAL_MARKER and QB_LOCAL_MIGRATOR_PASSWORD environment. The tool rejects DATABASE_URL, MIGRATION_DB_URL, SCHEMA_VALIDATION_DB_URL and all PG-prefixed environment variables. No configurable target host or role.
5. Require correct identity, ownership, local socket, PG16, marker, empty schema and pinned baseline checksum. The transactional provisioner uses a lock and validates 297/297 before commit. Failure is a stop condition; do not bypass checks. Repeat execution on a populated schema must be rejected.
6. Apply scoped runtime grants as a separate administrative step. Runtime must not own schema objects or have DDL privileges. Verify restricted identity, required access and DDL denial (in the disposable test environment), schema equivalence and application readiness before declaring usability.

The CI physical harness deliberately injects a failure and proves rollback of ten DDL statements. Do not inject that failure into an operator database. The current repository has no operator-approved Windows bootstrap for this isolated flow. Do not substitute regular Compose startup or manually port the CI-only harness and call the installation supported. Record a separate physical installation result and obtain approval before operator execution.

## 5. Backup / restore compatibility (LDC-06)

Reference: [restore verifier](../../backend/ci_tools/test_restore_compatibility.py) and the CI step "Verify synthetic backup and restore in networkless PostgreSQL". CI runs on GitHub-hosted runners only and creates synthetic fixtures. Do not run the CI verifier against actual records.

The validated pattern is a custom-format PostgreSQL archive (`pg_dump -Fc --no-owner --no-acl`), SHA-256 comparison, a distinct empty restore database, and transactional restore (`pg_restore --no-owner --no-acl --single-transaction --exit-on-error`). Restore roles and scoped grants must be established separately; no-owner/no-acl means privileges are not recovered from the dump. Exact selection of source/target, credentials, access, target protection and an actual operator command set require review for the deployment environment.

For protected operator recovery: capture archive hash in a separate trustworthy manifest and verify after transfer or before restore; store/archive under approved access control and encryption policies. The CI checksum is an immediate re-read check, not proof of long-term integrity, encryption or secure retention. Capture version, SHA, scope and creation time. A database-only dump does not cover external files/assets, secrets, Redis or other external dependencies. Record those in a separate recovery inventory.
 
Restore to a distinct isolated empty target, not the source. Verify required roles and grants, schema profile, expected row counts and data equivalence, sequence continuity, authenticated access using authorized test accounts, application functional recovery and runtime DDL denial in a safe test target. Stop on mismatch or restore error. Do not switch traffic or destroy the source. Cutover, rollback, retention, encryption, RPO/RTO and production recovery need independent approval and evidence.

## 6. Evidence and acceptance

| Check | Evidence on baseline SHA | Result |
| --- | --- | --- |
| Migration Foundation Security | [run 50123920907](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/50123920907) | PASS |
| Production Build Verification | [run 50123921019](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/50123921019) | PASS |
| Existing DB compatibility | EDB-01..14, synthetic records and schema 297/297 | PASS in CI |
| Fresh local provisioning | LP-03/04, LP-06/07/08/09/10/11, final schema 297/297 | PASS in CI |
| Backup / restore | BR-01..09, eight fixture tables identical, users sequence, bcrypt verification, restricted runtime DML and DDL denial, final schema 297/297 | PASS in CI |

LDC-07 acceptance: this runbook is checked against source and CI, clearly separates the three paths, and contains no secrets, deployment or runtime modifications. New delivery commit requires CI and one-file delta verification. LDC-08 must record acceptance by evidence, with physical Windows/actual existing-volume and protected backup restore tests explicitly pending where no evidence exists. Capacity and performance regression are separate gates; the small CI load smoke is not full capacity proof.

For every operator attempt record: date/time, operator, exact SHA, isolated target identity (sanitized), source preservation, archive verification, schema result, functional/permission result, rollback disposition and PASS/FAIL. Never record real user rows, credential values or archive contents in Git. Until all required production gates close, keep Production Security Gate NO-GO.
