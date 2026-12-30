# QB-AUTH-MP06-06-A06-S05 — Full fresh runtime application chain
Start/reviewed: `a54cba6e41982fb6c17ac2845f070ea4fada7678`; exact-head migration 52754033495 and production build 52754033525 SUCCESS, actual private TCP V2 and HBA negative cases verified.

## BUILD JUSTIFIED
Combine the previous fresh controller and secure Compose runtime fixture without enabling legacy replacement or operator deployment. Same invocation consumes rotated runtime secret, runs existing TCP guard and exact ACL before application. Add a hosted-only overlay for Redis/PPTX with existing resource/socket restrictions; use inspected prebuilt CI image IDs, no DB creation, no additional DB or socket volume consumer, backend-only access to internal DB network. No backend/Redis/PG ports published, loopback frontend only. Existing legacy Compose untouched. Health dependency remains backend strict, frontend static health disabled and strict external proxy probe. Redis/PPTX are separately checked; no new global readiness semantics.

## Acceptance
Actual four-service Compose chain on the same fresh V2 PG, strict direct/proxy readiness <=60s from prebuilt Compose start, zero restart count, real Redis PING and PPTX socket presence. Through real HTTP proxy, register/login a synthetic user, create quiz and write question through row lock, create/read poll, create/update event. Stop only inspected service IDs, verify DB network sole endpoint and data/socket consumer preserved, admin system/revision unchanged. Existing CI separately runs full legacy regression; no new product feature. Both exact-head workflows required.

## Boundaries
PPTX conversion payload, full active-game/poll and event workflow on this fresh role, fresh install total time & physical Windows remain unverified; no operator installer, live or local change. Prebuilt service timing excludes bootstrap/build. F-03/F-05 remain open; Production Security Gate NO-GO.
