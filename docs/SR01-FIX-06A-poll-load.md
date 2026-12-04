# SR01-FIX-06A — Poll load harness

Adapted from the reviewer archive sr01-kanit.zip (poll_load.py). No local server startup or fixed Linux paths. Use only a dedicated staging deployment and disposable database, with a pre-created test owner. Never use production data. The explicit confirmation is an operator assertion, not automated proof of isolation.

Set QB_PERF_EMAIL and QB_PERF_PASSWORD in the shell without logging their values. Run from repository root:
`python tools/perf/poll_load.py --base-url http://localhost:5173/api --participants 100 --isolated-test-confirmed`
For remote staging use its HTTPS API base. Configure the event quota 200/60 before the run. The script creates a synthetic poll and closes its session; test records remain in the disposable database. No automatic database deletion. Single load generator exercises same-source traffic, but actual observed IP must be verified in target proxy configuration. Collect CPU/RSS and network metrics separately. SR02-FIX-02 supersedes the combined latency metric: separate join and vote nearest-rank p95 exclude login/setup/results/cleanup; both must be strictly below 500 ms. No target measurement claimed. Quiz, reconnect, PDF concurrency and operational probes remain separate follow-up work.

## SR02-FIX-02 — Paced versus burst
Default mode remains burst. For the approved event scenario use:
`python tools/perf/poll_load.py --base-url http://localhost:5173/api --participants 100 --mode paced --join-window 10 --vote-window 2 --isolated-test-confirmed`

Run burst separately with `--mode burst`; retain threshold failures as FAIL. Dispatch is evenly scheduled across [0, window); timing includes request/response parsing, not setup. Report observed phase status counts, latency, dispatch span and maximum schedule lag; paced runs with lag above 100 ms fail generator validity. This 100 ms tolerance is an engineering choice, not a reviewer-specified threshold. Receipt session, option, unique vote IDs and accepted timestamp are checked; host/display counts, distribution and changed-vote rejection remain mandatory. Transport errors fail closed without exposing credentials. Actual staging load and capacity are unverified until executed.

## SR03-FIX-02 — Login diagnostics
The login phase emits sanitized HTTP status separately from join/vote timing. A login 429 exits nonzero before creating a Poll or starting either load phase; it is an authentication prerequisite failure, not a Poll capacity observation. Wait at least 60 seconds between runs (or the configured auth rate-limit window, whichever is longer), including failed runs. Do not weaken or reset production auth limits. Other login errors also fail closed; no raw URL, credentials, tokens or response body are printed. Successful login does not establish load acceptance.
