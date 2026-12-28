# QB-AUTH MP06-06 A01-V03 — Secure Database Bootstrap & Target Identity Contract

Date: 2026-12-28. Scope: Verify-First architecture, F-01 (HIGH), with interfaces to F-02/F-04/F-07. This document proposes design constraints and future acceptance tests; it does not install, migrate, or certify a live database.

## 1. Entry gate and evidence

Start / reviewed source: `ea3808af304f3629c77c7f6b7561eb037ee11af5`, delivery/QB-AUTH-MP06-05-SR01-DR01. Remote compare: identical (0 ahead/0 behind). Previous review head b360c82bf7cbebddd30750afc9b7d35cea299eba -> start: one documentation commit, no runtime/CI change. Exact-head push workflows:
- [Production Build Verification #52259638416](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/52259638416): completed success, build-and-test success; failure-only log step skipped as expected.
- [Migration Foundation Security #52259638434](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/52259638434): completed success, physical-migration and migration-security success.

SR01-DR01 evidence delivery PASS; F-08 evidence gap VERIFIED CLOSED (not product acceptance). SR01 engineering CONDITIONAL PASS, MP06-05 overall HOLD, Production Security Gate NO-GO remain. F-03 and F-05 remain open. No product deployment, local operator execution, production credential change or main merge is permitted.

## 2. Existing capabilities and limitations (read at Start)

| Source | Verified source behavior | Limitation |
|---|---|---|
| docker-compose.yml | PG16, Redis 7, backend uses quizblast DB/role and legacy quizblast_postgres_data; plain depends_on and restart unless-stopped | No standard safe fresh bootstrap; owner login; no health-aware dependency |
| backend/local_tools/provision_database.py | Explicit --initialize-empty-local-database; fixed Unix socket /var/run/postgresql, quizblast_local, qb_local_migrator; rejects PG* and runtime/migration URLs; 64-hex marker/password, distinct; PG16 and current/session identity checks, database ownership and restricted migrator flags; advisory lock 62060503; pinned baseline, empty check, transactional upgrade and 297/297 | Does not create DB/roles, set runtime grants or manage revision metadata. Marker is checked but not consumed by current code. Empty check is limited; not proof of new volume. |
| backend/ci_tools/provision_database.py | Hosted CI only, fixed TCP postgres:5432/quizblast identity, CI marker and advisory lock, pinned baseline and 297/297 | Not an operator/hosted tool; must never relax CI or local guards into an arbitrary URL writer |
| .github/workflows/ci.yml + backend/ci_tools/test_local_installation.py | Dedicated networkless PostgreSQL fixture; distinct migrator/runtime; rollback after ten DDL statements; wrong marker, wrong credential and repeat refusal; runtime DML and DDL denial | Synthetic CI environment, not Windows or standard Compose physical acceptance |
| backend/migrations/validation/postgres_inspector.py + quizblast_profile.py | Strict pinned public-schema structure (297 matches); owners, ACLs, RLS separate | Not proof of privilege safety or unrestricted extra namespaces |
| backend/app/services/runtime_schema_guard.py | Bounded startup, read-only PG16 compatibility guard | No privilege verification or strict metadata check; no provisioning |
| backend/Dockerfile, Dockerfile.render, deploy/render/start.py | Runtime images copy application code; Render starts Uvicorn/Nginx without bootstrap | Retain boundary; hosted provisioning feasibility not established |

## 3. Architecture decision proposal — separate fresh-local route

Retain the existing socket-only tool and fixed quizblast_local/qb_local_migrator identity, rather than opening arbitrary host/database parameters or renaming the existing legacy deployment. Fresh install uses an explicitly selected, opt-in isolated Compose project/configuration with a new dedicated PG16 volume, a dedicated socket shared only with the one-shot provisioner, no published database port, and a restricted runtime over the private Compose network. Use a separate local-tool image/target; admin and migration credentials must not enter backend/frontend/Render runtime image or environment. Existing legacy Compose/volume remains untouched, and is not automatically switched or recreated. Specific project/volume naming, Compose profile/override mechanics and CI integration shall be selected and tested before implementation; not a silently applied default.

Target matrix:

| Target | Identity and permitted action | Result if identity/condition fails |
|---|---|---|
| Hosted CI | Existing disposable fixtures only, synthetic data and credentials | Fail and clean only proven fixture resources |
| Fresh local Compose | Explicit operator intent; newly allocated dedicated project, PG volume and socket; quizblast_local; qb_local_migrator; one-shot admin initialization separate from runtime | Stop; no reinitialize, deletion, fallback or auto-adoption |
| Existing local legacy | Legacy project, volume and quizblast database; read-only inventory on an authorized isolated copy only | HOLD for F-03 historical-schema/restore evidence; no bootstrap |
| Render/hosted | Separate provider-authorized target, verified server/database/role/transport, known provider capabilities; preprovisioned verified DB and distinct runtime | HOLD; no socket guard bypass, runtime startup migration or production access; any scope exclusion requires owner approval |

## 4. Target identity and mutation boundary

Before any write (including admin setup), require explicit fresh operation and operator-confirmed intended target; inspect project/container/volume identity and mount mapping with a constrained whitelist; prove newly allocated dedicated volume prior to PostgreSQL initialization, never attach/reuse any pre-existing volume for bootstrap, reject ambiguous discovery or name/label/ID mismatch. Do not infer freshness from name, empty table count or operator flag alone. Fail if a target manifest is missing, stale, inconsistent or points to the legacy project/volume. Establish a dedicated socket endpoint; no generic DATABASE_URL, remote host override, unexpected PG* or fallback. Use separately scoped admin, migrator and runtime credentials and scrub diagnostics. The marker is a target-binding nonce, not an authentication factor; do not print it or persist it in logs. No CI secret reuse.

After running admin-only initialization on that verified new cluster (database creation is not assumed transactional), bind the dedicated database and nonce to the confirmed target, check PG16, database name, current_user/session_user, socket transport, expected database owner, and required migrator restrictions. Acquire the same target-specific advisory transaction lock before emptiness/state checks and revalidate target identity and marker under lock; serialize all approved writers on the same target. Reject pre-existing non-system objects, unexpected namespaces, revision metadata, and any ambiguous/partial state; extend the explicit structural emptiness check to cover other relevant object classes before enabling the fresh route. Never allow a marker alone to authorize DDL. Do not widen the existing tool's target scope.

Within one transactional DDL phase, verify immutable baseline revision/hash and pinned contract, execute baseline only, run strict 297/297 public structure verification before commit, and advance/consume the fresh marker transactionally (state protocol to be implemented/tested). Repeat invocation must reject without writes. No blind stamp: revision metadata integration requires F-04 contract and proof before real migrations. Any failure rolls back DDL; a crash or admin-phase partial setup leaves a quarantined target, not an auto-retry/reset path. Recovery is explicit and reviewed; retain evidence, never delete/reinitialize the target by default. No destructive downgrade. Existing-data paths are distinct.

## 5. Integration boundaries

F-02/A01-V04: role contract must establish admin/migrator/runtime credential isolation, effective privilege checks including inherited membership and prohibited privileges, required DML and sequence usage, owners and grants, read-only fail-closed runtime check before startup DML. Admin-only role provisioning and explicit grants after baseline; do not expose runtime until verification succeeds. Current CI grants are evidence, not a production entitlement list.

F-04/A01-V05: propose dedicated qb_migration schema; strict public inventory unchanged, separate metadata schema ownership/ACL/structure/revision checks, equivalence and identity before stamp, test-only 0002 path and transaction/failure behavior. Keep Alembic production execution disabled until reviewed new-build and migration gates.

F-07/A01-V06: database connectivity health is not schema/role readiness. Gate backend on explicit verified setup and health; backend compatibility and role checks precede startup recovery; readiness only after startup completion. Fail closed on missing/invalid setup; evaluate restart lifecycle without auto-repair. Windows target <=60s to ready, zero cold-start restarts (measurement pending, not an asserted result).

Hosted Render path: separate provider capability/identity/least-privilege, transport/TLS, backup/restore and credential boundary decision required. Do not assume provider admin privileges, shell support, PG16 or a deploy hook; no live inquiry/credential access now.

## 6. Required evidence matrix (planned; none newly executed)

| ID | Test on disposable target unless explicitly physical | Required result |
|---|---|---|
| BOOT-01 | Explicit correct fresh project/volume/socket, marker and PG16 | Baseline committed once, 297/297, no unexpected objects; sanitized evidence |
| BOOT-02 | Missing explicit operator intent or target identity; stale or mismatched manifest, volume id/name/mount | Reject before writes, source untouched |
| BOOT-03 | Legacy/existing/foreign/partially initialized or deceptively empty target | Reject before DDL, no implicit volume creation/deletion or adoption |
| BOOT-04 | Wrong DB, user/session, owner, marker, connection path, version, elevated migrator or unexpected environment | Reject before writes, no credential disclosure |
| BOOT-05 | Changed hash or unexpected revision/contract | Reject before DDL |
| BOOT-06 | Concurrent attempts, lock timeout and retry after success | At most one committed install, loser refuses, marker consumed; no repeat mutation |
| BOOT-07 | Inject error mid-DDL or failed strict contract | Complete transactional rollback; no partial objects, no ready app |
| BOOT-08 | Interrupted admin setup, failed grants/verification or uncertain commit | Quarantine and fail closed, no automated destructive repair |
| BOOT-09 | Verified restricted runtime identity and required DML/sequence operations; prohibited DDL/role/TEMP/TRUNCATE attempts | Positive operations succeed, negative probes exact 42501 with rollback; final 297/297 |
| BOOT-10 | Fresh target service startup; DB unavailable, invalid roles/schema, incomplete setup; existing data path | No ready signal on failure; no runtime DDL; successful readiness only on validated target |
| BOOT-11 | CI fresh Compose path plus approved isolated physical Windows cold start | Both verified independently; <=60s and zero restarts on Windows; legacy volume unchanged |
| BOOT-12 | Runtime image/env/log audit and CI regressions | No admin/migration secrets or provisioning execution path; all pre-existing required gates unchanged |

F-01 closure remains blocked by implemented operator-safe bootstrap, CI evidence, physical install and readiness evidence, and final review. F-02 production role evidence, F-04 first actual migration, F-07 startup evidence, F-03 historical copy gate and F-05 role-only performance gate stay open. No rollback or migration on live/source volume.

## 7. Deliverable and next step

One documentation file only; no runtime, CI, dependencies, credentials, Compose or live change. Start/Reviewed = `ea3808af304f3629c77c7f6b7561eb037ee11af5`. Closing commit recorded after remote one-file compare and exact-head CI. A01-V03 contract delivered for review, not F-01 closed; A01 New Build Gate HOLD pending V04-V07 decisions, provider/legacy boundaries and acceptance matrix review. Next A01-V04 effective runtime privilege contract after exact-head delivery CI. Production Security Gate NO-GO.
