# QB-AUTH-MP06-06 A03-V03 — Lock and operator disposition proposal

2026-12-29 Europe/Istanbul. VERIFY / decision proposal, not an entitlement grant. Start/Reviewed: `73dffe76f36d425d979ef610c97fee07de071818`, delivery/QB-AUTH-MP06-06-A03-S04. Remote ref matched exact SHA. Exact push [Production Build Verification 52462501775](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/52462501775) and [Migration Foundation Security 52462501688](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/52462501688) completed success: build-and-test, physical-migration, migration-security (3/3). Build job 162294518404 logs explicitly contain S01–S04 positive/negative evidence, privilege cleanup and final schema 297/297. S04 CLOSED for disposable evidence only.

## Evidence and remaining decisions

| V02 cell | Tested temporary option | Actual evidence | Proposed disposition |
|---|---|---|---|
| quizzes UPDATE (L) | title | S01 both row locks denied 42501 without UPDATE; narrow grant permits locks AND actual title write. S03 real RoomBuilder requires quiz lock. | HOLD until D01 approval and independent test |
| published_quiz_sets UPDATE (L) | description | S03 actual catalog copy locks published set only; description write possible; is_published denied 42501; clone/write rolled back. | HOLD |
| event_game_sessions UPDATE (L) | created_at | S04 actual legacy completion + idempotent report; step completion also checks this relation even when no legacy row exists. | HOLD |
| event_step_sessions UPDATE (L) | quiz_id | S04 real step completion requires both link lock privileges. Denied completion keeps report, room, player and link state unchanged. | HOLD |
| import_history UPDATE (H) | none | S02 real import success and controlled failed-question INSERT rollback; FAILED history inserted without UPDATE; direct UPDATE denied. | H -> D candidate for observed paths |
| event_reports / event_step_reports UPDATE (O) | expires_at | V02 operator CLI uses SessionLocal; no routine API need established. Not yet verified with separate credential. | HOLD pending D03 |

S01 also proved sequence USAGE permits generated ID and currval/nextval; direct sequence SELECT/setval denied 42501. S01–S04 use temporary synthetic grants in a disposable PG16 socket-only target, removed before existing CI grants. They are not integrated fresh-target runtime ACL acceptance. V02 remains the candidate matrix; no baseline, application behavior, roles or ACL changed by this document.

## D01 — proposed decision (owner approval pending)

Reject silently adopting existing-column grants: a PostgreSQL row lock requires UPDATE on at least one column of every locked table; this is a real write entitlement ([PG16 SELECT](https://www.postgresql.org/docs/16/sql-select.html)), confirmed by S01/S03. Title/description can corrupt content; created_at and quiz_id can corrupt historical link metadata or relationships. No table UPDATE.

Recommend VERIFY a dedicated non-business lock column on each of the four L tables with a fixed non-null constant and a CHECK limiting it to that constant, no indexes or business semantics, runtime UPDATE on that column only. Preserve the existing row-lock SQL/transaction boundaries. This is a proposal, not an approved migration, name/type or default contract. Residual risk: runtime could still issue no-op updates, cause locks, WAL/row churn; no claim of complete row-level isolation. A default alone is not immutability; must test nonconstant and NULL rejection and effective privileges. Existing field grants are smaller DDL change yet carry unacceptable unreviewed business-write risk; advisory locks modify coordination semantics; SECURITY DEFINER wrappers add privilege and search_path attack surface. Do not implement alternatives without evidence/review.

New Build Gate after explicit D01 approval: disposable PG16 proof (no original baseline modification), independent negative checks for every business-column UPDATE (42501), direct constant update/row locks allowed, nonconstant and NULL writes rejected with exact constraint SQLSTATE; actual RoomBuilder, catalog copy, legacy/step completions and report idempotency; denied attempts atomic; test ORM full-row reads/RETURNING, concurrent transactions, unchanged historical records. Assess lock/DDL impact, backward compatibility, versioned upgrade, rollback/backup, old schema oracle preserved and independently specified successor schema. No production activation under F-04 until versioned migration and strict validator evidence; no grant until effective ACL validator and all dispositions signed.

## D03 — proposed decision (owner approval pending)

Separate operator capability and credential for expiry extension; only required read and expires_at UPDATE on the two report tables, no blanket DML, no migrator or runtime credential reuse. Keep existing command behavior, explicitly fail closed on missing/wrong operator configuration and avoid secrets in logs. Verify runtime cannot extend via direct SQL, operator can extend only the intended expiry with appropriate read scope, other columns/tables and DDL denied, transaction rollback, legacy/step CLI paths and preview behavior. Define role provisioning and credential delivery with provider/operator before production; do not assume hosted service supports extra role grants. Alternate: retain narrow runtime expires_at grants only with explicit accepted integrity risk (not recommended).

## Gate status

D01 / D03 APPROVAL REQUIRED; H -> D evidence candidate, broad regression still pending. No actual runtime login/grant, no production migration, no changes to immutable 297-object baseline, main, deployment or user machine. F-01/F-02/F-04/F-07 OPEN, F-03/F-05 open under prior gates, F-06 physical OPEN, F-08 unchanged. Completion Gate HOLD; Production Security Gate NO-GO. V03 closing SHA to be determined by exact-head CI; no proposal approval inferred from CI.
