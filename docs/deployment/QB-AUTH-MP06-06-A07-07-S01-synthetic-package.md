# A07-07-S01 — Pinned synthetic 0003 package (database-free)

Start/Reviewed: e05f4c06526b5092b823bf0bba2be80030f3c79e, both exact-head workflows 53104742972/53104742971 SUCCESS. V01 read-only inventory accepted for bounded synthetic work. This delivery establishes test artifacts, not a product migration or A07-07 closure.

## Build scope
One CI-only fixture revision (0003_test, predecessor 0002_runtime_lock_columns), independent additive delta (+1 table, +2 columns, +1 PK, +1 index; computed 310 expected matches), separate pinned minimal grant delta (SELECT/INSERT and UPDATE(probe_value) only). Fixed synthetic table with text primary key and value; no PII, sequence, default grants or general migration executor. Six file changes including the contract loader, database-free tests, and this record. Versioned V1/V2 artifacts untouched; expected V2 structure and grant SQL pinned. Temporary Alembic script discovery only; actual DDL is NOT executed by this step. Normal migration env.py remains disabled; existing CI discovery automatically runs new test module. No product runtime guard override.

## Acceptance
Seven new database-free tests: pin/absence/tamper; exact product inventory, temporary linear chain; V1/V2 counts and independent fixture inventory; drift rejection; DDL/contract and fixed grant equivalence; mocked PG16 gate and denied downgrade. Delivery-side static verification: Python AST valid, six artifact SHA-256 pins matched, independently composed V1/V2/V3 counts 297/305/310 and historical V2 rejected the synthetic structure. Alembic/SQLAlchemy test suite not run outside CI; both exact-head workflows required. Partial SCP-01/02/05/07 static proof only; actual PostgreSQL structure, rollback, grants, runtime guard/readiness, fresh integration, and quiesced V2 transition remain pending; no closure of A07-07 or A07-08.

Next S02: real disposable PG16 successor transition and catalog/rollback proof using existing marked fixture architecture. No user PC, real data, main merge or deployment. Production Security Gate NO-GO.
