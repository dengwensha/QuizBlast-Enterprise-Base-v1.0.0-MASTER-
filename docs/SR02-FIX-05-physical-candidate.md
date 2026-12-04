# SR02-FIX-05 — Protected physical acceptance candidate (2026-12-04)

Status: CONDITIONAL / NOT YET ACCEPTED. Production NO-GO. Exact code baseline fb8803e1a50bd8087f72eeaa64fde8b9cc14fde0 (PR #123), independently observed checks 144852341011, 144852340964, 144852316419 all success. Password rotation/rollback CI fixture passed; operator database not migrated. This document-only branch freezes the code candidate, not main or a deployed image. Record the eventual exact checked-out head and image digests before testing. No merge or deployment authorized.

## Prerequisites / FT-01
- Protected isolated Compose environment, disposable test data preferred; if retaining existing data follow SR02-FIX-04-db-credentials.md with verified backup/restore, authorized credential change, explicit old-password rejection over container network, preserved volume identity, rollback rehearsal. Never delete operator volumes. No secrets in evidence.
- Record target, OS, CPU allocation, RAM limit, Docker/project identity, commit, image IDs/digests, timestamp, actual port bindings and second-device access: frontend reachable, database and Redis not published, backend loopback only. Use restricted network, not public staging. Explicit POLL_JOIN_MAX_NEW_IDENTITIES=200 and 60s window for event scenario; verify actual trusted client IP and no spoof bypass.
- Recheck applicable CI at exact candidate head, audit harness and run small isolated smoke before load. CI alone does not exercise load scripts. Record actual target telemetry separately.

## Collective UI and physical matrix
Each row starts NOT RUN; record device/browser, exact SHA/image, expected vs actual, PASS/FAIL, sanitized screenshot/log and defect ID. No partial or assumed acceptance.
| ID | Scope | Required observations |
|---|---|---|
| FT-02 | Home/auth/mobile | Light approved design, navigation, anonymous entry, login/register, mobile sizing, keyboard/focus |
| FT-03 | Host/lobby/player | Create room, PIN/QR/link, multiple phones, joining names, invalid PIN, no unauthorized host control |
| FT-04 | Live quiz | 10/15/30s durations, synchronized Host/Player/Display, answer count, timing, reveal, next, duplicate action guards |
| FT-05 | Display/final | Projector readability, fit/fullscreen/ESC, result and podium accuracy, no clipping, final rankings |
| FT-06 | Event Studio | Program steps, multiple quizzes, existing breaks, PDF/PPTX only where topology supports them, manual/timed slides, remote scope, reports and actual deck page visual verification |
| FT-07 | Admin/Quiz/Excel | Existing create/edit/manual question flow, import preview/validation/commit, invalid file handling, no regression |
| FT-08 | Poll | Single-question host, anonymous join, vote once, receipt, display parity, close, F5; no unfinished Survey expansion |
| FT-09 | Recovery | Host/Player/Display F5, pause/resume, five real phones reconnect, answered state, backend restart, data continuity |
| FT-10 | Load and recovery | Smoke, 100-player Quiz and concurrent PDF, Poll paced and burst, 200 stress separately, telemetry, backup/restore and rollback |
| FT-11 | Real rehearsal | 20–30 participants, operator runbook, actual projector/network, timing, issue record and final decision |

## Performance acceptance / FT-10
Use protected isolated staging only. Set test credentials via environment (never print). Verify clock offset bound independently before Quiz runs. Example commands (replace angle-bracket placeholders; no secrets):
- Poll: python tools/perf/poll_load.py --base-url http://localhost:5173/api --participants 100 --mode paced --join-window 10 --vote-window 2 --isolated-test-confirmed
- Poll burst: same with --mode burst and without window flags. Preserve failure evidence. Record 200 stress separately; not approved capacity.
- Quiz: python tools/perf/quiz_load.py --origin http://localhost:5173 --players 100 --questions 10 --seconds 15 --reconnect-players 20 --isolated-test-confirmed --clocks-synchronized --clock-error-ms <measured-bound>
- Concurrent PDF: separate Quiz run with approved non-sensitive fixture --pdf <path> --pdf-pages <count>; verify actual deck render and correlated overlap telemetry.
- Start with small populations; scale only after smoke passes. Quiz 1000/1000 answers, 200 planned reconnects, 100 already-answered reconnects, zero unexpected disconnects, identity/score continuity, delivery p95 plus clock uncertainty <1s, HTTP p95 <500ms, reconnect p95 <3s, sustained CPU <70%, RSS <60% limit. Poll phase p95 <500ms each, exact receipts/counts/distribution, zero unexpected 429. Do not relabel burst latency failure as PASS. Target evidence not yet collected.

## Final GO / NO-GO
Require chosen target topology, controlled integration and immutable image identity; applicable TLS/headers, actual edge/provider log privacy for valid and error-path capabilities, trusted IP boundary (two independent networks if Render), protected DB credentials and restore/restart/rollback, verified capacity, actual deck rendering, physical UI acceptance and rehearsal. Nginx crit filtering reduces routine diagnostics; external logs still open. If 100-player acceptance fails investigate approved minimal remediation; no speculative engine rewrite. 200-player stress failure remains recorded without claiming that capacity. No production GO until explicit final approval. All operator/runtime items currently OPEN or NOT RUN.

## Target calendar (not acceptance evidence)
Dec 4–5 protected setup and collective physical acceptance if prerequisites met; Dec 6–8 target capacity/recovery; Dec 9 contingency; Dec 10 rehearsal with 20–30; Dec 11 freeze/GO decision; Dec 12 event for 50–100. Target selection and actual deployment require separate approval. Product feature freeze remains in force.
