# QB-AUTH-MP06-06-A05-S05 — Secure Render process sequencing

Start/reviewed: `7879997f4e062dbc53f79a677b11fc44e5aba99d`. Exact-head migration 52715883950/build 52715883954 SUCCESS. S04 four strict HTTP cases and actual Uvicorn/Nginx absent/invalid/valid/stopped readiness PASS.

## Verify-first / BUILD JUSTIFIED
Existing Render launcher starts Nginx and Uvicorn concurrently. Versioned profile now starts backend first, accepts only the S04 strict direct probe, then launches Nginx and requires strict proxy readiness. Both phases share one monotonic 60s deadline from launcher start; per-probe subprocess timeout at most 3s, no late success, child-exit or shutdown cannot satisfy gate. Config test bounded to 5s in versioned mode; original --check and legacy sequencing retained. Existing child termination/kill and signal handling retained. No Dockerfile, Nginx, dependencies, credentials, provider settings or local changes.

## Acceptance
Five deterministic tests for shared budget, late success, timeout, child exit and shutdown. Build the existing actual Render Dockerfile in isolated migration CI; attach marked V2 PG fixture through dedicated network, no owner credential in Render container, publish only loopback proxy. Invalid revision exits before proxy start with no repair. Valid prebuilt image: direct and actual proxy readiness, backend-before-proxy evidence, launch-to-ready <=60s and zero restarts, graceful shutdown, final independent ACL and cleanup. Both exact-head workflows required. Hosted timings exclude build/provision and are not Windows or provider timings.

## Boundaries
Default legacy is transitional, not production-secure. Provider health/routing and live role feasibility, fresh Compose provisioning/health ordering, physical Windows cold start, stalled real DB test and ongoing connections remain open. No claim that socket operation timeouts alone bound startup or that proxy/provider admission is continuous. F-03/F-05 remain open. Production Security Gate NO-GO.
