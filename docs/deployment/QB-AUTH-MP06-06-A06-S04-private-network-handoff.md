# QB-AUTH-MP06-06-A06-S04 — Verified fresh private network handoff
Start/reviewed: `e4bd071220699fc891c407725b7f28ad5ef3862b`. Both exact-head workflows 52739078679/52739078665 PASS. Actual socket activation and negative login/write proof PASS.

## BUILD JUSTIFIED
The isolated init container has network none and command-level listen_addresses empty. Do not weaken bootstrap or re-run initdb. Explicit hosted mode consumes the same fresh lifecycle and rotated secret once; stop and remove only the original verified container by full ID (never remove volumes), prove same allocation fingerprints and zero consumers, create internal bridge and stopped replacement from same immutable PG image with the two volumes and a reviewed read-only HBA. Direct postgres entrypoint as postgres bypasses initialization; no published ports. Verify stopped policy before start, same system identifier, owner/marker/revision and HBA after. TCP HBA grants only quizblast_local/qb_local_runtime via SCRAM; other identities/DBs explicitly rejected, admin remains socket-only. No admin or migrator credential in TCP worker.

## Acceptance
Actual same-invocation hosted V2 fresh lifecycle, private network and real runtime TCP guard + exact ACL, negative admin/migrator/other DB TCP tests, sole volume consumers and network endpoints after probe auto-removal. Original V1/V2/socket-only modes unchanged; both exact-head workflows required. On failure quarantine disposable runner resources, no replay or automated repair.

## Boundary
This is a CI transport proof, not local operator support, full application Compose integration, provider configuration or physical validation. Next step real full app startup on this verified target and integrated service chain. No user PC/live/legacy changes. F-03/F-05 open; Production Security Gate NO-GO.
