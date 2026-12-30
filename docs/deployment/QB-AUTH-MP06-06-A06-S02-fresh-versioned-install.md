# QB-AUTH-MP06-06-A06-S02 — Verified fresh socket-only V2 installation

Start/reviewed: `426663674eb492a7a3fd1c1fa5d4f87d626c7b8e`. S01 exact-head migration 52731109689/build 52731109647 SUCCESS. Actual prebuilt Compose startup 6520 ms, zero restarts; invalid revision rejected before frontend start.

## Verify-first / BUILD JUSTIFIED
The existing hosted FreshTargetLifecycle verifies new data/socket volume provenance, stopped PG binding, admin bootstrap, restricted roles and socket-only installer, but its installation terminates at V1 without version metadata. Reuse that exact verified lifecycle in an explicit V2 mode; retain old V1 mode and operator tool untouched. Installer still has only nonce and migrator credential, network none, verified socket and read-only source, no admin/runtime credentials. No new Docker authority or external permit.

On verified pending empty database, repeat identity under existing advisory lock; actual pinned V1 DDL, strict 297/297 then Alembic stamp; actual pinned V2 DDL, strict 305/305 then Alembic stamp within the same transaction. Validate exact metadata singleton/shape/ownership/ACL and consume pending marker as V2 only at the end. Runtime remains NOLOGIN and no effective CONNECT/public access. No production env.py or arbitrary target. Explicit hosted controlled SQL fault after DDL/stamps/marker proves entire transaction rolled back, then normal one-shot install; reject replay and independently recheck committed structure. No unexpected-failure automatic retry.

## Acceptance
Existing mocked installer safety regressions including explicit V2 binding and one-shot lifecycle; actual additional fresh hosted fixture through existing CI lifecycle (same verified adapter, separate minted resources), 305/305, atomic rollback and replay refusal; legacy baseline retained. Both exact-head workflows required. Existing live/Windows/legacy DB untouched.

## Boundaries
No runtime grants or network enablement yet. The new V2 terminal is quarantined/networkless, not a production installer permit. Next: role activation and validated transport handoff with no retained reusable nonce, then full fresh service chain. F-01/F-02/F-04/F-07 not closed, F-03/F-05 open. Production Security Gate NO-GO.
