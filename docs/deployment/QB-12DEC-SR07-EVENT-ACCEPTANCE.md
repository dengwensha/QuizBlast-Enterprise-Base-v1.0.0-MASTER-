# QB-12DEC — SR07-FIX03 event release acceptance supplement

Date: 2026-12-09. Event: 2026-12-12. Target 50–100 participants; rehearsal 20–30.
Decision: NO-GO for live event until mandatory gates pass. Technical candidate only.
Scope: no new features; improve and verify existing release. Poll excluded by product owner decision.
This supplement takes precedence over conflicting event-profile instructions in QB-12DEC-SR06-EVENT-RUNBOOK.md only where explicitly stated. All other recovery, backup, privacy and acceptance instructions remain applicable. It is not authorization to deploy.

## 1. Immutable candidate and evidence

- G09 baseline: e974f455e368de2ddd42b4e56955539f936cadbe.
- SR07-A reviewed runtime: 3654f51662c79f63546ce56fe9339068ecbbffdb.
- SR07-FIX01 RED: 3d8f71624a2fac06bca84a6dbdf5584360ef20b9; run 48274932071 reproduced both start persistence failures.
- SR07-FIX01 GREEN: ad82b85b7a22c35d5d028d9c65ad51467efedfe1; run 48276210138 success.
- SR07-FIX02 runtime/test candidate and FIX03 start/reviewed HEAD: c64e001e694ae44e030f81b5b543417a17e411ed; run 48280471523 success (48 successful steps, one conditional failure-log step skipped).
- Comparison against G09 baseline: 9 commits ahead, 0 behind, 26 changed files before this documentation-only commit.
- Branch: feature/SR07-FIX03-event-readiness. Record actual FIX03 closing SHA and CI result externally after commit; do not assume this document's own SHA in advance.
- Build/deploy only an explicitly approved immutable candidate and record actual image digest, configuration, target URL and operator. No floating branch or automatic event redeployment. No merge, deployment, secret mutation, content publication, volume deletion or new features authorized.

## 2. Event release profile

Host Game, Join Game, Display Screen, Admin Panel, ready question sets and Event Studio are in scope. Poll is not.
Set QB_POLL_ENABLED=0 explicitly for Compose and hosted backend. Verify effective value through GET /api/release-features returning {"poll_enabled":false}; verify actual route 404s with valid owner/participant credentials in isolated staging, all three direct entry types blocked, six home modules, Quiz and Event Studio operational. Preserve Poll tables, data and code. Never enable Poll as an incident workaround.
SR07-FIX02 passed the integrated production Compose profile transition: create/close synthetic Poll with vote, switch off, 13 HTTP 404 probes, browser navigation/direct entries, real Event timed break/Display, real Quiz guest join and answer, switch on and compare retained definition and vote. This is CI evidence, not proof on the actual event host.
The old M5 Poll physical tests and M6 Poll100/combined Quiz100+Poll100 three-run requirement become NOT APPLICABLE FOR THIS EVENT ONLY after actual target isolation passes and owner explicitly approves the revised gate record. Until then mark them OPEN, not PASS; do not claim M6 closure. Poll release acceptance remains mandatory for any later enabled release. Never toggle profiles with active sessions.
QUIZ_ROOM_MAX_PLAYERS=120; keep auth limits and private DB. Startup QB_PUBLISH_INITIAL_CONTENT unset after approved publication. One backend process/replica only. Provisional backend budget 1 GiB and at least 1 vCPU, subject to target load evidence. On Render single-service deployment frontend/backend share resources; measure actual limits and process/container usage, not assumed backend-only allocation. Render has no PPTX converter: use verified PDF; if PPTX is mandatory choose a verified converter topology instead.
Local Compose backend port 8001 loopback; frontend 5173. Public HTTPS/WSS and reachable QR origin mandatory. Keep secrets out of logs and repository. Follow QB-G09-F01-LAN-QR.md: rerun launcher after network change before room creation; existing QR does not update automatically.

## 3. SR07 findings disposition

| ID | Disposition | Remaining evidence |
|---|---|---|
| P1-01 start persistence | CI PASS for real PostgreSQL lock and application-level lost acknowledgement; same PIN retry, memory rollback and single task | Actual TCP acknowledgement loss and changing roster during uncertainty not tested; operational recovery check |
| P1-02 target capacity | OPEN | M6 target load |
| P1-03 QR/presentation | OPEN | G09-F02 and M5 real devices, HTTPS, visual PDF |
| P2-01 break clock | CI PASS | Host/Display physical timing and reload |
| P2-02 Poll disabled profile | Integrated CI PASS | Actual target isolation and owner scope approval |
| P2-03 QR popup start | CI PASS | Real device delayed start and double-click |
| P2-04 IP changes | Controlled procedure | Windows LAN and HTTPS checks |
| P2-05 restore | OPEN | Actual isolated restore |
| P3-01 break polling at zero | Deferred proposal | Owner accepts after event |
| P3-02 Poll bundle separation | Deferred proposal | Owner accepts after event |

SR07-A was an internal source review, not independent external sign-off. SR06 residual risks remain in original runbook; do not silently close them. No new P0 finding is not a proof of absence.

## 4. Physical acceptance checklist (G09-F02/F07, G10; M5)

Each row requires exact candidate/image, target, time, operator, device/browser, evidence, PASS/FAIL/NOT RUN. All rows initially NOT RUN for this candidate. Historical passes on older images are background evidence only. No active real attendee game during failure injection.

| ID | Acceptance |
|---|---|
| FT-R01 | Clean checkout, exact SHA, rebuilt image digest, effective env, readiness, same-origin proxy, existing DB preserved |
| FT-R02 | Windows LAN launcher actual adapter; QR current origin and PIN, copied link; repeat on another network before creating a new room |
| FT-R03 | Three phones read TV QR from 3–5 m; direct camera/scanner opens HTTPS, joins correct standalone and Event room; no stale origin |
| FT-R04 | Host QR popup large/normal, sticky start control, live participant count excludes Host/Display, ESC, one start under rapid clicks, auto-close only after start |
| FT-R05 | Three-second prep, question number, full answer window, Host/Display/phone clock difference at most 1 s under normal network; answers, result, interim ranking, next |
| FT-R06 | Pause/resume, timeout lock, early answer, no duplicate vote/answer, next timer reset |
| FT-R07 | Player/Host/Display F5 and Wi-Fi reconnect; same identity, roster, question, score, answer, time; Host back/forward; manual fullscreen reentry after reload |
| FT-R08 | Final podium, individual result, report owner boundary, history/F5, ranking matches, host excluded; isolated restart preserves accepted data |
| FT-R09 | Event create/edit, PDF/PPTX where supported, multiple quiz, reorder, save/reopen, active/next/completed, separate quiz PINs, return to agenda, individual and overall reports |
| FT-R10 | Presentation agenda and Host show title/count rather than slide raster; actual Display shows all pages, manual/remote and timed advance, last page stops |
| FT-R11 | F02 font diagnosis: record actual PPTX/PDF source, converter font inventory/matches, compare source Office view and converted PDF/display; verify Turkish characters, numbers, layout, every event deck. Preconverted approved PDF is acceptable workaround only with actual visual PASS |
| FT-R12 | Timed and untimed breaks, save/reopen duration, start Host/Display clock, F5 retains countdown, difference at most 1 s under normal network, zero remains until manual complete, next title and transitions |
| FT-R13 | TV 16:9 and 4:3 where available, fullscreen/fit across PDF/quiz/break/podium transitions, no clipping, QR readability |
| FT-R14 | Ready sets six baseline sets/44 questions, grade 3/5 filters, preview/launch and Event integration; startup publication disabled |
| FT-R15 | Exact target Poll disabled endpoint, 13 HTTP 404 checks, three deep links, six menu modules, Quiz/Event smoke; record owner approval before retiring Poll load gates |
| FT-R16 | Backup Host, offline agenda/PDF, incident exercise, secure backup and verified isolated restore, previous accepted immutable rollback image/config |

Also carry forward every unresolved original FT-B/SR06 physical criterion not explicitly superseded. Do not treat missing TV format or device as a PASS.

## 5. Load and operations sequence

1. G09-F02 source/font comparison and physical regression on exact candidate; verify PDF fallback.
2. G10 actual TV and phone tests, G11 isolated local 25/50/100 incremental load where hardware permits. Local results are diagnostic, not target capacity proof.
3. G12 provision approved staging target, G13 verify exact image, HTTPS/WSS, profile, DB privacy, actual limits, no active attendee data. Provider and paid plan remain unselected until approved.
4. M6 target: separate generator, synchronized clocks with measured error bound, tools/perf/quiz_load.py; 100 players x 10 questions x 15 s, 20 abrupt reconnects/question, 1000 accepted answers, no unexpected disconnect, delivery p95 + clock bound <1000 ms, control API p95 <500 ms, reconnect p95 <3000 ms. Repeat with verified 30-page PDF; all pages must load. Sustained CPU <70% and RSS <60% actual allocated limits, no OOM or unexpected restart. Record harness exit and provider metrics. Keep original Poll gate unless section 2 condition fulfilled.
5. M7 20–30 real-person rehearsal on approved target, backup Host and connection recovery; isolated DB/restart exercise.
6. M8 demonstrate backup restore to separate DB, content freeze, offline presentation, rollback image/config, named operators. Prior archive listing alone is not restore proof.
7. M9 written GO/NO-GO on 11 December (target): exact image and URL, mandatory gates PASS, any accepted residual risk signed by owner, no unresolved critical blocker. If NO-GO use offline agenda/PDF or postpone digital component.

For start error HTTP 503 game_start_persistence_unavailable: retain PIN/instance and same authorized Host, stop repeated clicks, confirm DB readiness and room status. If still lobby retry once with same PIN after connectivity returns; if question is active verify state and do not start another game. Ambiguous commit can leave durable question state while memory has rolled back; if inconsistent, suspend and escalate, preserve logs, use controlled recovery per SR06 after DB available and operator approval. Do not claim automatic recovery from all start failures. No manual score changes.

## 6. Gate evidence record

| Gate | Status at document preparation | Evidence to obtain |
|---|---|---|
| M1 initial/final/next persistence | CI PASS for tested cases | residual network/physical recovery |
| M2 Quiz load harness | CI smoke PASS | full target load |
| M3 Poll isolation | integrated CI PASS | actual target + owner approval |
| M4 exact deployed artifact | NOT RUN | SHA/image/env/URL |
| M5 physical | NOT RUN | FT-R01–16 and carried criteria |
| M6 target capacity | NOT RUN | tool output and metrics |
| M7 rehearsal | NOT RUN | real 20–30 participant record |
| M8 recovery | NOT RUN | actual restore and rollback proof |
| M9 final decision | NO-GO | signed acceptance |

Record timestamp, exact candidate, environment, operator, evidence reference and decision for each row; never infer PASS. Proposed dates: Dec 9 local physical and F02; Dec 10 approved target and load; Dec 11 rehearsal, recovery and final decision. These are planning targets, not guaranteed completion or actual elapsed hours.
