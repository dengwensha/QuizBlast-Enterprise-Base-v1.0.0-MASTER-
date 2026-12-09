# G09-F06 — Poll release isolation

Start/reviewed HEAD: b6adfb3a8b4cfdb32841195c51cd030f75b23932. Branch: feature/G09-F06-poll-isolation.

Poll is excluded from the December 12 event profile. Set QB_POLL_ENABLED=0 (default) on the backend for Compose and hosted deployments. Invalid values fail startup; explicit 1 enables the preserved Poll routers. Existing models, data and code are retained. The public /release-features endpoint reports only the boolean. Home links and direct Poll entry routes use it and fail closed. Backend router registration is the actual enforcement; stale clients cannot access the removed routes. No auth or quota weakening.

Apply configuration only before the event, with no active sessions; changing an environment variable requires container recreation or hosted redeployment. Verify effective value via /api/release-features and actual Poll 404s; verify Quiz and Event Studio. CI explicitly enables Poll for all original regression tests and separately runs a disabled-profile HTTP acceptance. Re-enable only in the later Poll release after acceptance. No schema deletion.

The existing SR06 combined Quiz/Poll gate may be excluded only after the disabled profile is verified on the exact event target and the acceptance plan is formally revised. No capacity or physical acceptance claimed here.
