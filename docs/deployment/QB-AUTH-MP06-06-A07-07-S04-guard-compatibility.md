# A07-07-S04 — Version compatibility and shipped V2 admission

Start/Reviewed: 10e74a7e095251e7e569880ae6fedfff881edcb2; exact-head 53109895950 and 53109895941 SUCCESS. Physical log confirmed actual pre-grant denies, grant rollback, exact V3 ACL, three permitted operations, nine denials. [HARDEN] S03 closed for hosted CI. Build justified because the shipped V2 guard is intentionally an exact revision and subset compatibility check, not a whole-schema/ACL validator.

## Acceptance
- Only a CI-only explicit synthetic V3 validator using existing independent V3 catalog and ACL evidence, under a read-only repeatable-read transaction and actual isolated runtime login. No runtime expected-revision override or product app change.
- Existing actual V2 fixture remains accepted by shipped V2 guard and is rejected by the synthetic target guard. Exact marked V3 is accepted by synthetic validation; shipped V2 startup and lightweight readiness probe must reject V3 with exact revision reason. Real ASGI negative startup verifies no startup DML, HTTP/WS admission blocked, direct readiness 503. No synthetic product startup bypass.
- External owner applies fixed faults under checked target/transaction lock: V2 stamp on V3, missing synthetic primary key, revoked revision SELECT. Separate runtime login must reject each with the expected reason/SQLSTATE; restore only the marked fixture, then revalidate exact V3 after every fault.
- No claim that shipped V2 catches extra objects with a forged V2 stamp; its subset architecture was previously documented in A07-06. Synthetic positive compatibility is not actual V3 product startup or proxy readiness.
- SCP-06 partial; fresh synthetic staged activation, atomic integrated V2 upgrade with grant/version/lock concurrency, deliberate ACL excess negatives and review remain pending. No user machine, main, live, production schema or release change. A07-07/A07-08, F-03/F-05/F-06 remain OPEN. Production Security Gate NO-GO.

Delivery-side checks: Python syntax, workflow YAML and shell syntax, exact scope and separate owner/runtime phase ordering. Real PG16 and full build required from exact-head CI. Next: verify remaining package acceptance gaps and consolidate into the smallest remaining hosted experiment, then A07-08.
