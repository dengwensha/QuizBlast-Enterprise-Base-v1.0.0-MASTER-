# SR01-FIX-00 — Verify First and decision register (2026-12-03)

User accepted continuation of the reasoned SR-01 plan. Review candidate: 425abb26fbd45b5cb19bdbd9b46999679fdfefc0 (PR #107); exact-head three checks independently observed successful. Review report: SR-01 — UI-NEXT Hybrid Enterprise senior incelemesi (425abb2).docx. Evidence: sr01-kanit.zip, SHA256 8ac4866c173ee31d6ddadbd0b3c3116a5d755ffeb61b08b8dc45e32b3ddfe0d5; CRC clean, 13 files, six Python AST parses successful. No scripts executed; no independent load reproduction. Reviewer reports 31 backend modules and 100/200-player local tests passed; target-host capacity not established. Evidence scripts require isolated data, portable paths and remote-target adaptation; retain original archive separately.

## Decision register
| Finding | Decision | Exit gate |
|---|---|---|
| SR01-01 P0 conditional | Accept; confirmed Compose publishes 5432,6379,8001 without loopback binding. | FIX-01 isolate internal ports; safe existing DB credential migration, no volume deletion; verify from another device and app flow before shared-network test. |
| SR01-02 P1 | Accept; main.py default 30/60s, route scopes new identities by IP/session. | FIX-02 explicit event setting 200, keep bounded limiter; 100 same-IP joins and votes, no 429, verify limit still enforced. |
| SR01-03 P1 | Accept; current NGINX configs and Uvicorn launchers lack F07 log suppression. | FIX-03 four reviewed config patches; FIX-04 mandatory CI probe; verify raw synthetic capabilities absent from all target log layers before external exposure. Edge logs unresolved; no assumption that disabling app logs suffices. |
| SR01-04 P1 | Accept measurement requirement, no speculative architecture rewrite. | Target 100 users, p95 delivery <1s, HTTP p95 <500ms, all intended valid answers/votes counted, zero unexpected disconnects/429, sustained CPU <70%, RSS <60% of limit; define precise timing and test isolation. |
| SR01-05 P1 | Conditional accept operational mitigation. | Every real deck accepted and all pages verified; split/compress if needed; retain resource limits. |
| SR01-06 P2 | Accept conditional PDF-only policy if Render selected; verify target. | Actual decks checked before rehearsal. |
| SR01-07 P2 | Reverify actual computed foreground/background; white inner text surfaces may already mitigate parts. | Projector and contrast checks; minimal CSS if needed. |
| SR01-08 P2 | Accept controlled release candidate; do not merge stacked chain blindly. | Exact release SHA/image and CI; explicit integration/deploy approval. |
| SR01-09 P2 | Accept physical evidence requirement; defer broad CSS refactor. | Real-device screenshots, no clipping, keyboard and projector checks. |
| SR01-10 P2 | Accept as operational release gate. | Backup/restore, readiness and restart/rollback rehearsal on selected topology. |
| SR01-11 P3 | Do not impose blanket 15s limit yet; verify reliable duration contract. | Minimal fix only if safe; test 10/15/30s and reconnect; otherwise explicit operational restriction. |
| SR01-12 P3 | Conditional deferral of broad hardening, not a blanket waiver. | HTTPS required; verify actual edge headers and credential handling; unresolved material security risk blocks release. |

## Scope and ordering
FIX-01 ports, FIX-02 quota, FIX-03 F07 configuration, FIX-04 security CI probe, FIX-05 contrast/timer verification, FIX-06 portable load test harness, FIX-07 release/environment selection. Exact-head CI gate per microstep. No Survey expansion, no new feature, no merge/deploy. Physical testing on protected isolated network only after port and quota gates; log protection before shared/external test. Target host selection remains open. Prior visual candidate is not production approved. Conditional physical acceptance; production NO-GO until security, physical, capacity and recovery evidence plus independent SR-02. Schedule is a target, not acceptance evidence.

## Limitations
Source inspection confirms Compose exposure, default join limit and missing explicit log suppression; live port reachability, NAT/proxy behavior, actual log content, patch equivalence/application, real-device contrast, and all performance tests remain unverified here. Reviewer findings are attributed, not independently reproduced. No raw credentials or evidence test data committed. This documentation-only PR records decisions, does not close findings.
