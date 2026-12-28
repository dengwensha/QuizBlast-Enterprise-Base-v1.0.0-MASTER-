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

## 6. PRF-08A–D: bounded follow-up and final engineering disposition (2026-12-28)

Reviewed immutable delivery: `a5048a3f23ac56eb6099f22d1965f7b4a916a15e` (PRF-08D). Same reference/candidate source SHAs and disposable hosted comparison boundary in section 1. PRF-08A uses existing opt-in telemetry; PRF-08B–D patch only temporary CI checkouts, not the tracked product source or production environment. The probes are diagnostic, so they do not establish a statistically robust endpoint percentile or eliminate instrumentation effects. The source/configuration comparison is not a controlled role-only experiment.

| Gate | Exact reviewed SHA | Performance CI evidence | Result |
|---|---|---|---|
| PRF-08A — application boundary | `d1cbdd4787395aaf6280872bf110c149bc42584f` | [52238295803](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/52238295803) | PASS |
| PRF-08B — six start phases | `1838c80b5bc6e2ee074aa7dfbf55a00d607b459c` | [52240394438](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/52240394438) | PASS |
| PRF-08C — five persistence phases | `eeb659fa9e349533ed9c718ad616bfb7f214f5db` | [52243911541](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/52243911541) | PASS |
| PRF-08D — commit boundary | `a5048a3f23ac56eb6099f22d1965f7b4a916a15e` | [52249339431](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/52249339431) | PASS |

PRF-08D exact-head [Production Build Verification](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/52249339346) and [Migration Foundation Security](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/52249339358) also succeeded. PRF-08A–D comprised 4+4+8+8=24 runs, each 100 players x 10 questions, 1,000 answers counted and 200 planned abrupt reconnects, with zero unexpected disconnects: 24,000 counted answers and 4,800 planned reconnects across both variants. All established absolute thresholds passed. This is additional evidence, not independent target/physical acceptance.

- PRF-08A: both orders showed about 46 ms extra application time in start_game; transport/residual durations remained similar.
- PRF-08B: AB persistence 3.707 vs 45.247 ms; BA 3.722 vs 4.350 ms. Elevated application time was localized to the durable persistence phase when reproduced.
- PRF-08C: commit (including ORM flush) 2.708 vs 77.754 ms in pair 1, and 2.138 vs 2.469, 2.471 vs 2.353, 2.326 vs 2.531 ms in the remaining pairs. The intermittent elevation was localized to Session.commit in the elevated run; no cause within it was demonstrated.
- PRF-08D: no recurrence of the start_game elevation in any of the four paired runs. Flush/driver probes observed normal timings. This is not proof of a fix; no product optimization was made.

PRF-08D start timing in ms, reference / candidate:

| Pair | Client start_game | Session.commit | ORM flush | DBAPI/Dialect commit |
|---|---:|---:|---:|---:|
| 1 (AB) | 8.035 / 8.050 | 2.793 / 2.830 | 2.125 / 2.149 | 0.252 / 0.258 |
| 2 (BA) | 7.277 / 7.794 | 2.725 / 3.191 | 2.063 / 2.520 | 0.223 / 0.260 |
| 3 (AB) | 7.929 / 8.029 | 2.793 / 2.860 | 2.104 / 2.180 | 0.285 / 0.254 |
| 4 (BA) | 7.754 / 8.009 | 2.713 / 2.843 | 2.057 / 2.157 | 0.260 / 0.274 |

No basis to attribute the previous elevated commit to ORM flush, DBAPI commit, disk/WAL, lock wait, infrastructure, or database role. The driver probe measures the dialect call (not isolated server/disk time).

PRF-08D control API p95 (reference / candidate): 22.9/22.7, 23.0/41.5, 22.5/169.5, 23.3/47.3 ms. Job 161576698066 operation records show the candidate p95 samples for pairs 2–4 are next_question (41.537 ms), reveal_leaderboard (169.498 ms; application 166.75 ms), and add_question (47.277 ms), respectively; not start_game. All within the established 500 ms gate. Maximum delivery p95 was 288.4 ms reference and 23.3 ms candidate; maximum reconnect p95 1371.2 ms reference and 877.6 ms candidate; max rolling CPU 4.77%/4.64%, peak RSS 11.95%/11.87% of limit. Reference and candidate both met the absolute thresholds. These are per-run maxima, not pooled quantiles. The other endpoint elevations and reference delivery outlier are retained as observations under PRF-HTTP-01 / related timing variability, not evidence of a shared cause.

### Decision

- Absolute CI performance acceptance: PASS for tested isolated workloads.
- Comparative regression acceptance: CONDITIONAL. PRF-HTTP-01 remains OPEN; root cause unproven, not fixed, not waived. Owner agreed in the conversation to stop routine diagnostic expansion after PRF-08D unless a critical new finding requires it, and to proceed to independent review. That approval is a workflow decision, not acceptance of the open technical risk or authorization to deploy.
- Planned performance diagnostic work: complete. Reopen targeted investigation if an absolute gate fails, integrity/security degrades, or senior reviewer finds a blocking regression. No additional diagnosis or tuning by default.
- MP06-05 independent review and physical/operator acceptance: HOLD. Production Security Gate: NO-GO.

## 7. MP06-05 independent Senior Review brief

Review request, not a completed independent review. Review immutable **product candidate** `3651439feeda3c67e1113014f75123b8626af59b` against `222f040ea4fb98147e43277f1dcae36b7bb60d64`; separately review diagnostic delivery `a5048a3f23ac56eb6099f22d1965f7b4a916a15e` against the candidate. The product delta includes runtime startup guard, restricted CI role/provisioning, compatibility and restore tests/tools, and documentation (15 changed paths). The PRF delta from the candidate comprises only `.github/workflows/auth-perf-preflight.yml` and this performance acceptance document at the reviewed SHA; diagnostic edits are never part of a deployed product. Read [LDC-08 acceptance](QB-AUTH-MP06-05-LDC-08-acceptance.md) and [local database runbook](QB-AUTH-MP06-05-LDC-07-local-database-runbook.md) as companion records.

Review tasks:
1. Verify fail-closed startup schema/identity guard, no application runtime DDL, and privilege boundary in isolated role tests. Distinguish CI role separation from actual permanent production/standard Compose credential separation.
2. Verify compatibility and rollback/restore evidence and test quality, including negative authorization tests and synthetic vs actual records. No live data, credentials, or protected backups in CI.
3. Verify PRF evidence, absolute gates, workload/CPU/memory boundaries, paired-order methodology and limitations. Evaluate whether open PRF-HTTP-01 and other endpoint variability are blocking or conditionally acceptable. Provide rationale, responsible owner, measurable follow-up/monitoring and reopening criteria if proposing risk acceptance.
4. Define physical/operator test checklist and prerequisites: Windows installation on authorized isolated target, real existing records with approved protection, restore to separate target with integrity checks, target capacity and operator acceptance. No source overwrite or live deployment.
5. Issue PASS / CONDITIONAL PASS / FAIL scoped to the reviewed commit, classify mandatory/blocking versus non-blocking findings and explicitly state whether MP06-05 and MP06-06 can progress. Do not equate engineering CI with product or production approval.

This PRF-08E update is documentation only; its own exact-head delivery CI and remote verification are required. No merge, deployment, permanent runtime role change, or local operator action is authorized.
