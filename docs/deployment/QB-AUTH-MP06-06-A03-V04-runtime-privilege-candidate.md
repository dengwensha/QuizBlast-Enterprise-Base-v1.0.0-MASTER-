# QB-AUTH-MP06-06 A03-V04 — Evidence-consolidated runtime privilege candidate

Date: 2026-12-29 Europe/Istanbul. VERIFY. Start/Reviewed: `fc744190e9931147e97b62cd8eccea39e47bc91f`, delivery/QB-AUTH-MP06-06-A03-S08-F01; exact remote ref matched. Exact-head [Production Build Verification 52478306797](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/52478306797) and [Migration Foundation Security 52478306782](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/52478306782): success, all 3 jobs. Build 162346349530 proves S08 configuration rejection without disclosure, explicit operator URL without runtime URL/app secret, 21/21 event-session regression, temporary operator setup/removal and final schema 297/297. Original S08 production regression failed on two old CLI tests without operator configuration; F01 supplies separate ephemeral role to only that regression process, not a runtime fallback. S08 CLOSED for this CI scope.

## 1. Dispositions and candidate policy

V02 inventory and source anchors remain authoritative for ordinary candidate DML; this revision changes only the 7 previously held UPDATE cells. S01–S08/F01 evidence scope is disposable hosted PG16, not an enabled integrated fresh runtime. R = candidate required from source, C = candidate business-column UPDATE only, L = fixed-column-only UPDATE proven on temporary schema variant (logical LOCK_CONSTANT, not an approved DDL column name), D = no entitlement in routine runtime. Every other column UPDATE and every table-level UPDATE denied. No grants executed by this document.

- D01: S01 demonstrated that existing-column UPDATE permits real business writes. S03/S04 isolated actual row-lock dependence; S05 tested 4/4 constant boolean columns (NOT NULL, DEFAULT true, CHECK = true), no whole-table UPDATE, every existing business column denied 42501, invalid values 23514/23502, NOWAIT collision 55P03 and cleanup. S06 re-ran actual RoomBuilder, catalog copy and legacy/step completion under fixed-only grants, denied attempts atomic and report idempotence. Adopt fixed-column design as implementation candidate; no existing business-column substitutes. Permanent identifier/DDL and strict successor schema require F-04 version review and explicit approval before actual grant. No-op write/lock/churn/WAL residual risk remains.
- D02: S02 observed real import SUCCESS, question INSERT rollback and FAILED history without UPDATE; import_history UPDATE -> D. S02 used temporary quizzes.title lock grant; repeat exact import paths under fixed-only lock before final acceptance.
- D03: S07 actual separate operator login and two expiry paths, runtime expiry UPDATE denied; S08/F01 explicit operator configuration and full event regression proved. event_reports and event_step_reports UPDATE -> D for routine runtime. Operator candidate separate SELECT on event_reports, event_step_reports, event_step_sessions and UPDATE(expires_at) on two reports only. No runtime or migrator credential reuse. Actual hosted operator role provisioning, TLS, secure credential delivery and final deployment readiness remain OPEN.

## 2. Current runtime candidate — 25 tables / 100 cells

| Table | SELECT | INSERT | UPDATE | DELETE |
|---|---|---|---|---|
| `closed_room_retention` | R | R | D | R |
| `event_agendas` | R | R | C: `steps` | R |
| `event_decks` | R | R | C: `agenda_unlinked_since` | R |
| `event_drafts` | R | R | C: `title`, `organization`, `scheduled_at`, `revision`, `updated_at` | R |
| `event_game_sessions` | R | R | L: `LOCK_CONSTANT` | D |
| `event_presentation_retention` | R | R | C: `preference`, `program_completed_at` | R |
| `event_quiz_selections` | R | R | C: `quiz_id` | R |
| `event_reports` | R | R | D | R |
| `event_runs` | R | R | C: `steps`, `cursor`, `view`, `revision` | D |
| `event_step_reports` | R | R | D | R |
| `event_step_sessions` | R | R | L: `LOCK_CONSTANT` | D |
| `game_players` | R | R | C: `score`, `answered_question_index` | R |
| `game_room_identities` | R | R | D | R |
| `game_rooms` | R | R | C: `phase`, `question_index`, `answer_stats`, `remaining_seconds`, `deadline_epoch` | R |
| `import_history` | R | R | D | D |
| `poll_definitions` | R | R | D | D |
| `poll_import_batches` | R | R | D | D |
| `poll_participants` | R | R | D | D |
| `poll_sessions` | R | R | C: `status` | D |
| `poll_votes` | R | R | D | D |
| `published_quiz_sets` | R | R | L: `LOCK_CONSTANT` | D |
| `questions` | R | R | C: `question`, `image_url`, `image_alt_text`, `explanation`, `option1`, `option2`, `option3`, `option4`, `correct`, `time` | R |
| `quiz_reports` | R | R | D | R |
| `quizzes` | R | R | L: `LOCK_CONSTANT` | R |
| `users` | R | R | D | D |

Crosscheck against V02: 25 distinct tables; 100 cells = 64 R, 22 D, 10 C (32 named business columns), 4 L (four logical fixed columns). 36 UPDATE columns in the candidate successor schema, no table-wide UPDATE, no default/future ACL. All SELECT/INSERT remain source-derived candidates; each DELETE and each C requires exact effective ACL regression, including cascade paths. Do not represent the current broad CI runtime grants as this policy. No DB-enforced row-level tenant isolation claim.

## 3. Sequence candidate

| Sequence | USAGE | SELECT | UPDATE |
|---|---|---|---|
| import_history_id_seq | R | D | D |
| published_quiz_sets_id_seq | R | D | D |
| questions_id_seq | R | D | D |
| quizzes_id_seq | R | D | D |
| users_id_seq | R | D | D |

S01 real PG16 generated ID and currval/nextval with USAGE; direct sequence SELECT/setval denied. Per-sequence effective ACL and application inserts still need whole-policy evidence. No grant option on any table/column/sequence; TRUNCATE, REFERENCES, TRIGGER, persistent DDL, role escalation and migration writes denied to runtime.

## 4. Next gates (ordered)

1. A03-S09: independent effective ACL validator prototype and disposable exact candidate fixture. Feed explicit canonical matrix, compare effective access (not only direct ACL entries), including PUBLIC, inherited memberships, ownership, column-level grants, grant options, sequence rights, schema/database CREATE/TEMP, migration/admin metadata and unexpected objects. Validate expected denies and missing required grants. Inject at least overgrant and undergrant; fail closed without mutating target. Distinguish expected successor schema from immutable 297-object baseline; temporary test-only lock-column variant until F-04. No integrated runtime activation.
2. Exact ACL application regression on disposable PG16: all regular API paths, import under fixed lock, user/auth, startup and opt-in seed/publish, game/room/recovery, poll, events, report retention, cascade deletion, sequence-generated inserts/rollback, tests for negative operations and data integrity. Scope coverage must be explicit, including network/load regression; failures investigated, no blanket privilege expansion. Existing broad CI fixture and S01–S08 targeted proof are not enough.
3. F-04: real versioned successor migration with four constant columns, independently specified updated schema oracle, fresh+existing target path, rollback/backup, fault and concurrent execution evidence, no modification of signed baseline. Review actual DDL lock/time impact and minimum migration exposure. Then staged effective role grants and guarded startup integration only after approval and schema/ACL proof.
4. Operator provider credential/TLS and physical/hosted review; independent Senior Review before production gate. Preserve F-03/F-05 open under their prior acceptance gates.

No application code/SQL/migration/role/grant changes in V04. Completion Gate HOLD for F-02; V04 exact-head CI pending. F-01/F-02/F-04/F-07 OPEN; F-03/F-05 OPEN, F-06 physical OPEN, F-08 unchanged. Production Security Gate NO-GO. No main, deployment, local computer or live operation.
