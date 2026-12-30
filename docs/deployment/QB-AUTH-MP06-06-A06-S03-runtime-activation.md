# QB-AUTH-MP06-06-A06-S03 — Fresh runtime ACL staging and socket activation

Start/reviewed: `f4133f9b138df4afd6b6183889ae191fd406f636`. Exact-head migration 52735164504 and build 52735164663 SUCCESS. Actual fresh-target atomic V1/V2 305/305, rollback/replay and runtime NOLOGIN PASS.

## Verify-first / BUILD JUSTIFIED
Explicit new hosted lifecycle mode retains fresh-target/installer isolation. Use immutable S08 grant artifact (SHA256 checked, two fixed synthetic identifier substitutions only), then independently check full V2 structure/metadata, direct/effective table/column/sequence/database/schema ACL for the named runtime while still NOLOGIN. S08 catalog check factored without changing its identity guard or expected policy. Controlled fault rolls back grants/marker, then stage once and verify committed ACL. No runtime credential in migrator worker.

Only after the verified same-lifecycle binding and staged marker, admin uses fixed socket-only transaction: match PG16 system ID, owner, revision, marker, role restrictions; rotate a fresh synthetic runtime secret and enable LOGIN atomically with the runtime-ready marker. Authenticate real runtime over same Unix socket, prove wrong credential and metadata write rejected and revision remains unchanged. No secret returned or logged. Fresh fixture stays network none, no external listener; no reuse or auto-repair on failure. Failure after activation commit quarantines the networkless fixture (not cross-transaction atomic).

## Acceptance
Actual additional fresh hosted fixture via existing verified lifecycle, 305/305, exact ACL (25 tables,153 columns,36 update columns,5 sequences), rollback before activation, runtime login and negative probes, binding/system unchanged, replay refused. Existing legacy and V2 disabled-runtime modes retained. Both exact-head workflows required.

## Boundaries
No operator installer, TCP enablement, runtime credential handoff to a service, full application DML/regression on this fresh role, or live deployment. Next: guarded network/credential handoff from same controller and fresh full service-chain proof. F-01/F-02/F-04/F-07 not closed; F-03/F-05 open. Production Security Gate NO-GO.
