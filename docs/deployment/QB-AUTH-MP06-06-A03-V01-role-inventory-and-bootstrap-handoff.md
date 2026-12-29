# QB-AUTH MP06-06 A03-V01 — Role inventory and A02 evidence handoff

Date: 2026-12-29 (Europe/Istanbul). Class: VERIFY. Start/Reviewed: `6fa797509351691fc7ebeca46adcd1710db11c45`, delivery/QB-AUTH-MP06-06-A02-S07. Remote branch exact equality verified. Scope: A02 disposable hosted proof handoff and first F-02 read-only inventory; no grants, runtime activation, migration, dependency, Compose or application changes.

## 1. A02 hosted proof handoff

Exact-head push [Production Build Verification 52329791195](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/52329791195) and [Migration Foundation Security 52329791252](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/52329791252) both success, three jobs success (build-and-test 161845589125, migration-security 161845589281, physical-migration 161845588573). Physical-migration here is hosted disposable PG16, not Windows/production. Verified logs: 69 local safety tests; integrated FRESH_DOCKER_EVIDENCE, FRESH_TARGET_LIFECYCLE, FRESH_ADMIN_BOOTSTRAP, FRESH_ROLE_SETUP and FRESH_BASELINE_INSTALL PASS; baseline 297/297 and consumed marker; separate local test passed real lock timeout 55P03 with unchanged target, two queued installers with exactly one commit/rejection, rollback of ten DDLs and rollback of marker+DDL, repeat rejection, final 297/297. SEC-11..17c nine exact 42501 denials and SEC-18 final 297/297 on pre-existing restricted CI fixture. All product regression steps successful.

A02 start baseline V01 through S07 is 12 commits after the V01 documentation, 18 changed paths, limited to CI workflow, ci_tools and local_tools. No app, migration baseline, production Dockerfile or Compose change. The integrated fixture uses a network-none PG16 container, explicit fresh data/socket volume provenance, separate administrative, migrator and runtime identities, socket-only verified installer with read-only CI source bind, no runtime login at installation. This is not the product operator path; do not generalize hosted-only privileges, cleanup or source bind. Trusted exclusive daemon assumption remains; no protection against privileged daemon tampering.

| Evidence | A02 scoped result | Remaining boundary |
|---|---|---|
| BOOT-01 | PASS on integrated hosted fixture: fresh identity, PG16, 297/297, marker consumed | Operator and separately authorized hosted targets unverified |
| BOOT-02/03 | Positive real Docker identity; unit negative manifest/mount/consumer/receipt checks, actual standalone type refusal and repeat denial | Actual legacy/source volume and Windows negative path not tested; no source action |
| BOOT-04 | Hosted admin SCRAM/incorrect-password check; actual invalid target/credential denial; identity/flag/environment negative tests | Target-specific provider identity and full physical negative matrix pending |
| BOOT-05 | Unit tampered baseline and bad revision never connects; actual pinned baseline verified | No general migration enabled |
| BOOT-06 | PASS real PG lock timeout 55P03, two waiters, one commit, one exact replay rejection; 297/297 | Cooperative writers only; separate product/operator integration |
| BOOT-07 | Actual ten-DDL rollback and post-marker/pre-commit failure rollback | Strict-contract failure and readiness integration separately gated; no claim all possible faults executed |
| BOOT-08 | Mocked lifecycle/admin/installer partial faults, quarantine/no resume, uncertain commit refusal | Real interrupted-admin and grant failures not yet independently demonstrated; retain for A03/A06 acceptance |
| BOOT-09 | Partial: integrated target runtime NOLOGIN; separate existing fixture CRUD and DDL denial, nine 42501 probes | Actual per-object grants/effective ACL and restricted runtime enablement A03 |
| BOOT-10/11/12 | Existing regression green, not fresh service acceptance | A05/A06 secure startup, dedicated Compose, image/env/log audit, Windows and hosted evidence |

Decision: A02 staged disposable bootstrap implementation evidence accepted for proceeding to A03 inventory; no F-01 closure, full BOOT acceptance, production readiness or independent Senior Review claimed. Keep BOOT-07 strict-contract and BOOT-08 real fault boundaries open explicitly. No permission for real operator execution, main merge or live action.

## 2. Exact source inventory for F-02

Read all 49 non-test Python files in backend/app/main.py, routes, services and content at Start (not tests, not historical deployments). Compare ORM declarations to pinned backend/migrations/baseline/schema_contract_v1.json QB-SBC-V1: 25 ordinary application tables, 149 columns, 58 constraints, 54 indexes, 5 sequences/5 dependencies, plpgsql, zero public functions/triggers/additional relations; 297 structural matches. Each table has exactly one declaration; no missing, extra or duplicate model. This is a source-to-structure crosscheck, not ACL evidence. Source paths/line anchors below apply to Start only. Candidate operational coverage is an inventory, not authorization; exact verb and column/locking requirements remain to be proved in V02.

| Baseline table | ORM declaration | Candidate application use to trace |
|---|---|---|
| `closed_room_retention` | `backend/app/services/game_recovery.py:52` | game_recovery.backfill_closed_room_retention / purge_expired_closed_rooms; ORM orphan cascade |
| `event_agendas` | `backend/app/services/event_store.py:87` | event_games agenda read/save, event delete; main quiz delete references |
| `event_decks` | `backend/app/services/event_store.py:108` | event_games deck upload/list/get, agenda binding and delete; retention preview read |
| `event_drafts` | `backend/app/services/event_store.py:9` | events owner CRUD; event_games ownership, clone, delete and concurrency update |
| `event_game_sessions` | `backend/app/services/event_store.py:41` | event_games legacy session create/read and run; main.save_game locks link |
| `event_presentation_retention` | `backend/app/services/event_store.py:78` | event_games retention preference / program completion / delete; preview read |
| `event_quiz_selections` | `backend/app/services/event_store.py:36` | event_games selection create/read/change and event delete; main quiz delete references |
| `event_reports` | `backend/app/services/event_store.py:62` | main.save_game creates; report reads; periodic expiry delete; trusted extend_event_report CLI separately |
| `event_runs` | `backend/app/services/event_store.py:95` | event_games start/run/cursor/control; main display and quiz deletion references |
| `event_step_reports` | `backend/app/services/event_store.py:137` | main.save_game creates; step report reads; periodic expiry delete; trusted extension CLI separately |
| `event_step_sessions` | `backend/app/services/event_store.py:129` | event_games scoped step session create/read/control; main.save_game locks link |
| `game_players` | `backend/app/services/game_recovery.py:86` | game_recovery and main websocket participant/recovery paths; room orphan cascade |
| `game_room_identities` | `backend/app/services/game_recovery.py:44` | room_creation stage and game_recovery backfill; room orphan cascade |
| `game_rooms` | `backend/app/services/game_recovery.py:22` | room_creation stage, main game state/recovery/locks, game_recovery expiry purge |
| `import_history` | `backend/app/main.py:155` | main quiz import success/failure record and history query |
| `poll_definitions` | `backend/app/services/poll_store.py:10` | polls create/list/get; poll_excel commit; poll_join and poll_results definition read |
| `poll_import_batches` | `backend/app/services/poll_import_store.py:10` | poll_excel commit/idempotent import query |
| `poll_participants` | `backend/app/services/poll_store.py:30` | poll_join register/rejoin/token/eligibility; poll_results |
| `poll_sessions` | `backend/app/services/poll_store.py:20` | poll_join create/read/close/vote lock; poll_results shared locks |
| `poll_votes` | `backend/app/services/poll_store.py:42` | poll_join vote and duplicate query; poll_results reads |
| `published_quiz_sets` | `backend/app/main.py:137` | main catalog reads, content_seed publication; content_copy locks source set |
| `questions` | `backend/app/main.py:120` | main create/list/update/delete/import; content_seed/content_copy; quiz cascade |
| `quiz_reports` | `backend/app/services/quiz_report_store.py:10` | quiz_report_store stage, quiz_reports read, main expiry delete |
| `quizzes` | `backend/app/main.py:113` | main create/list/delete/locks; room_creation and content_seed/content_copy |
| `users` | `backend/app/main.py:171` | main register/login; owner lookup in event/poll/report routes |

All sequence dependencies are ordinary owned id sequences, not UUID or room-pin identities:

| Sequence | Column |
|---|---|
| `import_history_id_seq` | `import_history.id` |
| `published_quiz_sets_id_seq` | `published_quiz_sets.id` |
| `questions_id_seq` | `questions.id` |
| `quizzes_id_seq` | `quizzes.id` |
| `users_id_seq` | `users.id` |

Candidate sequence entitlement: USAGE individually where actual inserts require nextval; no UPDATE/setval, blanket future objects, or broad SELECT by assumption. Need real PG16 tests for exact behavior.

## 3. Critical boundaries before grants

- Current backend/ci_tools/restricted_runtime.py uses broad CRUD on public tables and sequence USAGE for CI compatibility; not a least-privilege production entitlement. New integrated target remains NOLOGIN. Do not modify it or enable login in V01.
- main.py startup lines 316-332 invokes optional publication, retention/identity backfill, game recovery/freeze and commit. Lines 353-360 schedule room/report cleanup. Include these paths (and Poll enabled/disabled, import, WebSocket, event/step reports); reading endpoint lists alone will miss required DML and cascades.
- Row locks matter: room_creation.py:24 locks Quiz; content_copy.py:31 locks PublishedQuizSet; main.py:286 locks event session link models; poll_results.py:47/67 shared locks and poll_join.py:189/215 write locks. A naive read-only table classification may fail; prove required row-lock privileges on actual PG16, consider narrow column entitlement only if justified and consistent with approved policy. Do not grant table UPDATE automatically to pass a lock.
- app/services/poll_schema.py contains additive ALTER TABLE/CREATE INDEX helper but no invocation/import in the 49 reviewed production Python sources (definition only). Preserve exclusion from runtime execution, verify any external invocation separately; no DDL grants to support it.
- app/services/extend_event_report.py trusted deployment-shell command updates report expiry and locks rows; app/services/preview_event_retention.py read-only operator preview uses DATABASE_URL; app/content/publish_initial_sets.py explicitly supports one-shot publication (dry-run default). Distinguish operator tools from routine API paths; do not silently authorize them or grant admin/migrator roles to runtime. Startup publication remains a real separate app path.
- Candidate permission evaluation must handle ORM flush/cascades, locking, explicit vs effective rights, PUBLIC/default ACL, column-level grants, no runtime ownership or membership (including SET/ADMIN), shared objects/foreign databases, and the future AD-04 revision read exception only after A04. No assertion that all 25 tables require all four verbs.

## 4. A03-V02 entry and gates

V02: produce explicit object/verb candidate matrix (required, forbidden, unproven) for all 25 tables and 5 sequences, with source references for each affirmative requirement, locking/cascade exceptions and operator boundary; then targeted real PG16 positive/negative proof on fresh disposable cluster, before any runtime enablement. New Build Gate for scoped implementation remains conditional on that inventory. Do not conflate inventory and actual grants. Unknown or uncertain entitlement stays unresolved, not silently granted. Test exact 42501 only on necessary real denial probes, verify unchanged 297/297 and regression.

F-01/F-02/F-04/F-07 OPEN; F-03 historical and F-05 role-only performance OPEN, F-06 physical OPEN, F-08 verified closed. Completion Gate HOLD; Production Security Gate NO-GO. Start/Reviewed `6fa797509351691fc7ebeca46adcd1710db11c45`; V01 Closing established by actual GitHub delivery and exact-head CI. No local PC, live, main, credential changes or operator action.
