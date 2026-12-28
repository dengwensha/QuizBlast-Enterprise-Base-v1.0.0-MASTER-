# QB-AUTH MP06-05 PRF-07 — Performance acceptance and open finding

Review: 2026-12-28. Reviewed delivery SHA: `c1e3703cc452e0072ef58dbf6c3d55c91c1829ef`.
Decision: PASS against established absolute CI thresholds for the tested workloads. Comparative regression acceptance: CONDITIONAL, with PRF-HTTP-01 OPEN. This does not waive the finding or close the physical or production gate. This record itself requires successful exact-head delivery CI.

## 1. Immutable comparison boundary

Reference: `222f040ea4fb98147e43277f1dcae36b7bb60d64` (legacy runtime role).
Candidate: `3651439feeda3c67e1113014f75123b8626af59b` (separated CI runtime role and startup guard).
Both provision the disposable baseline schema; common dependencies and workload harness verified. The candidate includes the inherited MP06-05 runtime change; subsequent PRF commits modify only CI tooling. The comparison is of two system configurations, not an isolated causal test of role permissions.

Same hosted runner per paired job, fresh project/DB for each run, 2 backend CPU cores / 1 GiB memory; from PRF-03, separate common generator image with 1 CPU / 512 MiB and direct local loopback API. Shared Linux kernel clock is not independent target clock evidence. CPU/RSS sampling covers the whole generator window, including setup; no per-question phase, actual target host, database CPU or independent physical resource proof. No production data, no live traffic.

## 2. Evidence register

| Gate | Run | CI result |
|---|---|---|
| PRF-02 — preflight | [51360296031](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/51360296031) | PASS |
| PRF-03 — Quiz 10×10 | [52117662909](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/52117662909) | PASS |
| PRF-04 — Quiz 100×10 | [52119331880](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/52119331880) | PASS |
| PRF-05 — Quiz 100×10, 200 abrupt reconnects | [52120771270](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/52120771270) | PASS |
| PRF-06 — Poll 100 paced | [52122612247](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/52122612247) | PASS |
| PRF-07A — AB/BA repeat | [52124247506](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/52124247506) | PASS |
| PRF-07B — operation-level AB/BA diagnostics | [52132877165](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/52132877165) | PASS |
| PRF-07C — balanced original/diagnostic crossover | [52230863626](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/52230863626) | PASS |

Most recent exact-head [Production Build Verification #1212](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/52230863600) and [Migration Foundation Security #103](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/52230863608) also PASS. Review of job 161518135678 confirms eight runs, each 1,000 answers and 200 planned abrupt reconnects, no unexpected disconnects. Totals: 8,000 answers and 1,600 reconnects for PRF-07C only.

## 3. Absolute performance and integrity gates

| Workload | Reference | Candidate |
|---|---|---|
| Quiz 10×10 control API p95 / delivery p95 | 12.1 / 2.6 ms | 13.5 / 2.7 ms |
| Quiz 100×10 control API p95 / delivery p95 | 38.7 / 9.8 ms | 42.0 / 12.2 ms |
| Quiz 100×10 plus reconnect (initial) control API / delivery / reconnect p95 | 32.9 / 11.3 / 864.4 ms | 77.1 / 11.6 / 868.5 ms |
| Poll 100 paced join / vote p95 | 21.6 / 8.6 ms | 16.8 / 9.0 ms |

Established gates: control/setup HTTP p95 <500 ms, estimated delivery p95 plus clock bound <1000 ms, reconnect p95 <3000 ms, CPU mean and rolling 30-second mean <70% of allocation where available, peak RSS <60% of finite memory limit. No unexpected disconnects or lost counted answers/votes. All measured gates passed. Poll 100/100 joins and votes, 25/25/25/25 distribution, host/display agreement, changed-vote rejection and zero unexpected 429. Poll run shorter than 30 seconds, so rolling 30-second CPU not measured. Burst and concurrent Poll are separate, not accepted here.

## 4. PRF-HTTP-01 — repeatable but intermittent control API p95 increase

PRF-05 and PRF-07A showed higher candidate HTTP p95. PRF-07B did not reproduce the elevation (19.2 vs 20.1 ms and 20.8 vs 19.3 ms). PRF-07C reproduced it in both measurement modes and both execution orders:

| Pair | Harness | Order | Reference HTTP p95 ms | Candidate HTTP p95 ms |
|---|---|---|---:|---:|
| 1 | Original | AB | 22.3 | 53.3 |
| 2 | Diagnostic | BA | 27.9 | 52.7 |
| 3 | Diagnostic | AB | 23.5 | 59.9 |
| 4 | Original | BA | 26.5 | 58.7 |

PRF-07C candidate maximum delivery p95 8.7 ms, reconnect p95 637.1 ms, mean CPU 4.51% of allocation, rolling CPU maximum 5.29%, peak RSS 121.57 MiB (11.87% of 1 GiB); reference maxima 8.6 ms, 634.1 ms, 4.46%, 5.22%, 122.20 MiB. These are per-run maxima, not aggregated quantiles.

In the two diagnostic pairs the second-slowest HTTP sample in each candidate run was start_game: 52.659 and 59.947 ms, versus reference start_game 8.978 and 8.182 ms respectively. Login in all four cases was about 283 ms and was the slowest sample. With 35 successful control/setup HTTP samples per run, nearest-rank p95 is the second-slowest observation. Reference p95 came from next_question (27.893 and 23.524 ms). Therefore the observed candidate aggregate p95 elevation in the diagnostic crossover is localized to the start_game request, not login, nor a broad WebSocket/reconnect/CPU/RSS degradation. One start_game request per run is not a statistically robust endpoint percentile. Earlier uninstrumented runs do not establish the same endpoint attribution.

The crossover makes the diagnostic harness and fixed order alone insufficient explanations. Actual cause remains unproven. The start_game handler persists the durable transition before publishing, then schedules the game loop. Existing code includes optional QB_RCA03_TELEMETRY HTTP application timing; it is not enabled by default for these runs. No evidence supports a specific DB-role, commit, scheduler, transport or broadcast explanation yet.

Finding state: OPEN, targeted investigation required before unconditional comparative/product acceptance. No optimization or privilege relaxation without measurement. Next: in isolated paired runs, collect existing Server-Timing application vs client durations and phase-specific start transition timing (auth, durable persistence/commit, scheduling and first broadcast). Separate the roles/configurations causally only in disposable tests with explicit identity verification; never use elevated runtime in production as a workaround. Reproduce after any fix, preserve data/authorization guarantees and re-run original scenarios. If the evidence is still inconclusive, retain the finding and seek explicit owner/senior review disposition, not a silent waiver.

## 5. Decision and open gates

- PRF-01 through PRF-06: scoped CI PASS. PRF-07A/B/C evidence: PASS at absolute thresholds; comparative finding PRF-HTTP-01 OPEN.
- MP06-05 engineering evidence is ready for scoped review, not unconditional closure. Physical Windows/Docker, real existing records, protected backup restore, target capacity and operator acceptance remain outstanding.
- MP06-06 production credential/role split, independent review, and Production Security Gate remain NO-GO. Do not merge to main or deploy based on this record.
- The PRF-07D report must have its own delivery CI. No runtime changes in this report.
