# POLL-SURVEY-00 — Dual-mode Poll Studio architecture and acceptance contract

**Status:** proposed / documentation-only / no implementation authorization in this PR  
**Decision:** POLL-ARCH-02 — Dual Mode, Separate Persistence, Shared Infrastructure  
**Verified parent:** `c06052d2ba5c54f990d318cb9f39f01b5acc947d` (POLL-ACCEPT-FIX01 QR; draft PR #73)  
**Product modes:** existing **Live Poll** (one question per session) and new **Survey Form** (multiple questions per session).  
**Launch policy:** existing Live Poll physical acceptance must remain valid. Survey Form is an independent feature, not a prerequisite for the December 12 event.

## 1. Verified implementation baseline (source of truth)

- `app/services/poll_store.py` currently defines `PollDefinition`, `PollSession`, `PollParticipant`, `PollVote`; a definition stores exactly one question and JSON options. `PollVote` is unique on `(session_id, participant_id)`.
- `app/schemas/polls.py` validates a single-choice question (1–500 characters), 2–6 distinct options (each at most 160 characters).
- `app/routes/polls.py` exposes owner-scoped single-poll definition creation/listing.
- `app/routes/poll_join.py` has an independent Poll invite, browser-scoped anonymous join-key and per-session participant token; one accepted vote is immutable. Neither an Event session nor a Quiz room is required.
- `app/routes/poll_results.py` returns owner and read-only Display aggregates. `PollHost.jsx`, `PollJoin.jsx` and `PollDisplay.jsx` are dedicated Live Poll surfaces.
- `app/routes/poll_excel.py` parses one worksheet with exact headings `Soru, Seçenek1..Seçenek6`; preview is read-only; commit atomically creates **one PollDefinition per populated row**. Existing upload gates: <=1 MiB compressed, <=5 MiB expanded total, <=2 MiB for any ZIP member, <=100 data rows, <=100:1 compression, maximum two simultaneous parses per process. File replay is owner-scoped with `PollImportBatch`.
- The existing Live Poll QR and local two-phone Host/Player/Display/F5/close acceptance were reported PASS by the tester. These reports do **not** verify Survey Form or Render ingress.

## 2. Non-negotiable compatibility / isolation

1. Leave existing `poll_definitions`, `poll_sessions`, `poll_participants`, `poll_votes`, `poll_import_batches`, Live Poll API routes, invite syntax `?poll=`, read-only Display credential, and already accepted votes unchanged.
2. **Never reuse `PollVote` for a multi-question answer** or alter its unique `(session_id, participant_id)` constraint.
3. New objects and endpoints use the distinct `survey_` namespace, and Survey URLs use a distinct `?survey=` route. Never silently reinterpret an existing `?poll=` link.
4. Shared auth, database engine, security validation, Excel parser helpers and UI styling are allowed; shared business identity, credentials, and vote tables are not.
5. Event Studio/Quiz integration is out of this first Survey Form MVP. No new agenda kind, quiz scoring, PIN or Event-specific requirement.
6. All new schema changes are additive, repeatable and safe on an existing PostgreSQL volume. No reset or destructive migration.
7. Existing Poll tests and physical checks remain mandatory regression gates after each implementation sprint.

## 3. MVP product semantics (proposed for implementation)

- A Survey Form has title (1–160 chars), 1–100 ordered **single-choice** questions, 2–6 unique nonempty options each (reuse PollCreate per-question validation). No correct answer, grades, score or demographics.
- **No optional question editing after session opening.** Host may build/edit a draft; opening snapshots the definition and the exact question order/option labels into a session. Any later draft revision cannot reinterpret an existing response.
- One session uses one QR/invite, permits many questions in sequence, and is owner-opened/owner-closed.
- Questions may be skipped. A skip is **not** a stored choice; report denominators must distinguish participants, respondents per question and completed forms. This means a person can complete with unanswered questions.
- An individual answer is immutable after acceptance. Exact same-answer replay returns the existing receipt; selecting a different option on that question returns 409. Each question is limited to one accepted answer per issued participant identity in that survey session.
- The participant explicitly presses **Finish survey**. Completion is persistent and idempotent; a completed participant cannot add new answers. After refresh, recover completed state and any saved answers from the server, without silently minting a new identity.
- Closing a session blocks new joins, answers and completion transitions that would mutate data; owner/read-only Display reports remain retrievable. On a concurrent close/answer boundary, database serialization decides the winner consistently.
- Anonymous identity is **browser/session credential** scoped, not verified one-person-one-form. Reusing an existing key on refresh is quota-free, as with Live Poll. No names, emails or IP addresses stored in response rows.

## 4. New persistence boundaries (proposed)

| New table | Key attributes / responsibility | Integrity requirements |
|---|---|---|
| `survey_forms` | id, owner_id, title, revision, status, timestamps | owner FK; revision protected; no delete of a referenced published snapshot |
| `survey_questions` | id, form_id, position, question, ordered JSON options | unique(form_id, position); stable question id; PollCreate-equivalent validation |
| `survey_sessions` | id, form_id, form_revision, status, snapshot JSON, invite_digest, optional display_digest, opened_at, closed_at | hashed high-entropy capabilities, unique invite/display digests; immutable session snapshot; owner-controlled state |
| `survey_participants` | id, session_id, join_key_digest, token_digest, joined_at, completed_at | unique(session_id, join_key_digest); authenticated scoped access |
| `survey_answers` | id, session_id, participant_id, question_id, option_index, accepted_at | unique(session_id, participant_id, question_id); FK ownership and question membership enforced; option index range verified against snapshot |
| `survey_import_batches` | id, owner_id, file_sha256, mode, result_form_id, created_at | unique(owner_id, file_sha256, mode); owner- and mode-specific idempotence |

**Schema detail gate before SURVEY-01:** Decide whether snapshot questions use a dedicated immutable child table or a versioned JSON snapshot. Either is acceptable only if DB/route checks bind an answer to the *opened session's immutable question set* rather than a mutable draft. Use stable question IDs and immutable option ordering. Avoid storing raw invitation or participant bearer tokens.

The existing `PollImportBatch` records remain unchanged. Do not move or reinterpret historical Live Poll Excel batches. A file imported once as Live Poll and later as Survey Form must produce independent, correctly scoped objects; repeating the same bytes in the *same* mode must not duplicate them.

## 5. API surface (proposed; no routes implemented in SURVEY-00)

### Owner-authenticated
- `POST /surveys`: create draft title and questions, validate all questions atomically.
- `GET /surveys?limit=&offset=`, `GET /surveys/{form_id}`: owner-scoped list/detail.
- `POST /surveys/{form_id}/sessions`: open a session from validated draft and freeze the question snapshot. Return invite and read-only Display credentials once; never leak to another owner.
- `POST /survey-sessions/{session_id}/close`: owner-only, idempotency behavior specified and tested before implementation.
- `GET /survey-sessions/{session_id}/results`: owner-only counts/percentages per question, completed count and explicit denominators.
- `POST /surveys/import/preview?mode=form`, `POST /surveys/import/commit?mode=form`: same protected parser gates, separate form-creation transaction and mode-scoped replay key.

### Anonymous participant with scoped credential
- `GET /survey-invites/{invite}`: public current session snapshot only while joinable.
- `POST /survey-invites/{invite}/join`: idempotent stable browser join key; anti-abuse limiter; returns scoped credential.
- `GET /survey-sessions/{session_id}/me`: authenticated snapshot, accepted answers, completion and open/closed status for F5.
- `POST /survey-sessions/{session_id}/answers`: question id + option index; first accepted answer immutable; exact replay idempotent.
- `POST /survey-sessions/{session_id}/complete`: once-only completion, idempotent retry.

### Display read-only
- `GET /survey-sessions/{session_id}/display-results`: separate capability, aggregate-only; no raw participant IDs, secrets or individual answers.

**HTTP contract:** 401/404 for unauthenticated or out-of-scope access without leaking cross-owner entities, 409 for conflicting answers, completion/close race or stale version, 422 for schema/row/scope errors, 429 for rate limiting or full Excel parser admission. Failure cases must be regression tested and must not change current Live Poll error meanings.

## 6. State machines and transaction rules

- **Definition:** draft -> frozen snapshot at session open; no edit/reorder of a live session snapshot.
- **Session:** open -> closed (terminal). Closing preserves aggregate read access. Do not invent a session restart that bypasses immutable answers.
- **Participant:** joined -> partially answered -> completed. `completed_at` is terminal. Closing can leave legitimate incomplete participants; do not silently count them as completed.
- **Answer:** absent -> accepted immutable. Reject response to question not in that session's immutable snapshot.
- **Race boundaries:** serialize answer/complete/close against the same session/participant locks in PostgreSQL. Avoid relying on SQLite locking semantics as evidence for PostgreSQL race safety. A concurrent duplicate answer must result in only one row.
- **Progress recovery:** F5 obtains authoritative server data. Local browser storage holds only the necessary scoped join secret/credential. No automatic identity reset on token failure.

## 7. Reporting and denominator rules

- For each question `q`: `answers(q)` is the number of accepted answers; each option's `percent_of_answers` uses `answers(q)` as denominator (0 -> 0%, no divide by zero).
- `joined_count` counts registered browser identities in the survey session, **not unique humans**.
- `completed_count` counts participants with `completed_at`, not number of submitted answers.
- `completion_rate_percent = completed_count / joined_count * 100` when joined_count > 0; for zero joins show 0 with clearly labeled denominator.
- `unanswered_count(q) = joined_count - answers(q)`, explicitly representing skipped *or not yet answered* (do not label all missing as deliberate skips).
- Aggregate-only anonymous Display; owner access to results does not imply permission to retrieve individual respondent profiles or cross-question identifiable records in MVP.

## 8. Security, retention and operational gates

- Reuse the existing compressed/uncompressed ZIP limits, concurrency semaphore and strict parser validation, not an unsafe second XLSX reader.
- Survey joins need their **own** per-IP/session rate-limit namespace and must not exhaust login, existing Live Poll, Quiz or Event quotas. Proxy trust still needs physical confirmation, especially Render ingress.
- Secret material: digest at rest; no tokens in logs or public summary; session-scoped bearer only.
- Data retention/deletion **requires an explicit pre-release policy** (duration, user-initiated deletion behavior, how survey answers and sessions are purged together). Until decided, do not claim default retention or production readiness. Avoid indefinite retention by accident.
- Deployment topology/worker count impacts process-local limiters and Excel semaphore; multi-worker release requires a documented shared enforcement strategy or a deliberate supported single-worker restriction.
- Existing Render proxy and prior Event->Poll stacked PR dependency (SR02 M1/M4) remain independently tracked; this document does not close them.

## 9. Implement in micro-sprints and evidence gates

| Sprint | Smallest deliverable | Required test / gate |
|---|---|---|
| SURVEY-00 | This contract; senior-ready requirements, no production code | Freshness, architectural review of invariants; draft PR |
| SURVEY-01 | Additive models, migration, owner-scoped draft creation | PostgreSQL migration on existing data, repeat startup, owner isolation, Live Poll regression |
| SURVEY-02 | Shared protected XLSX preview; mode=form atomic import | 100 rows, blank 102 / dimensionless, ZIP resource & concurrency, same-file replay separate per mode |
| SURVEY-03A | Survey invite and stable participant identity | anonymous scope, malicious token, F5, per-IP abuse, proxy boundary |
| SURVEY-03B | Answers + finish + concurrency safety | 1 answer per identity/question, replay, answer-close-complete races under PostgreSQL |
| SURVEY-04 | Host UI, list/start/close, QR, Player sequential UX | browser/mobile smoke, tab refresh, no Live Poll route interference |
| SURVEY-05 | Aggregate/report and read-only Display | exact denominators, zero votes, answer secrecy, F5, close |
| SURVEY-06 | Integrated CI, independent senior review, physical acceptance | existing Live Poll tests repeat; Survey two-phone and multi-question form, no merge without explicit approval |

**Stop/go:** implementation PRs must be individually scoped, based on exact reviewed parent, and have matching-head CI PASS. No premature Event Studio integration. Physical acceptance of Live Poll already observed does not substitute for Survey Form acceptance.

## 10. Open decisions requiring review before SURVEY-01 or release

1. **Snapshot storage:** JSON in session vs immutable snapshot child rows; prove query and answer validation invariants.
2. **Skipped answers:** no placeholder answer row; unanswered = missing answer; provide accurate labeling.
3. **Session close when partial:** retain valid accepted answers, leave `completed_at` unset and report incomplete participants.
4. **Retention:** set explicit time-to-live and owner deletion policy before release (blocking release decision).
5. **Import naming:** form title requested on import commit; all rows become one form, each non-empty row a question.
6. **Deployment proxy:** local Docker and Render verified separately before declaring anti-abuse complete.

## 11. Current acceptance record (not conflated with new work)

**Reported PASS for Live Poll:** QR generation, same-Wi-Fi phone opening, two accepted votes, owner+Display aggregates, Host/Display/Player F5, session close preserving aggregates.  
**Still open:** Excel import physical re-test, source-IP through actual proxies (Docker+Render), parallel parser load/RSS rehearsal, Event/Poll PR merge ordering.  
**New Survey Form:** contract only; zero code, tests, physical acceptance or deployed endpoints at this point.
