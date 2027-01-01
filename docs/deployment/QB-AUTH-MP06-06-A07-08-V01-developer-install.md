# A07-08-V01 — Developer-only clean installation Verify-First

Date: 2027-01-01 Europe/Istanbul. Start/Reviewed: 133361787c266f2b58eadd15a65262a16f1f3550 (both exact-head workflows PASS). A07-07 synthetic hosted acceptance recorded separately. [VERIFY] No executable behavior change. A07-08 remains OPEN.

## Problem proven from current repository
| Existing surface | Observation |
|---|---|
| README.md / docker-compose.yml / .env.example | Existing instructions describe legacy local startup. Default Compose creates PostgreSQL database and passes the owner role to backend, no dedicated setup worker or verified fresh migration. Backend mode not explicit, so default is legacy. No supported clean-empty guarantee. Do not use this as production or new developer bootstrap. |
| backend/local_tools/provision_database.py | Explicit socket-only V1 initializer, fixed quizblast_local/qb_local_migrator, fresh marker, pinned revision, exact 297, lock/recheck. Operator role/database bootstrap is mandatory. Not a complete V2 developer entry point. |
| backend/ci_tools/fresh_versioned_install.py | Tested V1/V2 atomic 305, staged ACL, NOLOGIN, fixed metadata/marker. Public run() requires GitHub-hosted environment and fault/replay proof. Do not spoof hosted flags or relax this gate. |
| backend/local_tools/docker_evidence.py / backend/ci_tools/fresh_target_lifecycle.py / fresh_admin_bootstrap / fresh_role_setup / fresh_runtime_activation / fresh_network_handoff / fresh_network_worker | Existing inspected Docker socket-only hosted workflow, roles, target/volume binding, activation, internal TCP and application lifecycle; host guard requires hosted Unix Docker endpoint. No local operator launcher, no safe blanket replacement with Desktop endpoint. |
| docker-compose.secure-ci.yml | Attaches app to already verified DB using runtime URL only, versioned guard and strict readiness. CI-only, not installer. |
| Exact-head production build 53124203468 job 164506082231 | Real clean hosted fixture: FRESH_DOCKER_EVIDENCE, FRESH_TARGET_LIFECYCLE, FRESH_ADMIN_BOOTSTRAP, FRESH_ROLE_SETUP, FRESH_BASELINE_INSTALL, FRESH_APPLICATION_LIFECYCLE PASS; no physical developer machine acceptance. |

## Chosen bounded development architecture (proposed)
Keep PostgreSQL 16, Docker/Compose, Python/Alembic and existing app stack. Separate developer-only entry point/profile and a generated, unique project/target namespace; no operation on main, default Compose projects/volumes, existing data or remote Docker. A clean start must not require manual SQL, fake hosted flags, production URLs or using an administrator at application runtime. Existing hosted admission and tools remain locked. Reuse the immutable V1/V2 migration/grant contract and shared pure validators; if needed extract only exact shared logic behind distinct guarded developer/hosted entry points rather than calling the hosted fixture as a local launcher.

1. Preflight explicit dev-only opt-in; inspect local Docker context/endpoint (Docker Desktop Linux engine on Windows or verified local Unix engine on Linux); reject remote/env overrides, unexpected existing resources, dirty/mismatched source or invalid version inventory. Generate fresh project/volume IDs, one-shot marker and separate credentials, never use existing Compose volumes.
2. Provision isolated empty PG16, no published database port, no application traffic; verify image, binding, marker, socket identity, owner and empty catalog. Create restricted migrator, NOLOGIN runtime. Use socket-only one-shot tool, no privileged credential in app image or runtime network. Pinned migration/version and ACL checks must pass before activation.
3. Activate only after exact target/ACL proof; no blind retry after uncertain commit, no automatic repair or password rotation. Use runtime-only internal TCP with explicitly versioned app, one backend, strict readiness and loopback-only frontend. No production or LAN exposure. Preserve default Poll feature flag; developer tests may explicitly opt in.
4. Stop/resume only the verified project via documented commands. A failed or foreign target quarantines; no automatic volume deletion, no broad prune, no adoption. Document separate intentional new installation and cleanup by verified identity, not name alone. Secrets never committed or printed; developer credentials distinct per project.
5. Write short Windows PowerShell runbook and equivalent hosted/Linux invocation **after** developer entry point exists; until then do not advertise a working clean setup. Same developer command exercised on clean hosted runner first, with actual Docker/PG evidence and exact-head CI. No locally executed command on owner's PC.

## Acceptance / remaining gates
| ID | Required developer-path evidence |
|---|---|
| DEV-01 | Explicit local-only opt-in, verified engine and namespace, rejection of remote/overrides, preexisting/collision and foreign-resource paths before mutation. |
| DEV-02 | Fresh empty PG16 provision, exact pinned V1/V2 305, migration metadata and V2 ACL, staged/actual role login, correct isolation, no owner creds in runtime. |
| DEV-03 | Real app versioned startup and direct/proxy readiness on loopback, wrong source/role/revision and failed/partial initialization fail closed, no legacy fallback. |
| DEV-04 | Re-run/restart semantics, persistent developer data, no blind replay/repair, targeted stop/cleanup instructions, sanitized credentials and failure record. |
| DEV-05 | Written executable developer runbook, clean hosted rehearsal and both exact-head workflows; later authorized clean Windows/Docker Desktop physical validation (proposed <=10 min with warmed images; cold build time separately measured, not a promise). |

Next A07-08-S01: implement only the developer entry/preflight and fixture-bound plan, preserving hosted guards; then complete the runnable installation using the existing contract. Keep A07-08 OPEN until actual evidence, not documentation alone. No physical waiver. Production Security Gate NO-GO. No product schema, main, live or user-PC intervention. Poll Studio schema-free discovery may proceed separately under DR01; schema-changing work remains gated.
