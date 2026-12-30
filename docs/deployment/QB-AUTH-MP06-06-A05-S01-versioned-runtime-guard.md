# QB-AUTH-MP06-06-A05-S01 — Versioned runtime guard candidate

Start / reviewed: `cb0eaf3ce190e1eb1672b4a04967f55d5a5f025b` (A04-S08). Migration run 52688437854 and build run 52688437918 passed. Disposable PG16 evidence: 305/305 V2, exact runtime ACL, four allowed lock operations and 13 forbidden/invalid probes.

## Scope
Expose a separate V2 check using the existing read-only repeatable-read compatibility transaction, bounded connection retries and sanitized failures. Require the URL identity to match the active database/session/current user, restricted LOGIN role without inherited membership or ownership, restricted database/schema permissions, read-only migration metadata, exact single approved revision and four narrow lock-column permissions, defaults and validated check constraints. No automatic repair or migration. The legacy entrypoint and main startup invocation remain unchanged; no dependencies, schema, product deployment or local changes.

## New Build Gate
Run the existing legacy regression suite and the actual new entrypoint against the S08 marked hosted PG16 fixture. Accept valid V2 before and after faults; reject old, empty, multiple revisions, metadata column UPDATE, missing lock UPDATE, missing lock constraint, PUBLIC metadata schema access and elevated role twice. Owner fault state verified before restoration; full S08 ACL rerun after. CI credentials remain synthetic and masked. Exact-head CI and job evidence required before closure.

## Limitations / next gate
This is a startup candidate, not full drift or product ACL validation (S08 remains independent); complete structural and ACL evidence remain in the V2 validator. URL identity is relative to authorized configuration, not proof of real provider provisioning. No actual app startup/readiness integration, aggregate deadline, end-to-end proxy or outage recovery proof here. A05-S02 to address application admission separately. F-03/F-05 and physical verification remain open. Production Security Gate: NO-GO.
