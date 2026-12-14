# QB-12DEC — SR06-FIX05 event operations and recovery runbook

Date: 2026-12-08. Event: 2026-12-12. Target 50–100 participants; rehearsal 20–30.
Status: procedure prepared; physical, target capacity, deployment and operator rehearsal gates OPEN. NO-GO.
This document supersedes conflicting September configuration descriptions in docs/RELEASE_READINESS.md only for this candidate. It does not authorize deployment.

## Post-event deployment hold (SR02-07)

- Keep `feature/G11-FIX03-targeted-answer-ranking` out of REL-05 deletion until the Render branch change and live SHA are verified.
- Do not use **Deploy latest commit** on `quizblast-enterprise-temp`. The configured branch points to `2c8014f`, while the verified live deployment runs `4495d8a`. Keep automatic deployment off.
- Handle any change to the Render branch in a separate maintenance window. Record the live commit before and after the change.
- [Operational tracking](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/issues/6)

## 1. Traceability and freeze

- First physical candidate: 9b3d6a60a3a9070c9ee74486370d8fc4d9da5ffa.
- SR06 reviewed candidate: 4d16f28f9ccbb42b6035430824be6e748d72efee.
- FIX01: 43173411a5cc8bff2dac3e90d652224afe2b7321.
- FIX02: 7104c203f270872f9984d5923da5a5273445108d.
- FIX03/A and FIX04 reviewed runtime: 2b9e31b92b03e5c70a05f9fbac896b626c1f049b.
- Integrated CI: https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/48041356825 (success).
- FIX05 is documentation only. Record its actual closing SHA and CI run externally after commit; verify exact deployed SHA and image digest before acceptance. No floating branch deployment, automatic redeploy, or in-event secret rotation.
- One backend process/replica only; Redis does not synchronize live rooms. Record previous approved image/configuration and rollback owner. Keep test and live data separate.

## 2. Configuration and readiness (M4/M5)

Local test: C:\projects\quizblast\QuizBlast_EVENT50_Test, Compose project quizblast-sr05-test.
Verify clean git status, fetch candidate branch and verify exact SHA before checkout/build. Do not delete volumes or override local changes. Preserve existing database password and SECRET_KEY through approved secret handling; never print or commit them.

Local PowerShell checks (run from candidate repository):
```powershell
git status --short --branch
git rev-parse HEAD
docker compose -p quizblast-sr05-test ps
docker compose -p quizblast-sr05-test images
Invoke-RestMethod http://localhost:8001/
Invoke-RestMethod http://localhost:5173/api/
docker compose -p quizblast-sr05-test exec -T backend python -c "import os; print({k:os.getenv(k,'') for k in ('POLL_JOIN_WINDOW_SECONDS','POLL_JOIN_MAX_NEW_IDENTITIES','QUIZ_ROOM_MAX_PLAYERS','QB_PUBLISH_INITIAL_CONTENT')})"
```

Event profile: POLL_JOIN_WINDOW_SECONDS=60, POLL_JOIN_MAX_NEW_IDENTITIES=200, QUIZ_ROOM_MAX_PLAYERS=120; do not globally relax auth limits. Poll quota per observed IP and session; verify trusted proxy behavior with the actual shared network. Configure before starting/recreating backend in isolated staging, not during event. Compose passes those values from environment; a restart alone does not apply changed container environment. Four public Poll DB operations per process; pool 5+10, timeout 2s, statement timeout 5s unchanged. Backend 1 GiB provisional budget, target CPU at least 1 vCPU subject to load results; PostgreSQL separate. Local PPTX 768 MiB isolated container. Inspect actual effective limits and restarts, not merely YAML.

Local backend port 8001 loopback, frontend 5173 LAN. Verify current LAN IPv4, phone and TV same reachable network, exact QR origin, no firewall disabling. Public service requires HTTPS/WSS, correct CORS origin, private DB, trusted proxy, no exposed secrets. Verify public Poll client address handling separately; Compose and Render topology differ. Render Dockerfile.render builds frontend/backend in one container, no PPTX converter/socket provisioned: pre-convert decks to PDF and verify page counts/aspect ratios; if PPTX is mandatory, target with verified converter required. Render plan, DNS, HTTPS, database and capacity remain unselected/unverified. No live mutation authorized by this runbook.

## 3. Backup and restore (M8)

Before publication, deployment or destructive rehearsal: identify database and owner, confirm no active Quiz/Poll/Event; obtain approved encrypted backup location outside repo, restricted access, timestamp, checksum and retention. Local example uses PostgreSQL container filesystem to avoid Windows PowerShell binary redirection corruption:
```powershell
docker compose -p quizblast-sr05-test exec -T postgres pg_dump -U quizblast -d quizblast -Fc -f /tmp/qb-pre-event.dump
if ($LASTEXITCODE -ne 0) { throw 'Backup failed' }
docker compose -p quizblast-sr05-test exec -T postgres pg_restore -l /tmp/qb-pre-event.dump
if ($LASTEXITCODE -ne 0) { throw 'Backup archive invalid' }
# Set $backupPath to approved restricted destination outside Git repository first.
docker compose -p quizblast-sr05-test cp postgres:/tmp/qb-pre-event.dump $backupPath
if ($LASTEXITCODE -ne 0) { throw 'Backup copy failed' }
Get-FileHash -Algorithm SHA256 -LiteralPath $backupPath
```
Remove temporary container copy after verified secure transfer and according to approved policy. Archive listing is not restore proof. Restore only into a new isolated disposable DB (never overwrite active DB): provision separate PostgreSQL/database and credentials, pg_restore --exit-on-error --no-owner --no-privileges into empty DB, compare row counts/catalog/reports, run login and gameplay smoke against isolated copy. Record elapsed time, checksum, recovery point, owner and PASS/FAIL; protect credentials and participant data. For managed PostgreSQL use provider-approved backup/export and separate restore instance. Verify privileges, extensions and database version. No production restore command until explicit approval.

## 4. Content and presentation freeze

See QB-CONTENT-DEPLOY-02-english.md. Dry-run validate both collections; backup first; only with no active games and explicit approval publish missing approved collections. publish-v1 = four general sets / 24 questions, publish-education-v1 = two English sets / 20 questions. Same variable, separate operations; no overwrite. Prefer explicit controlled transaction in existing local Compose backend (Compose does not forward startup flag):
```powershell
@'
from app import main as m
from app.services.content_seed import load_initial_sets, validate_initial_sets, EDUCATION_FILE, validate_education_sets
print(validate_initial_sets(load_initial_sets()))
print(validate_education_sets(load_initial_sets(EDUCATION_FILE)))
'@ | docker compose -p quizblast-sr05-test exec -T backend python -
```
Publication only after approval, in separate invocation:
```powershell
@'
from app import main as m
from app.services.content_deploy import publish_if_requested
with m.db_session() as db:
    for flag in ("publish-v1", "publish-education-v1"):
        print(flag, publish_if_requested(db,m.Quiz,m.Question,m.PublishedQuizSet,flag=flag))
    db.commit()
'@ | docker compose -p quizblast-sr05-test exec -T backend python -
```
Stop on inconsistent/partial catalog; no deletion or force. Verify six baseline sets / 44 questions (other user content may exist), education grade 3/5 filters, preview and test game. Startup flag unset after publication; confirm actual effective environment before event. If provider requires temporary startup flag, publish separately and remove flag with controlled redeploy before rehearsal. Never restart during active event except controlled recovery. Prepare local copies of PDFs and event agenda; verify display and remote page advance.

## 5. Incident decision tree (M1/M8)

Operator and backup Host device named before rehearsal. Keep same authorized Host account, no shared participant token/secret; Display uses correct instance-scoped credentials.

- Participant disconnected: reconnect same browser/invite/identity; verify question, timer, accepted answer and score. Never create new identity just to fix a reconnect.
- Host device/network failure: pause if possible; reconnect same Host account or backup device, find own open room; verify roster, question, time and scores before resume. Host absence can pause active question; confirm state before issuing command.
- Display issue: reopen authorized event/room Display, verify active step and timer, reapply browser fullscreen manually after reload; fit preference same tab. Do not restart backend for display-only fault.
- Poll overload: allow bounded same-key retry; after retry exhaustion refresh same browser, do not clear storage. Check quota and health. Open Poll QR before voting; do not overlap live Quiz questions and Poll. Do not weaken security limits to resolve an incident.
- Final or next-question returns 503 host_transition_pending: do not close room, start another game or repeatedly click. Preserve PIN/instance and time. Existing pending transition is retried by loop; check DB/service health and wait for recovered state, then same expected-index operation if needed. Verify game_over on all roles and exactly one report. If pending state cannot recover, escalate to operator; preserve logs/backup, use controlled single backend restart only after DB available and operator approval. Rejoin same Host and inspect durable state: leaderboard -> retry next once; completed -> inspect report and refresh clients, do not replay game. If inconsistent/missing report stop and preserve evidence, do not manually fabricate results. This is a contingency, not a substitute for FIX01. Test DB lock and lost commit acknowledgment on isolated environment; actual TCP proxy test remains open.
- DB unavailable: do not repeatedly restart or rotate secrets. Restore connectivity first. Silent TCP-acknowledging stall can block ~20s (SR06-05 residual risk). If service cannot recover, suspend digital event, use offline agenda/backup PDF; no new games until accepted answers and state checked.
- Backend restart recovery: staging-only rehearsal with active test room, record accepted answers/score and time, restart single backend, reconnect all roles, verify same identity/state, resume explicitly. No volume deletion.
- Rollback: stop new games and suspend active event; preserve current DB backup and evidence. Use previous independently accepted immutable image + matching config only after approval, never downgrade active timer semantics (3s difference possible). Older code ignores standalone quiz_reports; retain table/data, do not drop. If database restore required, use reviewed isolated restore evidence and explicit approval; explain potential loss since backup. Verify HTTPS/WSS, login, room/report access and smoke before reopening.

## 6. Acceptance record (M5–M9)

Record exact candidate SHA, image digest, target URL/environment, UTC/local time, operator, evidence reference, PASS/FAIL/NOT RUN for every gate. No blank counts as PASS. Existing historical FT numbering differs from SR06 report: use labels as well as IDs (FT-09 Poll Studio, FT-10 connection recovery in original physical checklist; SR06 labels DB/restart FT-09 and capacity FT-10). Keep physical Poll and reconnect tests plus separate capacity/restart gates; do not omit any.

- M1: FIX01 CI passed real PostgreSQL lock and app-level lost-ack injection; independent TCP ack-loss and physical final/recovery retest open.
- M2: FIX02 real 5×2 smoke 10/10, 4/4 abrupt reconnects; final integrated CI confirms.
- M3: FIX03 100/100 joins and votes, p95 259.2/324.5 ms, no failed requests in isolated CI, same-key retry browser test PASS. Target environment still open.
- M4: runtime SHA above CI PASS; documentation closing SHA and actual image mapping require verification.
- M5: combined physical retest FT-B01,05,06,07,08,09,10,11,12,13,14,15,16; also recheck B02/B03. TV QR 3–5m with three phones, standalone question counter, three-second preparation then full timer, report access/history/F5 and owner boundary, Event QR from prior session, quiz/PDF/quiz fullscreen and fit, 16:9 and 4:3, Poll link/vote/F5/close and recovery. Include all remaining original FT checklist items. Record each PASS/FAIL separately.
- M6: isolated target load with repository tools/perf/quiz_load.py and poll_load.py; separate generator and measured synchronized clock bound. Quiz 100×10×15s, 20 abrupt reconnects/question, 1000 answers, no unexpected disconnect, delivery p95 + clock bound <1000ms, control API <500ms, reconnect <3000ms. Repeat with 30-page PDF and verify all pages. Poll 100 paced and burst, 100 joins/votes, 0 5xx/429, join/vote p95 <500ms; combined Quiz100+Poll100 three PASS runs. Sustained CPU <70% and RSS <60% of actual limits, no OOM/restart. Record provider metrics and tool exit/results. Do not load test live attendee data. Prior isolated tests do not satisfy target gate.
- M7: 20–30 real attendees rehearsal, backup Host device, connection recovery, controlled DB/restart test in isolated environment; record evidence.
- M8: operator demonstrates runbook, verified backup restore, content flag unset, emergency offline PDF, rollback plan.
- M9: written 11 December GO/NO-GO, exact image and URL, no open critical blockers, all mandatory evidence. No deployment from this document.

Residual SR06-03 question preview fairness; SR06-04 publication flag risk controlled by procedure; SR06-05 silent DB stall; SR06-06 JWT lifetime/logout; SR06-07 minor client/report consistency. Keep open/deferred with owner risk approval; not silently closed. No new feature scope. After event preserve necessary reports securely before 15-day expiry, agree retention/privacy and backup disposal; do not assume CSV/PDF export exists.

## 7. Operator evidence template

| Gate | Candidate/image | Environment | Timestamp | Evidence | Operator | Decision |
|---|---|---|---|---|---|---|
| M4 exact artifact | | | | | | NOT RUN |
| M5 physical | | | | | | NOT RUN |
| M6 target capacity | | | | | | NOT RUN |
| M7 rehearsal | | | | | | NOT RUN |
| M8 restore/recovery | | | | | | NOT RUN |
| M9 final decision | | | | | | NO-GO |

Do not deploy, merge, alter secrets, delete volumes, or publish content merely because the runbook was committed.
