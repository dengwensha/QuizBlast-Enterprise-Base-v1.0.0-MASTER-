# QB-AUTH-MP06-06-A05-S03 — Observed readiness fault admission and recovery

Start/reviewed: `10ed40e3b55e13892ab1f5437dc14539efd6457b`. Exact-head migration 52693112198 and production build 52693112199 passed, including actual ASGI wrong-version rejection, valid startup and final 305/305 V2 ACL.

## Verify-first / BUILD JUSTIFIED
S02 blocked pre-start traffic but allowed new direct HTTP and WS after a known failed readiness probe; static root could return 200. Restrict new versioned-profile traffic after a probe has observed a dependency failure; readiness requests remain available for transient recovery. No per-request DB query, no cached success in readiness, no behavior change to legacy. A saturated probe returns 503 without changing admission state. Confirmed revision/metadata rejection latches readiness and admission blocked until full startup revalidation. PostgreSQL administrative shutdown/crash SQLSTATEs 57P01/57P02 are transient for the probe, not startup guard changes.

## Acceptance
The real ASGI application remains running under its runtime credential while the outer hosted CI shell stops/restarts the marked disposable PostgreSQL container. Verify actual stopped state, identical port and fixture marker after recovery, 503/no-store, HTTP and new WS admission closed, then 200 after genuine fresh probe. Owner changes revision and revokes metadata SELECT in separate phases; prove fault persists until owner restoration, and restored faults do not clear latch until full successful ASGI startup. Verify final independent V2 ACL and source/archive invariants. Phase handshakes carry no credentials; runtime has no owner password; outer timeout and cleanup. Both exact-head workflows must pass.

## Boundaries
This verifies new request admission *after observed readiness failure*, not continuous pre-detection fencing, in-flight HTTP/WS interruption, arbitrary server replacement identity, proxy/provider health routing, aggregate cold-start deadline, Windows physical or live deployment. A same-configured identity/revision recovery is tested on the same marked database only. Independent full ACL validation remains required; no role/DDL repairs by application. F-03/F-05 open. Production Security Gate NO-GO.
