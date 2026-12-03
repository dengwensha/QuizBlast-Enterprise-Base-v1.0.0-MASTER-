# SR01-FIX-06B — Quiz load harness

Standalone Host, anonymous players and standalone Display, not Event Program Display. Run only on an explicitly isolated staging service/database with a pre-created owner, Python 3.11+ and the repository-pinned websockets dependency. Set QB_PERF_EMAIL and QB_PERF_PASSWORD securely. Synchronize load generator and server UTC clocks before measuring; the confirmation flag is not automated proof. Server message timestamp to client receive is an estimated delivery latency, includes clock error and client scheduling. The harness creates synthetic quiz/room records, does not delete DB data, and attempts to end an incomplete active game.

`python tools/perf/quiz_load.py --origin http://localhost:5173 --players 100 --questions 10 --seconds 10 --isolated-test-confirmed --clocks-synchronized`

For remote staging use HTTPS. Use 200 only as a separate bounded stress test after 100 passes. All players send one correct answer per question; all clients must observe exact result counts and final transition. HTTP p95 includes setup/controls. CPU/RSS/DB metrics must be collected separately. No claim of capacity until executed and measured. Reconnect, Program Display and concurrent PDF scenarios remain open. No production code changes.
