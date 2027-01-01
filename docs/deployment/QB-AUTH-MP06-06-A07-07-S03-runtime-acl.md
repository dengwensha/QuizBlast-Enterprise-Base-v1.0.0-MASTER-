# A07-07-S03 — Synthetic V3 least-privilege runtime evidence

Start/Reviewed: c0187b387bc78a47d390ec870fc321992b27b7ea; exact-head 53108176240 and 53108176283 SUCCESS. Physical log confirmed 305/305 twice after rollback, 310/310 committed, and replay rejected. [HARDEN] S02 closed for hosted CI; S03 adds only actual V3 ACL evidence.

## Scope / gates
- Same disposable PG16 database; role-specific identity checks; no production target or product migration. Existing S02 owner guard extracted with unchanged behavior for reuse.
- Runtime-only phase before grants establishes exact V3 structure/version and V2 ACLs, with no new table privileges; separate runtime login must fail SELECT and INSERT (42501).
- Owner phase under the same advisory transaction lock applies only the two pinned fixed statements. Real SQL failure (22012) after the first grant must roll back completely; retry must commit the exact V3 ACL and leave V2 rights unchanged.
- Independent runtime phase checks the full direct/effective relation, column, sequence and schema policy, database privilege and owner boundaries, and no grant options or default ACLs. SELECT, INSERT, UPDATE(probe_value) must work; UPDATE(probe_id), DELETE, TRUNCATE, ALTER/CREATE, TEMP, metadata writes and SET ROLE must fail (42501). All runtime probe mutations roll back; final empty test table and exact catalog.
- No product startup guard adaptation, no actual product 0003, no local or production deployment. A07-07/A07-08 and F-03/F-05/F-06 remain OPEN; Production Security Gate NO-GO. Next S04: version-aware validator/guard compatibility evidence without modifying product gates.

Delivery-side syntax and scope check only; real PostgreSQL and production build acceptance require both exact-head workflows.
