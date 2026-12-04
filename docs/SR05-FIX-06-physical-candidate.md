# SR05-FIX-06 — Physical verification candidate (2026-12-05)

Scope: documentation-only freeze candidate. User directed completion of the two remaining planned sprints before physical tests. Reviewed SR05 baseline #138 13807509e42b520b12269de4e5d9aa2b1382f245; candidate parent #145 39cabe3a9fec900ad479d3b8618d5802deeae978. GitHub compare verified 21 commits ahead, zero behind, 12 changed files before this document. No merge, production deployment, credential changes or operator volume changes authorized. Review the exact head of this PR after CI.

## Exact-head CI evidence
| PR | SHA | Successful checks | Additional cancelled check |
|---|---|---|---|
|139|fe05aac278cc6cffbeee38f17df4defecf49404c|145291533603,145291528530,145291490880|145299171484|
|140|adca278436ecd02dd9600b9fe7b1fbe3c85c68e7|145305538105,145305537252,145299766237|145318399345|
|141|ffe0ff2d1f81d2a69ebb8e04e9ac9a4a7320c9eb|145318863370,145318862370,145318749698|145327648624|
|142|d8dabd79562a625ba14c13ad8a3b82bbfdc0ce3b|145328074207,145328073934,145327980995|145345632456|
|143|834984bfb15851b1c083971b7f295ae185a194d2|145346216893,145346098037,145346097669|145356112891|
|144|2854dcc2246e4db2ced12f1dde0793692f379a9e|145356535553,145356524559,145356523781|145402807088|
|145|39cabe3a9fec900ad479d3b8618d5802deeae978|145403550491,145403549975,145403441294|None observed|

21 successful exact-head checks across seven PRs, six additional cancelled checks not counted as successes. Status verified by GitHub API, not independent re-execution or full job-log audit. This document requires its own exact-head CI.

## Findings register — do not confuse sprint acceptance with finding closure
| Finding | Current disposition | Remaining evidence/decision |
|---|---|---|
|SR04-01|PARTIAL|Real network failure, ambiguous commit and accepted-answer recovery on final candidate; pending intent process-local.|
|SR04-02|PARTIAL|120 durable identities, target admission/rejoin and slot exhaustion control.|
|SR04-03|CLOSED locally per SR05|Public edge headers and log privacy still target gate.|
|SR04-04|DEFERRED OPEN|Legacy HTTP contracts; no authorization bypass accepted.|
|SR04-05|PARTIAL|Nickname controls and Turkish compatibility; confusables remain.|
|SR04-06|OPEN|PIN exposure and rate-limit risk decision.|
|SR04-07|DEFERRED OPEN|Error Boundary, real-device recovery.|
|SR04-08|CLOSED per SR05|Graceful diagnostic success exit2 mock only; no capacity claim.|
|SR04-09|CLOSED|HTTP control/setup JSON API metric scope.|
|SR04-10|OPEN|Retention/minimization and operator deletion policy.|
|SR04-11|OPEN, escalated|Independently verify actual advisories, installed dependencies and reachable decoders; no unsupported claims of vulnerability closure.|
|SR04-12|PARTIAL|Effective target limits, backup/restore, crash recovery, readiness and residual hardening.|
|SR04-13|DEFERRED OPEN|Reconnect jitter, target acceptance.|
|SR05-01 P1|PARTIAL, code/CI PASS|Real constrained PostgreSQL pool regression added; full contention and actual WebSocket progression/score evidence required.|
|SR05-02 P1|PARTIAL, code/CI PASS|Shared 2MiB/500 physical data rows, 32 columns, bounded archive/text, read-only, embedded content rejection; one import worker slot per process. Verify multipart ingress before endpoint, decoder not reached, actual HTTP <1s during 500-row import and 4000-row rejection, actual Quiz/Poll continuity, dependency exposure. CPU/GIL and DB remain shared; no hard latency guarantee.|
|SR05-03 P2 mandatory|PARTIAL, code/CI PASS|Pool2s/connect5s/statement5s, TCP options; actual silent ACKing proxy stall can still block synchronous event loop. Reproduce 20s stall, GET / <6s and question recovery. If failed, further code remediation mandatory before live.|
|SR05-04 P2|PARTIAL, code/CI PASS|End/reveal persist before cancel/broadcast, pending intent replay; actual network ACK loss, WebSocket notification and restart; intent not durable before commit. Check replay after automatic completion and competing transitions.|
|SR05-05 P2|PARTIAL, code/CI PASS|Owner-only room HMAC capability or owner JWT, current Program key. PIN alone rejected. Test real projector, guest and owner F5, wrong key/foreign owner/other room key, actual Program Display; key valid for instance without separate rotation/revocation, authorized holder can replace projection. No secret in participant QR/URL/logs; require trusted HTTPS/WSS at hosted target.|
|SR05-06 P2|OPEN|Poll burst FAIL and concurrent 1/3 FAIL retained; target paced and concurrent >=3, explicit risk/operational separation.|
|SR05-07 P2|PARTIAL|Critical regressions added; real WS answer statuses and fault paths, coverage gaps remain.|
|SR05-08 P3|DEFERRED OPEN|Confusables/Zalgo, supervised lobby.|
|SR05-09 P3|DEFERRED OPEN|Repeated reads and one pending slot, avoid speculative refactor. |

All 22 records retained. User's goal is eventual closure of all findings; deferred is not closed. No new comparable independent scores. Prior SR05 scores 64/55/55/40/28 are review baseline only. Eight-sprint development sequence ends on exact-head CI; remaining remediation may require new micro-sprints.

## Physical test order (FT-01–11)
FT-01A read-only Git status, current head, Docker server/containers/volumes/project list. FT-01B select protected isolated Compose/target topology, verify clean worktree and exact candidate, disposable data or approved proven backup/restore before touching existing DB; establish explicit credential plan, no destructive commands. Verify image identity, actual memory/CPU allocation, DB/Redis no published ports, backend loopback, frontend access from second device, explicit Poll quota200/60s, clocks and log privacy. No automatic operator mutation.
FT-02 home/auth/mobile; FT-03 Host lobby/QR/PIN/share, no host counted; FT-04 Quiz 10/15/30s, accepted/retry/pending/rejected, score and result; FT-05 actual projector/fullscreen/fit/ESC, guest key and owner path, wrong key and unauthorized slot claim, F5 and final podium; FT-06 Event Studio multi-step quiz, actual PDF/PPTX, Program Display/remote/reports; FT-07 Admin/manual/Excel valid templates and bounds, no decoder invocation, concurrent import rejection and live GET latency; FT-08 single Poll join/vote/close and counts, duplicate vote protection; FT-09 F5 and five phones, pause/resume, real DB pool/network/ambiguous commit, end/reveal and restart integrity, room capacity; FT-10 target smoke then capacity/clock/resources/backup/restore, Quiz/Poll/PDF; FT-11 Dec10 rehearsal 20–30 real participants.

Retain FT-01–11 from SR02-FIX-05, SR03-FIX-04 and SR04-FIX-07 and operational evidence from SR03-FIX-03. Test final exact candidate, repeat affected tests after any code change. Quiz100 10x15s with 20 abrupt reconnects per question, with/without 30-page PDF; 1000 answers, 200 reconnects, exact scores/counts, no unexpected socket errors. Delivery p95 + independently verified clock bound <1000ms, control/setup API <500ms, reconnect <3000ms. Poll100 paced join/vote each <500ms, exact counts, no unexpected 429; assess burst/concurrent >=3 runs separately. Active phase CPU mean and maximum rolling30s <70% allocation, peak process RSS <60% actual finite memory budget, no OOM/unplanned restart or accepted answer/vote loss. 200 stress previously FAIL, not event capacity. Do not claim local results as target acceptance.

## Decisions
Code/CI candidate pending this PR's checks. Protected physical CONDITIONAL GO only after FT-01. Target/event/production NO-GO, SaaS NOT READY. No new physical, load, network-fault, dependency-audit or rehearsal evidence collected by this sprint. Focused independent verification on final SHA before event authorization, including all new P1/P2 changes and known remaining hazards. Dec10 rehearsal target, Dec11 explicit GO/NO-GO, Dec12 event 50–100; dates not guarantees. Unresolved material P0/P1, mandatory test failure, reachable critical dependency exposure or missing release gate block live use. Do not waive these solely to meet date.
