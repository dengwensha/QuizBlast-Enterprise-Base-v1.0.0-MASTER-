# QB-AUTH-MP06-06-A05-S02 — Secure startup and readiness integration

Start / reviewed: `5e8efafeadd742411e757998b49d6854ff350719`.
S01 exact-head migration 52690724643 and production build 52690721431 passed, including all eight injected faults twice rejected and valid restoration.

## New Build Gate — BUILD JUSTIFIED
Existing legacy import-time compatibility gate cannot enforce revision and least-privilege role; static root cannot prove application startup or current database readiness. Integrate the verified candidate with minimal change. Explicit `QB_DATABASE_SECURITY_MODE=versioned` activates it; missing mode retains the current legacy behavior pending reviewed provisioning integration. Unknown modes fail closed. Legacy must not be accepted as secure readiness. No existing deployment configuration changes.

Versioned ASGI startup runs the full V2 guard on the real application engine before recovery/backfill/catalog transaction; marks ready only after startup finishes. HTTP/WS fail closed before startup, even when lifespan is skipped. Shutdown clears admission. GET /health/ready returns fixed no-store 200/503; only versioned completed startup can return 200 after fresh read-only actual identity/revision probe. One concurrent probe per process, no cached positive status, no retry. Confirmed invalid identity/revision and non-transient DB errors latch readiness blocked until full successful startup/revalidation. Connection failures return 503. Existing root and legacy behavior retained. No new dependencies, schema or provider changes.

## CI acceptance
Both existing workflows exact-head; real marked hosted PG16 fixture with runtime identity and product ACL. Exercise actual ASGI lifespan: pre-start HTTP/WS fence, wrong revision rejects before entering recovery DB session, valid startup/readiness and API admission, concurrent probe saturation, shutdown fence, final full V2 ACL. Existing pinned product requirements installed only in physical CI for the ASGI application. No external services or user data.

## Boundaries
No global deadline, proxy/Render routing, process-level restart or outage/identity-change injection proof in this slice; no blanket post-startup traffic fence on dependency loss. Legacy path is transitional, not a secure production path. Next A05-S03: live readiness fault and recovery/latch evidence; later fresh startup/health/proxy configuration and physical Windows validation. F-03/F-05 remain open. Production Security Gate NO-GO.
