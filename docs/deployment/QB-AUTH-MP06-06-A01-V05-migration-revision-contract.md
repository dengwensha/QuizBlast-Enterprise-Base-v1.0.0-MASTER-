# QB-AUTH MP06-06 A01-V05 — Migration Revision Management Contract

Date: 2026-12-28. Verify-First architecture for F-04 (MEDIUM, blocking before first actual migration). F-01/F-02/F-07 interfaces and F-03 existing-data boundary preserved. No actual stamp, migration, database connection, runtime change or live deployment is authorized by this document.

## 1. Entry evidence

Start/Reviewed: `d4dc7ba82950fdf41f3a8ab1ff3f1c72ebd62621`, delivery/QB-AUTH-MP06-06-A01-V04. Remote compare identical (0 ahead/0 behind). Exact-head push workflows [Production Build Verification #52271638777](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/52271638777) and [Migration Foundation Security #52271638786](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/52271638786) completed success; all 3 jobs completed success, failure-only diagnostic skipped as expected. V04 documentation delivery PASS, not F-02 closure. MP06-05 engineering CONDITIONAL PASS / final HOLD; F-08 verified closed; Production Security Gate NO-GO.

## 2. Existing evidence at Start

| Source | Verified source behavior | Boundary/gap |
|---|---|---|
| backend/alembic.ini, backend/migrations/env.py | Alembic config; dedicated MIGRATION_DB_URL required, no runtime fallback; rejects same username, online/offline execution disabled | No production execution or approved stamp yet; URL checks alone cannot authorize target |
| backend/migrations/versions/0001_production_baseline.py | 0001_baseline, down_revision None; structural DDL only, refuses existing public application schema, automatic downgrade prohibited | Immutable revision SHA-256 f7f3d60fe72750eb34504841262cea54dce3178ab720aa15b28c7aba6681a0c7; existing empty-check excludes alembic_version by name, so outer preflight must reject public version table explicitly |
| backend/local_tools/provision_database.py, backend/ci_tools/provision_database.py | Execute pinned revision upgrade directly in checked target transaction; compare 297/297 before commit | No recorded Alembic version in those routes; no implicit baseline reexecution on populated DB |
| backend/migration_integration/runner.py | Dedicated hosted disposable CI only; pins baseline; TEST_ENV uses existing guarded connection, version_table_schema=qb_test_version, transactional_ddl=True; actual command.upgrade to baseline and can inject failure after ten DDL | Existing version bookkeeping precedent, not a production env, real operator or 0002 acceptance |
| backend/migrations/validation/postgres_inspector.py, quizblast_profile.py | Fixed public structural scope, baseline contract QB-SBC-V1 SHA-256 398f42cfea2c6f0d4e9f11932b3f26ce1fb04c34230b855cbc4ac1a71c11d9ff, 297 matches | Does not prove ACL/ownership, data equivalence or separate metadata schema; unexpected public table must still fail |
| backend/app/services/runtime_schema_guard.py | PostgreSQL 16 read-only compatibility guard on actual engine before startup DML | Not revision-aware and not strict validator |

Reference: pinned Alembic 1.20.1 in backend/requirements.txt; [Alembic commands](https://alembic.sqlalchemy.org/en/latest/api/commands.html), [runtime objects](https://alembic.sqlalchemy.org/en/latest/api/runtime.html). Stamp changes revision bookkeeping without executing revision operations; therefore a stamp is never proof that schema or data matches that revision. Use existing Alembic/SQLAlchemy/PostgreSQL mechanisms, not a new migration engine.

## 3. D01 — version storage and revision contract (proposal)

Dedicated schema qb_migration with fully qualified qb_migration.alembic_version, owner the dedicated migrator (or separately approved owner arrangement; no runtime owner). Adopt Alembic's version table shape under the pinned version, verify exact expected type/length/nullability/PK/constraints, schema/owner/ACL and exact inventory separately. No PUBLIC access, no extra metadata objects/routines/triggers, no duplicate/empty/foreign/multi-head revision rows in a ready DB. Single linear approved revision chain starting 0001_baseline; explicit approved source/target revision IDs, pinned revision bytes and per-revision independently reviewed structural contract digest. No generic head/heads/base, purge/restamp, branching, unreviewed autogenerate or arbitrary revision directories on operator paths. Preserve baseline file and contract hashes; do not rewrite 0001.

Keep public schema validation untouched: no exclusion/filter for public.alembic_version, no generalized extra-object waiver. Separate exact metadata verification plus V04 effective permissions and inventory for all relevant non-system schemas; a successful 297/297 is necessary for 0001 but insufficient for readiness. Future revisions use their own pinned expected contract/count (never force 297 for a changed public schema).

V04 proposed no migration metadata access by default. Explicit narrow exception proposed for direct backend fail-closed revision check: runtime USAGE only on qb_migration plus SELECT only on the exact version table, no write/DDL/ownership/grant option or other objects. Public never gets these rights. Gate compares the one known revision to the product's explicitly supported revision; reject missing, malformed, unknown, old or future revision before any startup DML. This exception needs A01 architecture review and positive/negative ACL tests; not granted now. If not accepted, require equivalent trusted pre-start proof that cannot be silently bypassed; do not silently downgrade to compatibility-only startup. Separate full metadata/ACL verification remains an operator/CI task.

## 4. D02 — fresh provision vs explicit adoption

| Target state | Permitted action | Required postcondition |
|---|---|---|
| V03 proven new dedicated volume, exact empty target (including metadata absent) | Existing pinned baseline operations once; strict validate; guarded Alembic stamp 0001 in same transaction, create/check metadata, consume marker only after complete checks | Atomic 0001 structure + single recorded version + valid role grants/state; 297/297, no ready on failure |
| Verified restored/historical copy, no version schema or table | F-03 read-only classification first; only if exact baseline equivalence and data/ownership evidence established, explicitly authorize stamp on isolated copy; recheck under lock | Same pre/post public structure, rows/sequence state and validated metadata; no baseline DDL or data mutation |
| Incomplete/foreign/unverified/unexpected objects or partial metadata | Refuse; keep evidence; no stamp/adoption | Unchanged; separately reviewed historical upgrade only if actual gap established |
| Already valid 0001 or later approved revision | Read-only verify; explicit approved forward path only from exact current to exact target; provisioning/stamp repeat rejected | No reinitialization, no silent version rewrite |
| Hosted/live target | HOLD; provider identity/capability/TLS/backup/roles and deployment approval required | No connection, credentials, migration or stamp now |

The fresh path retains the proven baseline upgrade call; use actual Alembic bookkeeping rather than manual version row INSERT. Alternative command.upgrade baseline only if separately proven equivalent to existing constraints and not a second run. Fresh baseline and stamp must commit or roll back together; integrate V03 marker and grant/setup state, do not create or expose runtime before setup verified. For a restored copy, source backup provenance/checksum, target identity distinct from source, known row counts/content and sequence-state preservation, target quiescence and F-03 evidence are mandatory. Do not infer exact equivalence from guard PASS, presence of tables, an old image, a version number or row counts alone. No stamp of a real source/legacy volume now or from this design. Missing version data and unknown version data are distinct; stale/empty metadata not treated as new. Any metadata repair needs separate review.

## 5. D03 — explicit guarded migration transaction

Keep normal Alembic env online/offline lock in force at this stage. Future approved standalone migration runner uses the pinned library via an already verified connection and constrained reviewed entrypoint; cannot use generic CLI or arbitrary env URL/command as bypass; never imported by runtime. The existing qb_test_version harness remains synthetic, no replacement of production safety checks by CI-specific flags.

Preflight before writes: explicit operator action and intended source/target, approved artifact hashes and linear chain, current version, PG16, real identity/session/current role, endpoint/transport and database/owner/marker or separately authorized target identity, backup/recovery plan and quiescent target, privilege policy, reject dangerous ambient PG* or unexpected options and URL fallback. Use a shared advisory transaction lock for all approved mutations per target (retain V03 local 62060503 where applicable; designate matching lock for each approved path, not arbitrary command locks). Revalidate identity, state and source schema after lock; exclude other writers with operator-controlled maintenance/quiescence and appropriate DB privileges. Advisory lock alone does not block unrelated writes or prove exclusive access.

Use one SQLAlchemy outer transaction, single connection with Alembic configured for its exact metadata schema and transactional DDL; test that nested runner/command cannot commit independently or reconnect. Set bounded connection/statement/lock timeout; retain existing values unless evidence justifies change. Only reviewed transactional changes permitted (reject autocommit blocks/nontransactional DDL or explicit COMMIT in this first architecture; future need separate proof). Verify pre-state contract and version, execute exact one approved forward revision (or verified stamp-only with no application DDL), inspect full target contract, revision and metadata structure/ACL, explicit changed grants, data invariants and allowed transitions, marker/ready state before commit. Postcommit independent read-only verification and app readiness before reopening traffic. No generic automatic downgrade, purge, repair or forced stamp; on failure rollback and verify unchanged public structure/data/version/marker/ACL; uncertain commit => quarantine and read-only reconciliation, no repeat blind execution. Restore protected verified backup to distinct target if necessary with separate owner authorization. Baseline downgrade remains prohibited.

## 6. D04 — prove with a disposable 0002, not a product feature

Use synthetic CI-only revision 0002_test (down_revision 0001_baseline) with a minimal additive transactional change, e.g. nullable test-only column on a known fixture table. Exact test revision bytes and separately reviewed expected post-schema contract pinned; generate expected contract from independent reviewed definition, not from that same migration's observed result. Keep baseline 297 unchanged and show expected delta with exact derived match count; preserve pre-existing fixture data and sequence state, allow only explicit intended changes. Test 0002 never enters product migration directory, runtime image or deploy workflow. Baseline revision remains unchanged; enable no real migration or generic production CLI in this sprint.

Future real revision requires owner/reviewer-approved intent, version compatibility of product/DB, immutable reviewed artifact hashes, expected schema/data/ACL updates, recovery plan and isolated validation before any production path. Non-additive migration needs separate risk decision and evidence. No promise of old product compatibility after arbitrary schema upgrade.

## 7. Acceptance matrix (planned, not executed)

| ID | Disposable test / evidence | Expected result |
|---|---|---|
| REV-01 | Fresh verified provision -> stamp | Atomic 0001 with exact one metadata row; public 297/297 and V04 effective ACL; no separate commit |
| REV-02 | Known current-baseline synthetic existing-data copy, no metadata, explicit adoption | Stamp-only, zero application DDL/DML, pre/post schema/row/sequence proof unchanged; source untouched |
| REV-03 | Incomplete, extra or wrong public objects, wrong baseline hash, historical schema without upgrade proof | Reject before stamp; unchanged structure/data/version |
| REV-04 | Wrong identity/owner/marker/connection/PG version, unsafe credentials, unexpected options | Reject before writes; sanitized output |
| REV-05 | public.alembic_version, wrong metadata schema/owner/shape/ACL, foreign/malformed/multiple/empty stored revision, unexpected objects | Reject; no purge, rewrite or implicit repair |
| REV-06 | Repeat provision/stamp and already versioned target; wrong source/target, missing/forked/corrupt revision chain | Reject or read-only verify; no unexpected mutation |
| REV-07 | Runtime cannot alter metadata/DDL, proposed narrow read allowed, wrong revision prevents startup DML | Positive exact check and prohibited write probes 42501 on disposable targets; no owner fallback |
| REV-08 | Concurrent approved writers, lock timeout, target changed after preflight or unquiesced target | At most one authorized transition; fail closed; no partial state |
| REV-09 | Inject fault after baseline DDL, after stamp and while 0002 executing, after version update/before final checks | Transaction rollback proves same schema/data/version/ACL/marker as pre-state; no readiness |
| REV-10 | Fresh and explicitly stamped synthetic copies -> reviewed test 0002 | Exact independent successor contract, one correct revision, data preservation, V04 permissions and functional regressions pass |
| REV-11 | Inject wrong target revision/contract or ACL/default ACL after operation; attempt unauthorized CLI, downgrade, autocommit | Reject/rollback, current production env lock preserved, no test fixture code in runtime |
| REV-12 | Commit uncertainty and crash/recovery rehearsal, postcommit verification and approved physical readiness | Quarantine/reconcile without automatic mutation; actual source untouched; production evidence later requires approval |

For each negative setup prove intended defect exists first; then verify appropriate rejection and unchanged state. Real SQL denied probes use exact 42501 and rollback; application guard rejection may occur earlier. CI disposable and physical/hosted evidence remain distinct. No tests run for new design in V05.

## 8. Delivery and gate

One documentation file. No changes to runtime, workflow, dependencies, Alembic config, revisions, Compose or existing databases. Start/Reviewed = `d4dc7ba82950fdf41f3a8ab1ff3f1c72ebd62621`; document closure only after remote one-file compare and exact-head CI. F-04 remains open until implementation and independently verified stamp/0002/rollback/ACL evidence before first actual migration; F-01/F-02/F-03/F-05/F-07 remain open per their gates. A01 New Build Gate HOLD pending V06/V07 review; next V06 healthcheck/readiness contract. Production Security Gate NO-GO.
