# SR04-FIX-00 — Full audit decision register (2026-12-04)

Source: SR-04 — Tam kapsamlı bağımsız teknik denetim (e9a90e5).docx, 25 pages, Dec 4 2026. User accepted proceeding with the proposed nine-step remediation sequence. Reviewed exact SHA e9a90e54018b190efb2411cca90992d83de26fd8, PR #129, independently rechecked GitHub successful checks 144976946343, 144976945048, 144976918989. Reviewer lacked GitHub API, Docker, Playwright and target access; CI recheck resolves only the CI visibility gap.

## Reported independent evidence (not reproduced here)
31 backend modules exit 0, line coverage 86%; local single worker PostgreSQL 16: 100 Quiz 1000 answers, 200 reconnects (100 answered), zero unexpected closures, reconnect p95 1760ms, delivery 12.8ms + reported 5ms bound, HTTP 26ms; Quiz+PDF 30/30 pages, reconnect 1746ms; graceful diagnostic FAIL ~10s; 200 Quiz FAIL 10075ms. Poll paced 100 join/vote 13/10ms, 200 13.5/12ms; burst 100/200 FAIL. RSS limit undefined, target resource acceptance NOT VERIFIED. Backup/restore 24 tables matched per reviewer; kill -9 recovery and duplicate answer/vote probes passed. DB outage and lobby overload reproduced. SR03-01/02 CLOSED; SR03-03/04, DB credential transition and 100 capacity PARTIAL; proxy/physical NOT VERIFIED. Report scores: technical 64, security 58, event readiness 52, production 38, SaaS 28 (reviewer rubric, not completion percentages).

## Decisions
| Finding | Priority | Decision / closure evidence |
|---|---|---|
| SR04-01 | P1 | FIX-01A checkpoint/game loop: reproduce transient DB outage; no silently dead task, bounded safe recovery, question reaches result after recovery or explicit recoverable failure. FIX-01B answer path: failed persistence must not create phantom accepted answer/score; atomic durable commit or explicit rejection with safe retry, socket continuity, rollback and duplicate protection. Test DB outage/recovery, commit uncertainty and restart; no blanket exception swallowing. |
| SR04-02 | P1 | FIX-02 configurable room admission cap; proposed event value 120 new unique participant slots (not capacity approval); reject overflow before mutation/fan-out, preserve authenticated existing reconnect and host/display exclusions, concurrent boundary and recovery tests. Cap alone does not prevent slot exhaustion; evaluate residual join-rate risk and supervised lobby/new PIN contingency. Kick feature deferred. |
| SR04-03 | P2 | FIX-03 preserve three existing security headers across HTML/assets/API/error responses in both nginx configurations, regression tests; no unrelated policy expansion. |
| SR04-04 | P2 | Defer broad HTTP error contract migration; preserve current frontend compatibility. |
| SR04-05 | P2 | FIX-04 bounded nickname validation, preserve Turkish characters and legitimate existing token identity; reject invisible/control characters and invalid lengths, evaluate normalization collision handling; do not promise full homoglyph protection. |
| SR04-06 | P2 | Defer broad PIN redesign and discovery rate limit only if target exposure/risk assessment permits; do not treat as closed. |
| SR04-07 | P2 | Defer Error Boundary; recovery procedure and real device tests remain required. |
| SR04-08 | P2 acceptance evidence | FIX-05 graceful diagnostic never exits zero, even when thresholds pass; abrupt acceptance exit semantics preserved and regression tested. |
| SR04-09 | P3 | FIX-05 clarify HTTP p95 represents measured host/API requests, not participant HTTP load. |
| SR04-10 | P2 commercial | Defer product retention feature; minimize event personal data, agree temporary retention/deletion procedure with operator before event; no legal compliance claim. |
| SR04-11 | P3 reported | Independently verify package versions, advisories and reachable paths before accepting deferral; material exploitable risk blocks release. No speculative dependency upgrades. |
| SR04-12 | P2 | FIX-06 explicit verified backend memory limit and restart policy for selected topology; verify recovery/readiness and effective resources. Non-root and remaining image pinning deferred only after target-specific exposure assessment. |
| SR04-13 | P3 | Defer reconnect jitter; retain capacity/recovery evidence requirement. |

## Execution sequence and gates
FIX-00 decision register -> FIX-01A checkpoint -> FIX-01B answer integrity -> FIX-02 lobby -> FIX-03 headers -> FIX-04 nickname -> FIX-05 harness -> FIX-06 operations -> FIX-07 freeze. Separate stacked PRs, exact-head CI before next step. Verify actual source and reproduce faults before modifying; preserve prior tests. No new features or broad architecture refactor. Source report recommends 150 as example; 120 is project proposal accepted for planning, not proven throughput. Revisit if legitimate admission/reconnect tests or target measurement require it.

Reviewer executive summary physical CONDITIONAL GO vs final section GO: retain protected CONDITIONAL GO and FT-01 prerequisites; physical tests may run on protected candidate, repeat affected tests on final SHA. Current live and general production NO-GO, SaaS NOT READY. Preserve all FT-01–11, actual target 100 Quiz+PDF and paced Poll, clock and resource limits, proxy/edge security, backup/restore, database credential migration or isolated volume, real device checks, Dec 10 rehearsal and Dec 11 explicit final decision. No merge, deploy, credentials changes or volume deletion authorized. Dec 12 target 50–100. Longer-term backlog January–March separate. Reported estimates are not delivery guarantees.
