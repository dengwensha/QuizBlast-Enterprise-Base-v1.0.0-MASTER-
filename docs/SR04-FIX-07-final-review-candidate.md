# SR04-FIX-07 — Frozen SR-05 review candidate (2026-12-04)

Status: development freeze candidate, pending exact-head CI of this documentation-only PR. Protected physical CONDITIONAL GO subject to FT-01; event/production NO-GO; SaaS NOT READY. No merge, deployment, operator changes or volume deletion authorized.

## Traceability
SR-04 baseline #129 e9a90e54018b190efb2411cca90992d83de26fd8. GitHub comparison to #137 verified 29 commits ahead, zero behind, 17 changed files. This PR adds only this document. Review its exact head after CI; any later change requires new evidence.

| PR | Exact SHA | Successful check IDs | Additional cancelled check |
|---|---|---|---|
|130|f65b7575f6b1c2cb45b17c28d85e1da669432b33|145014926389,145014926192,145014896475|145128977027|
|131|eb0cd63ce58368143479a4cd345942be6f56f253|145129407879,145129407400,145129405785|145141182157|
|132|90881e8e2e27a510e7f63e7a25f5ff68eada09dc|145147879360,145147879293,145147822937|145166190752|
|133|d8a40aea1ad1277726db58edb4edebe30edbef85|145166664175,145166662645,145166529724|145178653488|
|134|2dd66499522e7edc01dee41164d87520ec829506|145179108831,145179052329,145179049135|145185816859|
|135|c8492936509cbdc4ff77908917639769967e2a80|145186432754,145186432440,145186340484|145208398047|
|136|4f0a7ccd8752385d2ee65c85a0a0b37351637999|145208990840,145208864827,145208864395|145226473256|
|137|b8990f10007c86e7a76c42bd5efef7a267dc7cd2|145226976860,145226879940,145226870525|None observed|

All eight PRs open; three successful exact-head checks each (two build-and-test, one browser). Additional cancelled runs explicitly retained, not counted as successes. Prior #132 failure was on superseded SHA; final SHA passed. No claim that all tests were independently repeated.

## Findings disposition before independent review
| Finding | Status | Required evidence or decision |
|---|---|---|
|SR04-01 P1|Code/CI PASS; PARTIAL|Real PostgreSQL outage during checkpoint and answer; ambiguous commit, duplicate/retry, socket continuity, restart and result. Unconfirmed pending answer is process-local and may be lost before commit on crash; never imply durable ACK before commit.|
|SR04-02 P1|Code/CI PASS; PARTIAL|120 durable identity cap; real concurrent admissions, token rejoin, host/display, no mutation on overflow. Slot exhaustion remains possible; supervised lobby/new PIN contingency and exposure decision.|
|SR04-03 P2|Code/CI PASS; PARTIAL|Actual local/remote/Render proxy test scope versus public edge headers and error/log privacy.|
|SR04-04 P2|DEFERRED OPEN|Legacy HTTP error contracts; confirm no authorization bypass.|
|SR04-05 P2|Code/CI PASS; PARTIAL|New names 1–24 code points, controls/invisible subset, NFKC collision only, Turkish names and token legacy rejoin. Full confusable defense not claimed.|
|SR04-06 P2|OPEN risk decision|PIN entropy/discovery exposure and rate limits; assess target before deferral.|
|SR04-07 P2|DEFERRED OPEN|Error Boundary; real-device recovery.|
|SR04-08 P2|Code/CI PASS|Abrupt successful exit 0; runtime failure 1; successful graceful diagnostic 2 (argument errors also 2); independently verify actual behavior.|
|SR04-09 P3|Documented/CI PASS|HTTP p95 control/setup JSON API only; count and scope, not participant HTTP.|
|SR04-10 P2|OPEN operational decision|Temporary event retention/deletion and data minimization; no legal compliance claim.|
|SR04-11 P3|OPEN|Independently validate actual dependency advisories, installed versions, reachable paths and exploitability; material exposure blocks release.|
|SR04-12 P2|Code/CI PASS; PARTIAL|Compose provisional 1 GiB and unless-stopped; actual target limits, OOM/restart, backup/recovery. Healthcheck, root, pinning and hosted semantics open.|
|SR04-13 P3|DEFERRED OPEN|Reconnect jitter; target recovery acceptance required.|

## SR-05 independent review instruction
User requested a new full independent review after all nine micro-sprints. Reviewer must be read-only with respect to repository and production, use disposable isolated data, independently verify exact candidate SHA and CI, compare against #129 and examine full system, not only diff. Reproduce prior failures and regression scenarios; identify evidence as reproduced, source-only, or NOT VERIFIED. No fabricated evidence or broad feature requests. Review actual application architecture, authorization/tenant boundaries, frontend, Quiz, Event, Poll, file import/rendering, dependency/SBOM/advisories, DB, network/log privacy, infrastructure, recovery and capacity. Explicitly scrutinize pending-answer crash/ambiguous-commit semantics, host transitions and reconnect races, durable admission cap and normalized-name collisions. Review whether CI probes actually execute and whether coverage claims reflect real assertions. Check historical SR04 scores using same rubric (technical 64, security 58, event 52, production 38, SaaS 28); report comparable scores with calculation, limitations and evidence, not assumed improvement.

Independently reproduce protected smoke, then 100 players / 10 questions / 15s / 20 abort reconnects each question (1000 answers, 200 reconnects, 100 answered), with and without 30-page PDF, exact score/count continuity, no unexpected socket errors. Delivery p95 + verified clock bound <1000ms, control API p95 <500ms, reconnect p95 <3000ms. Poll100 paced join/vote separate p95 <500ms, correct counts, no unexpected 429; assess realistic burst and concurrent Quiz/Poll. Preserve previous burst/200 FAIL; 200 stress only separately approved isolated cap configuration, not event limit. Require effective resource limits, peak RSS <60%, sustained CPU <70%, no OOM/unplanned restart, independent clocks. Test actual DB interruptions and process crash/restore, backup/restore, credentials, edge headers/log privacy. Report findings P0–P3, reproduction evidence, file/line, affected scope, recommended minimal remedy, closure criteria, and separate code/CI, physical, event, production and SaaS decisions. Do not claim target acceptance from CI or local measurements.

## Physical/release gates
Retain FT-01–11 from SR02-FIX-05 and SR03-FIX-04, and SR03-FIX-03 operational evidence. FT-01 protected isolated volume or approved backup/restore/migration; actual credentials, port isolation, explicit Poll quota 200/60, exact image, target resources, no destructive commands. FT-02–09 UI/device/projector, Host/Admin, Event decks/remote/reports, single Poll, F5/reconnect, DB outage/answer consistency, lobby cap, nickname and restart. FT-10 target capacity including PDF and paced Poll, burst/concurrent risk, clock, resources and recovery. FT-11 20–30 real participants Dec 10. Review first; safe isolated physical tests may run in parallel only after setup gates, repeat affected tests on any changed SHA. Dec 11 explicit GO/NO-GO; Dec 12 event 50–100. All current target physical/load evidence NOT RUN for this candidate. Target topology and release integration remain unselected/unapproved. No new features. Material exploitable dependencies or unresolved P0/P1 block event release; other risks require explicit justified acceptance.
