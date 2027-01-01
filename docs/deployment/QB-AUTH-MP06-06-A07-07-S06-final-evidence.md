# A07-07-S06 — Synthetic V3 proxy readiness and final evidence register

Start/Reviewed: 3fc874e720efbcd66ef800207bca5066a6125e39; exact-head 53114588982 and 53114589045 SUCCESS. Physical log confirmed both installations, four integrated rollback faults, lock timeout, drift rejections, NOLOGIN activation and real row locks on both targets. [HARDEN] S05 closed for hosted scope.

## Final bounded test
A distinct test-only Starlette/Uvicorn fixture with fixed V3 validator, only a readiness endpoint, restricted runtime credentials, loopback and no product startup bypass. Reuse existing real Nginx API proxy unchanged except existing runner-local addresses. Exact V3 ready directly and through proxy; incorrect revision and invalid role prevent startup. Actual key/metadata fault during service lifetime must return strict 503 JSON/no-store on both paths, latch until restart, then recover after owner restore and full validation. This is synthetic positive compatibility, not a V3 product application or remediation of A07-01/A07-02/A07-06. Actual V2 product positive and V3 rejection evidence remains S04/A05-S04. Probe grant escalation and multi-column UPDATE without expanding permissions. Actual Render and Compose runtime files/env checked for absence of synthetic migration tools and owner credentials.

## SCP evidence register (review candidate; S06 CI required)
| ID | Evidence |
|---|---|
| SCP-01 | S01 pinned exact chain, immutable V1/V2, independent delta and artifact tamper/missing rejection. S02/S05 actual pinned Alembic copies. |
| SCP-02 | S01 independent predicted inventory 297/305/310 and drift cases; S02/S05 real 310/310, old profile rejects target; S04 missing PK/index and S05 changed column actual rejection. |
| SCP-03 | S05 distinct fresh and seeded V2 targets, stage NOLOGIN, exact catalog/ACL/metadata, old rows/sequences/rights preserved. |
| SCP-04 | S02/S03 faults, S05 integrated rollback after DDL/version/grant/pre-commit, real competing lock timeout, replay denial, no downgrade. |
| SCP-05 | S03 actual independent runtime positive/negative and all ACLs, S05 staged actual login, row lock, excess/missing/grant-option; S06 additional table-wide UPDATE and grant escalation. |
| SCP-06 | S04 real shipped V2 accept/reject and synthetic guard fault checks; S06 synthetic actual Uvicorn/Nginx, invalid role/startup/readiness/latch/restart; V2 product path unchanged. |
| SCP-07 | S01 product chain only V1/V2; normal env disabled in existing CI; S06 actual runtime image exclusion and no owner credentials; both exact-head workflows required. |

No new product migration, live or main changes. A07-07 remains OPEN until exact-head CI and final bounded review (including evidence limitations); A07-08 developer setup remains OPEN independently. F-03/F-05/F-06 OPEN; Production Security Gate NO-GO. Next: A07-07 review and A07-08 existing developer provisioning path, no product feature bleed.
