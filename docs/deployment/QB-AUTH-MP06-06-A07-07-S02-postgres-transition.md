# A07-07-S02 — Isolated PG16 V2 to synthetic V3 transition

Start/Reviewed: 6a4fa0a10574b36fc89f98989d92f1730654d94c; exact-head 53106401774 and 53106401719 SUCCESS (three jobs). [HARDEN] Build justified: S01 proved static package consistency but never executed its DDL on PostgreSQL.

## Scope and acceptance
- Existing hosted physical workflow provisions one additional marked disposable database. No product DB or existing fixture is mutated by the new test. The established CI-only endpoint, role, PG16, catalog and owner checks precede DDL and are repeated under the advisory transaction lock.
- Build exact pinned V1 (297), V2 (305), seed synthetic records in the existing product fixture pattern and apply pinned predecessor grants, substituting only two explicit database identifiers. No V3 grants yet. All preexisting rows, sequences, owner/ACL inventory, database and schema ACLs, default ACLs and version metadata columns are compared.
- Run pinned V2 -> synthetic V3 in a single transaction; real catalog validation expects 310 matches and rejects V3 under the V2 contract. The sole new table and primary-key index must be owned by the migrator with no explicit grants.
- Inject PostgreSQL SQLSTATE 22012 immediately after DDL and after the new version is written; each failure must restore V2, its structure and its complete snapshot in a separate read-only transaction. Successful commit must retain V3; replay must reject the source revision before DDL.
- Scope excludes the V3 privilege delta, runtime guard, fresh product integration, real-data backup/restore, production execution, and developer setup. A07-07/A07-08 remain OPEN. F-03/F-05/F-06 remain OPEN. Production Security Gate NO-GO.

Delivery-side verification: static Python and workflow checks; actual PG16, complete regression and production build evidence required from exact-head hosted CI. No user machine, main merge, actual deployment or product revision change. Next: synthetic V3 ACL delta and actual runtime-role allow/deny evidence after S02 PASS.
