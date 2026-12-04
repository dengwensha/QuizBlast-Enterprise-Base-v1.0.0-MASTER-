# SR04-FIX-05 — Quiz acceptance harness contract (2026-12-04)

Addresses SR04-08 and SR04-09. Applies to tools/perf/quiz_load.py and supersedes the ambiguous exit/HTTP interpretation in SR01-FIX-06B/C and SR03-FIX-04. No product runtime changes; no target load execution in this PR.

| Exit code | Meaning |
|---|---|
| 0 | Abrupt-mode scenario completed and all harness checks passed; independent target resource, clock and other gates still required. |
| 1 | Runtime scenario failed, including threshold failure in either mode. |
| 2 | Graceful-mode diagnostic completed within thresholds, NOT an acceptance PASS. Argument parsing errors also use 2; distinguish using the diagnostic-only output and invocation record. |

Retain the same thresholds for both modes; do not treat graceful failure as success. Record mode, exit code, sanitized output and exact commit. Abrupt reconnect acceptance additionally requires the planned nonzero reconnect count, not a zero-reconnect smoke. The new CI unit test exercises the actual main() exit contract with an injected runner; it does not execute the network scenario.

HTTP p95 (legacy field http_p95_ms) measures only successful control/setup JSON API calls through request(): login, optional event creation, quiz/question creation, room creation/instance, start, next, reveal and final transition. Report http_sample_count and http_scope=control_setup_json_api_only. It is not a participant HTTP p95; WebSocket delivery/reconnect, PDF upload and page preview are separate. The existing <500ms control API threshold, delivery p95 + verified clock bound <1000ms, reconnect p95 <3000ms and all integrity gates are unchanged. PDF upload and preview remain separately checked.

SR04-FIX-02 default Quiz room admission limit is 120. The 100-player target remains within that bound. A 200-player stress scenario requires explicitly approved isolated staging configuration with a sufficient admission limit; never raise the event limit for a stress test. No 200-player capacity approval. Previous burst/200 failures remain recorded. No merge, deployment or actual load acceptance.
