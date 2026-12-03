# SR01-FIX-06A — Poll load harness

Adapted from the reviewer archive sr01-kanit.zip (poll_load.py). No local server startup or fixed Linux paths. Use only a dedicated staging deployment and disposable database, with a pre-created test owner. Never use production data. The explicit confirmation is an operator assertion, not automated proof of isolation.

Set QB_PERF_EMAIL and QB_PERF_PASSWORD in the shell without logging their values. Run from repository root:
`python tools/perf/poll_load.py --base-url http://localhost:5173/api --participants 100 --isolated-test-confirmed`
For remote staging use its HTTPS API base. Configure the event quota 200/60 before the run. The script creates a synthetic poll and closes its session; test records remain in the disposable database. No automatic database deletion. Single load generator exercises same-source traffic, but actual observed IP must be verified in target proxy configuration. Collect CPU/RSS and network metrics separately. HTTP p95 includes setup, joins, votes and result queries (nearest rank); no target measurement claimed. Quiz, reconnect, PDF concurrency and operational probes remain separate follow-up work.
