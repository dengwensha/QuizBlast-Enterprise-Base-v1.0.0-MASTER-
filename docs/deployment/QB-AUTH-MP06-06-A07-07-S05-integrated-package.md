# A07-07-S05 — Integrated synthetic package on separate PG16

Start/Reviewed: 15ee43465e7721e307d64862adc86d6238a09399; exact-head 53112443503 and 53112443534 SUCCESS. Physical log confirmed actual V2 control, shipped startup/probe/ASGI V3 rejection, synthetic V3 positive and all three negative fault/restore cases. [HARDEN] S04 hosted scope closed.

## Acceptance scope
- Entirely separate loopback-only disposable PostgreSQL container, two marked databases, fresh random credentials/marker and staged NOLOGIN runtime. Original product and synthetic fixtures unaffected. Cleanup on success/failure.
- Fresh pinned V1/V2/V3 chain, independent 297/305/310 structure plus exact V2/V3 grants and stamp in one transaction. Post-grant pre-commit SQLSTATE 22012 must restore empty schema, original database ACL and NOLOGIN. Successful install replay rejected. No product revision changes.
- Seeded V2 with independently verified ACL and quiesced runtime. Read-only preflight ends before lock; lock-first write transaction rechecks identity, source and snapshot. Actual concurrent lock timeout 55P03 and source replay refusal. DDL, version, first grant and pre-commit SQLSTATE 22012 each restore exact V2 catalog, rows, sequences, owners, ACL and version. Final atomic transition to V3 retains all prior evidence.
- Real extra DELETE, missing UPDATE, grant option and changed column deviations rejected by independent validator; transaction rollback restores V3. Before activation both target logins denied; owner/catalog/staged role checks before test-only LOGIN; actual independent runtime accepts both final targets, INSERT/SELECT/UPDATE(value)/row lock and rolls back test DML. Existing S03 denial matrix remains intact.
- No generic executor, no local/live/main/product deployment. Temporary role activation is hosted CI only; production A07-04 remains open. S05 does not establish synthetic positive product/proxy readiness or restore/operational acceptance. SCP-06/07 final review and any remaining acceptance evidence require explicit reconciliation. A07-07/A07-08 and F-03/F-05/F-06 OPEN; Production Security Gate NO-GO.

Delivery-side verification: static Python and workflow YAML/shell/scope only; both exact-head hosted workflows required for acceptance. Next: reconcile SCP evidence and developer setup (A07-08) without adding unnecessary product mechanisms.
