# SR05-FIX-00 — Independent review decision register (2026-12-04)

Source: SR-05 — Bağımsız tam kapsamlı senior teknik inceleme (1380750).docx, 23 pages, Dec 4 2026. User accepted the proposed counter-decisions and eight-step remediation sequence. Exact reviewed baseline #138 13807509e42b520b12269de4e5d9aa2b1382f245; independently checked GitHub exact-head successful checks 145238704802,145238701810,145238671303. Reviewer verified source/worktree and ran local tests but lacked GitHub checks, Docker, Playwright and target access. No new runtime reproduction by implementer in FIX-00; source inspection corroborated three narrow catch sites and unbounded Excel reader/pairwise detection. Preserve reviewer evidence and its limits.

## Reported baseline evidence
Local PostgreSQL16, Python3.13, single worker, shared 2-vCPU generator/server, no cgroup. 29 backend regression modules plus catalog/game flow/restart/gameClock PASS; reported line coverage 88%, main.py 79% (previous 81%). Actual outage, lost commit acknowledgement and kill -9 after lost acknowledgement preserved accepted scores; no phantom or duplicate points observed. Pool exhaustion, DB network stall, end-game/reveal failures and import starvation reproduced. Admission 119+2 race and token rejoin passed; slot exhaustion remains. Quiz100 reported 1000/1000, 200 reconnects, p95 1573ms, delivery 17.7ms + assumed 5ms, control API 24ms, RSS144MB; Quiz+PDF 30/30 pages, reconnect1571ms. Poll100 paced 13.8/12.5ms PASS; burst 2351/531ms FAIL; concurrent Quiz/Poll 1 of 3 FAIL (vote924.6ms); Quiz200 reconnect6986ms FAIL. Local measurements not target acceptance: reviewer used 10s rolling CPU versus project 30s, provisional memory denominator and assumed clock bound. Scores as reported: technical64/security55/event55/production40/SaaS28; not completion percentages.

## Prior findings (reviewer disposition retained)
| Finding | Status | Project decision |
|---|---|---|
| SR04-01 P1 | PARTIAL | SR05-01/03/04 and real DB regression; accepted-answer durability retained; uncommitted pending crash remains distinct. |
| SR04-02 P1 | PARTIAL | Keep 120 durable cap; operational supervised lobby/new PIN contingency and exposure review; not verified capacity. |
| SR04-03 P2 | CLOSED locally | Verify target edge HTTPS headers/log privacy; no CSP/HSTS scope expansion. |
| SR04-04 P2 | DEFERRED | Broad HTTP contract migration later; no auth bypass accepted. |
| SR04-05 P2 | PARTIAL | Preserve Turkish/legacy token behavior; confusable policy later with supervised lobby. |
| SR04-06 P2 | OPEN | Assess PIN/discovery exposure before explicit risk acceptance. |
| SR04-07 P2 | DEFERRED | Error Boundary later, real-device recovery required. |
| SR04-08 P2 | CLOSED per reviewer | Graceful success exit2 only mock verified; keep diagnostics distinct. |
| SR04-09 P3 | CLOSED | Control/setup HTTP p95 scope retained. |
| SR04-10 P2 | OPEN | Operator temporary retention/deletion and minimization before event; no compliance claim. |
| SR04-11 P3 reported | OPEN, escalated via SR05-02 | Reviewer reported reachable Pillow decoder/advisories; independently verify actual installed versions/advisories and every remaining reachable input path; no speculative upgrade or blanket deferral. |
| SR04-12 P2 | PARTIAL | Compose limit/restart CI, actual target resources and restart/readiness open; root/pinning/healthcheck deferred only after exposure review. |
| SR04-13 P3 | DEFERRED | Jitter later; real recovery and capacity gates retained. |

## New findings and accepted counter-decisions
| Finding | Priority | Action / acceptance |
|---|---|---|
| SR05-01 | P1 | FIX-01: classify transient pool TimeoutError and connection failures narrowly; do not blanket-retry SQLAlchemyError, integrity/programming failures or swallow cancellation. Sanitize unexpected task failure logs; preserve durable answer semantics. Real PostgreSQL pool exhaustion regression and subsequent question progression required. |
| SR05-02 | P1 | FIX-02A/B: prefer permanent code remediation over edge-only closure. Proposed accepted starting limits 2 MiB compressed file and 500 data rows; bounded ZIP expansion, entry/column/cell workload and read-only workbook with explicit close, reject unsafe archive/image paths, same controls on preview/commit. Verify no decoder invocation, bounded actual work, no bypass via commit or alternate routes. Isolate expensive parsing/duplicate work away from event loop with bounded admission/concurrency, no unbounded queue or detached work; preserve authorization, preview binding, transaction integrity. Verify concurrent GET latency <1s and rejection of oversized/unsafe inputs. Independently validate Pillow advisory/exposure and other entry points; material reachable exposure blocks release. If not safe in time, explicitly approve and verify event-only access restrictions, not silent deferral. |
| SR05-03 | P2 mandatory | FIX-03: bounded pool/connect/query and transport wait; statement_timeout alone cannot bound silent network stalls. Verify actual driver semantics and a real network stall with GET / <6s and loop recovery, not merely configuration. Avoid retrying permanent DB errors. |
| SR05-04 | P2 mandatory code | FIX-04: end-game and reveal-leaderboard durable state first, then task cancellation/publication; verify failure rollback, ambiguous commit and retry, no lost phase notification. Runbook remains backup mitigation, not substitute for integrity. |
| SR05-05 | P2 | FIX-05: enforce Display credential requirements without breaking standalone or Program Display; verify actual token issuance/ownership and negative/positive connection tests, not mere token length as authorization proof. |
| SR05-06 | P2 | Target concurrent Quiz/Poll at least three runs; preserve intermittent FAIL and burst FAIL. Sequential event phases and controlled join/vote pacing as operator mitigation, not capacity PASS; explicit risk decision if failed. |
| SR05-07 | P2 | Critical changed-path real PostgreSQL/WebSocket regression tests within relevant sprints, including accepted/pending/retry/rejected, duplicate answers and recovery; remaining coverage improvements after event. |
| SR05-08 | P3 | Defer full confusable/Zalgo policy; supervised lobby control. |
| SR05-09 | P3 | Defer query caching/broadcast refactor and multi-pending redesign; preserve explicit retry and no false ACK. |

## Execution and release gates
FIX-00 decision register -> FIX-01 pool recovery -> FIX-02A bounded Excel safety -> FIX-02B isolated bounded processing -> FIX-03 DB timeout -> FIX-04 Host integrity -> FIX-05 Display security -> FIX-06 final freeze. Separate stacked PRs and exact-head CI before next step. Verify source and reproduce each critical fault in disposable isolated environment; mock tests supplemental only. Record actual runtime evidence separately, not inferred from CI status. No new features, broad architecture change, merge, deployment, credential changes or volume deletion authorized.

Preserve FT-01–11 and all SR04 gates. Protected physical CONDITIONAL GO after FT-01; repeat affected tests on final SHA. Target Quiz100 10x15s 20 abrupt reconnects per question with/without 30-page PDF; exact counts/scores, delivery p95 + verified clock bound <1000ms, control API <500ms, reconnect <3000ms. Poll100 paced separate join/vote p95 <500ms; concurrent >=3 runs and burst risk explicitly evaluated. CPU full active phase and max rolling30s <70% actual allocation; peak RSS <60% actual finite limit; no unexpected OOM/restart or accepted answer/vote loss. Do not use local assumed 5ms or 1GiB as target evidence. Verify backup/restore, credentials, actual target topology/edge and operator runbook (new PIN, no heavy imports during event, safe recovery, data minimization). Current SHA event/production NO-GO, SaaS NOT READY. Target 4–6 Dec remediation, 7 Dec focused independent verification, 8–9 Dec physical/target tests, 10 Dec 20–30 real participant rehearsal, 11 Dec explicit GO/NO-GO, 12 Dec 50–100 event; dates are targets, not guarantees. Unresolved P0/P1 or missing mandatory gates block release.
