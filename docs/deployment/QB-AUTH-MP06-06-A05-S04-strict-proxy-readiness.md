# QB-AUTH-MP06-06-A05-S04 — Strict direct and proxy readiness contract

Start/reviewed: `b21fb4e3ea3610bba1e07a6c4fd5bda4b176cd6f`. Migration 52695694701 and build 52695694721 exact-head SUCCESS. Physical PG16 outage/restart, wrong revision and metadata denial latches, full revalidation and disposable cleanup PASS.

## Verify-first / BUILD JUSTIFIED
The existing local Nginx /api/ mapping forwards /api/health/ready to /health/ready; no routing edit justified. Existing root and image healthchecks measure static/process liveness, not secure readiness. Add a dependency-free loopback probe with fixed direct/proxy paths, exact 200 JSON body, application/json and no-store, no redirect or proxy, bounded body and per-operation socket timeout. CLI success only for exact ready. Outer orchestration uses timeout separately.

## Acceptance
Database-free HTTP response tests: valid direct/proxy, HTML/static, wrong body, redirect, 502/503 and missing no-store. On marked hosted V2 database, run actual versioned Uvicorn under runtime credentials and actual existing Nginx config (only loopback host/listener substituted; pinned frontend base image), no external listeners. Show static 200 cannot be ready if app absent, wrong revision rejects direct and proxy readiness without repair, valid V2 yields both ready and stopped backend yields not ready while static root remains 200. Full S08 ACL recheck and cleanup. Both exact-head workflows required.

## Boundaries
No production/legacy image healthcheck, Compose, Render launcher, provider routing or local change here. The probe is suitable for next secure startup orchestration step; per-operation timeouts are not global deadlines, and hosted evidence is not Windows physical time evidence. No active WS recovery proof. F-03/F-05 open. Production Security Gate NO-GO.
