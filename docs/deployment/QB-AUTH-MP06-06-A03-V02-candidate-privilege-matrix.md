# QB-AUTH MP06-06 A03-V02 — Candidate effective privilege matrix

Date: 2026-12-29 Europe/Istanbul. VERIFY. Start/Reviewed `2bed1cc997e4a022d2d86fee525de41b212044d8`, delivery/QB-AUTH-MP06-06-A03-V01. Exact remote HEAD verified; predecessor S07 -> this Start one commit/one documentation file (app sources unchanged from V01 audit). Exact-head [Production Build Verification 52442044974](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/52442044974) and [Migration Foundation Security 52442044982](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/52442044982), both success; all 3 jobs successful. V01 CLOSED (inventory only). F-02 remains OPEN. No grant, authorization, role login, schema, product behavior, dependencies or database changed.

## 1. Candidate policy, not an entitlement grant

Use reviewed QB-SBC-V1 25 tables and 5 sequences. Every table SELECT/INSERT/UPDATE/DELETE dimension assigned below; every sequence USAGE/SELECT/UPDATE assigned. Code anchors relative to backend/app at exact Start; main.py top-level, other bare names refer to routes or services as identified in V01. Source inspection is not proof of executed SQL or effective ACL. Required source access still needs actual PG16 proof. No blanket CRUD or future/default grants. This is only a candidate and must not be applied to a production or operator target.

- R = required candidate based on an observed application path. For SELECT/INSERT, table scope is the current candidate (ORM full-row materialization/RETURNING and insert paths; additional column shrink not assumed). For DELETE, actual authorized application operation or ORM cascade.
- C = UPDATE restricted to listed columns, not table UPDATE. Source-based candidates only; actual generated SQL must be checked. Do not silently broaden on failure. Schema crosscheck confirms every named column exists. Other columns and whole-table UPDATE denied.
- D = deny by default, no necessary routine app operation found; confirm via full regression and real denial probes; not an assertion that no other code could ever need access.
- L = lock-only UPDATE dependency, exact column and risk disposition unresolved; no table UPDATE and no automatic grant.
- O = operator-specific UPDATE, not routine app scope. Trusted command still uses SessionLocal today; resolve explicit operator capability and credentials before runtime policy goes active, no silent feature removal or runtime elevation.
- H = unresolved actual SQL execution (flush/ordering); hold and run targeted proof, no grant by assumption.

## 2. Application tables — 100 decisions

| Public table | SELECT | INSERT | UPDATE | DELETE | Source evidence (candidate) |
|---|---|---|---|---|---|
| `closed_room_retention` | R | R | D | R | game_recovery.py:62-81; main.py:769 (backfill/close insert; orphan purge) |
| `event_agendas` | R | R | C: `steps` | R | event_games.py:82-84,99-107,149-154 |
| `event_decks` | R | R | C: `agenda_unlinked_since` | R | event_games.py:64-65,82-84,143-148,157-176,184-195 |
| `event_drafts` | R | R | C: `title`, `organization`, `scheduled_at`, `revision`, `updated_at` | R | events.py:40-75; event_games.py:26-32,82-85,150-151,406-408 |
| `event_game_sessions` | R | R | L | D | event_games.py:573-599; main.py:280-286 locks historical link |
| `event_presentation_retention` | R | R | C: `preference`, `program_completed_at` | R | event_games.py:53-58,82-84,140-141,304 |
| `event_quiz_selections` | R | R | C: `quiz_id` | R | event_games.py:82-84,409-419,560-567 |
| `event_reports` | R | R | O: `expires_at` | R | main.py:277-297,353-360; event_games.py:478-480; extend_event_report.py:21-35 operator only |
| `event_runs` | R | R | C: `steps`, `cursor`, `view`, `revision` | D | event_games.py:77-79 denies deletion after start,243-262,280-308,328-330,361-362 |
| `event_step_reports` | R | R | O: `expires_at` | R | main.py:277-297,353-360; event_games.py:546-548; extend_event_report.py:23-35 operator only |
| `event_step_sessions` | R | R | L | D | event_games.py:498-537; main.py:280-286 locks historical link |
| `game_players` | R | R | C: `score`, `answered_question_index` | R | main.py:1344-1366; game_recovery.py:32-39,72-81,151-165 |
| `game_room_identities` | R | R | D | R | room_creation.py:31-42; game_recovery.py:35-39,72-81,96-102 |
| `game_rooms` | R | R | C: `phase`, `question_index`, `answer_stats`, `remaining_seconds`, `deadline_epoch` | R | room_creation.py:31-42; main.py:302,328-332,754-770,1344; game_recovery.py:72-81,118-165 |
| `import_history` | R | R | H | D | main.py:1227-1268,1287-1301,1321-1322; final status fields before commit; verify SQLAlchemy flush |
| `poll_definitions` | R | R | D | D | polls.py:21-45; poll_excel.py:165-179; poll_join.py:60,68-79,201 |
| `poll_import_batches` | R | R | D | D | poll_excel.py:165-184 import idempotency and batch insert |
| `poll_participants` | R | R | D | D | poll_join.py:109-142,146-153; poll_results.py:28-29 |
| `poll_sessions` | R | R | C: `status` | D | poll_join.py:66-82,188-189,214-225; poll_results.py:46-47,66-67 locks |
| `poll_votes` | R | R | D | D | poll_join.py:173-175,193-208; poll_results.py:24-25 |
| `published_quiz_sets` | R | R | L | D | content_seed.py:98-127 opt-in startup publish (main.py:321-325); content_copy.py:25-31 locks |
| `questions` | R | R | C: `question`, `image_url`, `image_alt_text`, `explanation`, `option1`, `option2`, `option3`, `option4`, `correct`, `time` | R | main.py:622-634,656,664-698,1245-1259; content_seed.py:109-119; content_copy.py:46 |
| `quiz_reports` | R | R | D | R | main.py:302-306,353-360; quiz_report_store.py:24-42; quiz_reports.py:31-52 |
| `quizzes` | R | R | L | R | main.py:446-451,597-608,640-656,754; room_creation.py:24; content_seed.py:106-107 |
| `users` | R | R | D | D | main.py:509-525; owner lookups events.py:25-29,poll_join.py:45-48 |

Independent coverage crosscheck: 25/25 exact table names; 100 cells = 64 R, 19 D, 10 C (32 named update columns), 4 L, 2 O, 1 H. No missing/extra table or invalid named update column. All 25 tables need candidate SELECT and INSERT including opt-in startup content publication; DELETE must only be allowed on its explicitly listed tables. Whole-table UPDATE is not proposed for any table. Ordinary SELECT/INSERT/DELETE do not confer TRUNCATE, REFERENCES, TRIGGER, grant option or ownership. Do not equate source row-level ownership checks to database-enforced row-level isolation.

## 3. Sequence contract — 15 decisions

| Sequence | Exact dependency | USAGE | SELECT | UPDATE |
|---|---|---|---|---|
| `import_history_id_seq` | `import_history.id` | R | D | D |
| `published_quiz_sets_id_seq` | `published_quiz_sets.id` | R | D | D |
| `questions_id_seq` | `questions.id` | R | D | D |
| `quizzes_id_seq` | `quizzes.id` | R | D | D |
| `users_id_seq` | `users.id` | R | D | D |

All five insert paths create integer IDs. PostgreSQL USAGE supplies nextval/currval; direct sequence SELECT and UPDATE/setval unnecessary in current source, deny pending actual test. No broad grant on sequences/default ACL. Verify generated inserts/RETURNING, rollback semantics including expected sequence gaps, and exact 42501 for setval/direct sequence reads using synthetic targets; never assert sequence counter rollback (nextval is nontransactional). See [PG16 GRANT](https://www.postgresql.org/docs/16/sql-grant.html).

## 4. Decisions requiring real proof before final grant set

### V02-D01 — row locking

[PG16 SELECT](https://www.postgresql.org/docs/16/sql-select.html) specifies row-lock clauses need SELECT and UPDATE on at least one column of every locked table. FOR SHARE is not a read-only privilege alternative. Confirm SQLAlchemy rendered SQL and which relations actually lock, not only model names. Four L rows: quizzes, published_quiz_sets, event_game_sessions, event_step_sessions. Other row locks on game_rooms and poll_sessions have necessary business UPDATE columns already in C. EventDraft intentionally uses SQL no-op UPDATE of revision (event_games.py:26-29), so revision is an actual update requirement.

S01 should use a disposable PG16 baseline and temporary test role, confirm SELECT is allowed, actual existing row lock denied 42501 with no UPDATE; test column-limited UPDATE + lock positive; verify whole-table UPDATE remains false and unrelated column update denied 42501; explicitly demonstrate granted column is writable (rollback), not a lock-only privilege. No new lock column, function, SECURITY DEFINER or lock semantics change without reviewed justification. Candidate column choice for four L objects remains HOLD: published metadata and persistent event links have integrity impact; even a single existing-column grant authorizes actual mutations, and event_step_sessions has no obvious harmless column. Assess options with evidence and explicit risk acceptance before applying actual runtime ACL. Don't make a lock column selection silently. Do not replace row locks with advisory locks in this step.

### V02-D02 — observed updates vs actual SQL

ImportHistory initially staged with RUNNING then fields assigned before commit; inspect real emitted SQL and prove whether INSERT includes final values or UPDATE happens (including autoflush). H must resolve by targeted test, including success and failed history. Column candidates at C must be exercised against generated SQL, not inferred only from final Python objects. Check cascade delete for question and three dependent closed room models; ORM uses delete-orphan, do not assume PostgreSQL FK automatically deletes. Explicit event deletion denies run/session presence then deletes retention/deck/agenda/selection; historical session links survive room purge. Preserve behavior. Verify existing report creation and expiry purge, and rollback for denied attempts. No DDL or REFERENCES entitlement for ordinary inserts against existing FK.

### V02-D03 — operator boundary

The report expiry extension CLI is explicitly trusted deployment-shell use and calls SessionLocal on EventReport/EventStepReport; routine API never updates reports. O marks expires_at only, not permission yet. Owner/reviewer must choose a separately scoped operator grant and credential or explicitly retain only the narrow expiry update on runtime with documented residual risk. No existing operator command disabled in V02; do not make the product gate GO until this is resolved. The read-only retention preview command and opt-in content publication reviewed in V01 likewise retain their distinct boundaries. No access to a provider instance or live credential.

## 5. Next bounded build gate — real PG16 privilege semantics

A03-S01 candidate: test-only hosted disposable PG16 proof for row locks and column privileges, no runtime grants or login on the integrated fresh target, no product changes. Establish fresh synthetic baseline/role, prove positive/negative exact SQLSTATE and catalog checks; use real existing synthetic rows, check denied statement targets exist, no destructive action, rollback. Scope:
1. SELECT allowed with no table UPDATE; FOR UPDATE/FOR SHARE denied 42501; single-column grant permits row lock and designated UPDATE only; unrelated update and grant option still denied. Effective has_table_privilege, has_column_privilege, has_any_column_privilege evidence; exact per-column checks.
2. Sequence USAGE permits nextval/currval and generated insert; direct sequence SELECT and setval fail 42501. No assumptions about rollback of sequence advances.
3. Preserve existing CI role fixture and full regression; 297/297 final baseline. Later S02 actual app SQL trace/flush, positive and negative candidate ACL, then staged role enablement only after L/O/H disposition and effective ACL validator. F-02 PRIV-01..12 remain open until real evidence, product integration, physical/hosted review. Do not claim S01 alone verifies all the matrix entries.

A02 scoped disposable evidence handoff remains valid; BOOT-07/08 remaining explicit fault boundaries and BOOT-09..12 open. F-01/F-02/F-04/F-07 OPEN; F-03 and F-05 OPEN under prior gates; F-06 physical OPEN, F-08 verified closed. Completion Gate HOLD. Production Security Gate NO-GO. Start/Reviewed `2bed1cc997e4a022d2d86fee525de41b212044d8`; Closing determined by exact GitHub delivery CI. No local computer, main, deployment or live operation.
