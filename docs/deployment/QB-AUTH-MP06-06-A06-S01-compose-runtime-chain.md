# QB-AUTH-MP06-06-A06-S01 — Isolated Compose runtime service chain

Start/reviewed: `51d9a0e1ebbd34037889fdcfda9678d42f709d72`. S05 exact-head migration 52727626169/build 52727626616 SUCCESS. Actual Render image invalid startup rejected, valid prebuilt launch-to-proxy 2340 ms, zero restarts.

## Verify-first / BUILD JUSTIFIED
Legacy docker-compose.yml still provisions the legacy owner/volume and starts frontend with simple dependency order. The separate hosted CI-only docker-compose.secure-ci.yml creates neither PostgreSQL nor volumes. It attaches only backend to an externally allocated private network with an already independently validated marked V2 DB. Versioned runtime only; actual backend strict readiness healthcheck; frontend starts only after healthy backend, static image healthcheck disabled and external strict proxy verification. No published backend port, no migration/owner credential or DB network in frontend, no automatic restart or setup. Existing product Dockerfiles and legacy Compose unchanged.

## Acceptance
Resolve and validate actual Compose configuration without emitting secrets; build real backend/frontend images. On marked hosted PG16 target, wrong revision causes actual failed backend startup and no frontend start or restart; verify fault unchanged. Correct revision: Compose waits for backend health before frontend, direct strict health and external proxy strict readiness, <=60s prebuilt start-to-ready and zero restart delta. Remove only CI project/network, recheck exact V2 ACL and source/archive invariants. Both exact-head workflows required.

## Boundary and next step
This is a runtime-chain CI fixture, not a user installer: no PG creation or Compose postgres health/start ownership, no Redis/PPTX/full stack, no Windows or provider deployment. Fresh secure bootstrap must still join the verified fresh-target allocation, admin/role setup, V2 migration and ACL controller with the runtime network handoff without adopting an existing volume, then test full Compose dependencies and fresh/physical cold-start. F-01/F-07 not closed; F-03/F-05 remain open. Production Security Gate NO-GO.
