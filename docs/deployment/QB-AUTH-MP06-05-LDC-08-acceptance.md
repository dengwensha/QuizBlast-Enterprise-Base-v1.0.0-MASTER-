# QB-AUTH MP06-05 LDC-08 — Compatibility acceptance record

Review date: 2026-12-22.
Reviewed immutable SHA: `a9033a94dd68a19b35ea996dfe24bb0acbdc1811` (LDC-07).
Decision: PASS for the documented, isolated CI compatibility scope on the reviewed SHA. Operator / production acceptance remains HOLD. This acceptance record itself requires successful delivery CI. Production Security Gate: NO-GO.

## 1. Freshness and change boundary

The delivery/QB-AUTH-MP06-05-LDC-07 head was identical to the reviewed SHA at review time. Comparison from the pre-LDC runtime startup probe SHA `a3989eff07b106682a5d74277fd115dcf02c0dbc` to the reviewed SHA reports 12 commits ahead, zero behind, seven changed paths:

- .github/workflows/ci.yml
- backend/ci_tools/test_existing_database.py
- backend/ci_tools/test_local_installation.py
- backend/ci_tools/test_restore_compatibility.py
- backend/local_tools/provision_database.py
- backend/local_tools/test_provision_database.py
- docs/deployment/QB-AUTH-MP06-05-LDC-07-local-database-runbook.md

The delta contains no application runtime, dependency, Compose, Render, baseline revision or production credential modification. Previous MP06-05 startup guard work is part of the inherited baseline, not of this delta. LDC-08 is delivered as a separate documentation-only commit, not a merge or deployment.

## 2. Evidence register

Both workflows completed successfully at the reviewed SHA: [Production Build Verification #1194](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/50229735088) and [Migration Foundation Security #85](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/50229735137). Job 154916719658 includes the isolated local installation, existing database and restore tests. Physical migration and migration security jobs 154916655765 and 154916656194 also succeeded.

| Gate | Evidence | Result |
| --- | --- | --- |
| Local installation safety boundary (LDC-03) | 10 unit tests on the local provisioner; target identity, dedicated socket, marker, restricted config and baseline checks | PASS (CI) |
| Existing data compatibility (LDC-04) | EDB-01..14, restricted application lifespan, legacy login, quiz access, recovery with frozen clock, registration and unique new ID, existing rows unchanged, repeat provisioning denied, schema 297/297 | PASS (synthetic CI) |
| New empty database (LDC-05) | LP-03/04, LP-06/09, LP-07/10, LP-08 rollback of ten DDL statements, LP-11 runtime guard/DML/DDL denial; final schema 297/297 | PASS (isolated PG16 CI) |
| Backup and restore (LDC-06) | BR-01..09: custom-format archive, SHA256 immediate re-read, transactional restore to separate DB, eight fixture tables identical, user sequence, legacy bcrypt, restricted runtime DML and DDL denial, final schema 297/297 | PASS (synthetic CI) |
| Installation / recovery runbook (LDC-07) | [Runbook](QB-AUTH-MP06-05-LDC-07-local-database-runbook.md); one-file delta and remote content checked; both workflows complete successfully | PASS |
| General regression | Production build, restricted DB login, startup failure/recovery, backend tests, host/player/display flow, restart recovery, browser and Poll regressions, final schema after runtime use | PASS (CI) |
| Load harness smoke | 5 players x 2 questions | PASS (smoke only) |

Planning / architecture steps LDC-01 and LDC-02 precede implementation; the current inspected Git commit chain starts with LDC-03. This record does not invent independent commit IDs or test runs for those planning steps. Their original decision records remain separate evidence if a full eight-step traceability audit is required.

## 3. Acceptance exclusions / open gates

| Requirement | State | Reason |
| --- | --- | --- |
| Windows operator installation | PENDING | CI Linux networkless socket harness is not an operator-approved Windows bootstrap |
| Actual existing local volume | PENDING | Synthetic fixtures are not actual operator records |
| Actual protected backup restore | PENDING | CI dump is synthetic; immediate checksum does not prove retention, encryption, external assets or recovery times |
| Permanent runtime/migrator separation for standard Compose and hosted production | PENDING | Normal Compose still uses legacy database identity; deployment credential/role migration belongs to separate approved work |
| Real target capacity and performance | PENDING | Small CI smoke is not a full load or regression benchmark |
| Independent senior/product review and deployment authorization | PENDING | CI compatibility does not authorize production migration |

No automatic schema creation on existing data, no restore over the source, no volume deletion, no broad privilege escalation and no live environment access are authorized by this record. No real account rows, production database credentials or protected archive contents enter the repository.

## 4. Next gate — performance / capacity regression

Use a separate, disposable test environment and approved baseline comparison. First verify exact baseline/candidate SHAs, workload and harness configuration, dependency versions, resource limits, network mode, and isolation. Measure matched runs rather than comparing CI smoke with historical production load results. Inspect existing performance harness and previously approved thresholds before choosing numeric acceptance limits. Record response latency percentiles, WebSocket delivery latency, reconnect reliability, error/timeout rate, data correctness, memory/CPU and startup/readiness cost with raw sanitized evidence. Include a baseline and candidate under the same resource envelope and load schedule; no tuning before measuring. Investigate any material regression and rerun before closure. Capacity gate remains open until evidence is reviewed.

## 5. Final disposition

LDC-03 through LDC-07 engineering checks: PASS at reviewed SHA. LDC-08 acceptance record: ready for delivery CI and delta verification. Physical operator acceptance: HOLD. MP06-05 overall completion remains subject to capacity/performance and remaining applicable gates. MP06-06 production role / credential separation and production security approval are not closed. Do not merge to main or deploy on the basis of this record.
