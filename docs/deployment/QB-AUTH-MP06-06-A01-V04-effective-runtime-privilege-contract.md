# QB-AUTH MP06-06 A01-V04 — Effective Runtime Privilege Contract

Date: 2026-12-28. Verify-First design for F-02 (HIGH), with F-01/F-04/F-07 interfaces. No implementation, privileges, credentials or database state changed by this document.

## 1. Entry gate

Start/Reviewed: `44944bac76a609cc66a225a63563fce060632b06`, delivery/QB-AUTH-MP06-06-A01-V03. Remote compare identical, 0 ahead/0 behind. Exact-head push workflows [Production Build Verification #52261893216](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/52261893216) and [Migration Foundation Security #52261893224](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/52261893224) completed success; all three jobs success; failure-only diagnostic step appropriately skipped. V03 documentation delivery PASS, not F-01 closure. F-08 verified closed in V03; MP06-05 HOLD, Production Security Gate NO-GO. V04 is a documentation-only delivery.

## 2. Verified current source and gap

- backend/ci_tools/restricted_runtime.py: creates fixed qb_ci_runtime with five unsafe flag exclusions; grants CONNECT, public USAGE, CRUD on public tables and USAGE on sequences; revokes public CREATE/TEMP; checks current/session user, role flags, DB/schema CREATE, TEMP, membership of quizblast and zero public relation ownership. Nine negative probes require exact 42501 and roll back; SEC-18 strict final schema check. CI-only credential and fixture path, not production proof.
- backend/app/services/runtime_schema_guard.py and backend/app/main.py: bounded read-only PostgreSQL 16 compatibility check before application initialization; no effective-privilege check. Startup restore_active_rooms later performs catalog publishing/backfill/recovery DML. Preserve those authorized operations; forbid runtime DDL. Existing connection/statement/lock bounds and sanitized failures retained.
- docker-compose.yml uses quizblast owner role; candidate fresh path in V03 is separate. deploy/render/start.py and runtime image are not migration tools. Actual hosted role capabilities remain unverified.
- backend/migrations/env.py: separate MIGRATION_DB_URL, rejects matching runtime username, execution disabled. Distinct names alone do not prove distinct privileges or secrets; keep execution disabled.
- backend/migrations/baseline/schema_contract_v1.json: 25 tables, 149 columns, 58 constraints, 54 indexes, five sequences, five sequence dependencies, one extension (plpgsql), zero public routines/triggers/additional relations; 297 structural matches. Strict structure is not ACL, RLS or ownership evidence.

Reference for PG16 semantics: [Role Membership](https://www.postgresql.org/docs/16/role-membership.html), [GRANT](https://www.postgresql.org/docs/16/sql-grant.html), [Privilege Inquiry Functions](https://www.postgresql.org/docs/16/functions-info.html). INHERIT and SET on membership edges are distinct; column-level grants need separate consideration. Production plan must not use a single flag, role name or raw direct grant listing as proof.

## 3. D01 — identity, role and credential boundaries

| Actor | Intended authorization | Must not do |
|---|---|---|
| Bootstrap admin | Explicit, scoped provisioning/role creation on V03 verified target; provider-specific administration only by authorized operator | Supply runtime credential or execute normal application; no admin secrets in app/CI artifacts |
| Migrator | Dedicated login for approved DB/schema ownership, DDL, explicit migrations/stamp and narrowly authorized data transitions | Login as runtime; routine requests, unapproved role administration, unrelated DB mutation |
| Runtime | Dedicated non-owner login; only explicit necessary application DML and sequence access | DDL, migration write, database/schema/role administration, privilege grant, cross-target access |

Local candidate identities remain quizblast_local, qb_local_migrator, qb_local_runtime; actual admin identity and hosted identity contract must be preverified and bound to the target, not arbitrary URL input. CI names stay fixture-only. Role names, DB names, secrets and endpoints are target-specific, never fallback or reuse between environments. Secrets independently created, no collisions, redacted; provisioner checks distinct credentials before any delivery to runtime, which receives only its own URL. No live secret or credential access now. Environment or role name is not proof of privileges. Verify login/session/current identity (same expected role OID and name), database and configured target boundary, server PG16; unexpected SET ROLE/session authorization or target fails shut.

## 4. D02 — deny-first effective permission contract

Baseline preference: direct scoped grants to dedicated NOINHERIT runtime, no explicit role memberships (including indirect, SET, INHERIT or ADMIN paths), no membership in privileged built-in or provider roles. NOINHERIT alone is insufficient in PG16; query membership graph, reject any explicit membership by policy, including edges with SET/INHERIT false and ADMIN true. pg_database_owner implicit entitlement is addressed by rejecting DB ownership and checking effective privileges. Do not assume future provider role membership can be allowed; require explicit separately reviewed allowlist with negative proof, otherwise HOLD.

Check current/session role, LOGIN and unsafe flags (SUPERUSER, CREATEDB, CREATEROLE, REPLICATION, BYPASSRLS); fail if any dangerous flag or membership. Reject object ownership across managed database and shared objects (database, schemas, tables/views/materialized views, sequences, routines, types, extensions, foreign objects and other relevant classes via catalog ownership/dependencies; include any ability to assume owner). Inventory all ownership classes before claiming completeness; managed target must contain no unexpected objects or unapproved namespaces. Check foreign DB connect rights and other shared objects in target cluster according to target allowlist; cannot assert provider cluster-wide isolation without evidence. No change to shared provider objects without separate approval.

| Scope | Required effective permissions | Forbidden effective permissions |
|---|---|---|
| Target database | CONNECT | CREATE, TEMP, grant options |
| public schema | USAGE | CREATE, grant options |
| Approved public application tables | Inventory-backed required SELECT/INSERT/UPDATE/DELETE individually | TRUNCATE, REFERENCES, TRIGGER, grant options and unexpected column/table grants |
| Approved public sequences | USAGE for nextval/currval where needed | UPDATE (setval), unneeded SELECT, grant options |
| qb_migration proposed schema | None by default; any future minimal read for revision guard separately reviewed | CREATE, writes, ownership, grant options; no blanket grants |
| Other app/user/provider schemas and objects | None unless explicit reviewed dependency | Unapproved CREATE/USAGE/DML/EXECUTE, foreign/server access, grant options |
| System catalogs and builtin functions | Ordinary minimum needed by PostgreSQL/application and read-only guards | Privileged predefined roles, unapproved elevated or SECURITY DEFINER paths |

The known CI role grants CRUD over 25 baseline tables and USAGE over 5 sequences. That is the demonstrated compatibility envelope, not proof that every verb is needed on every table. Before runtime-grant implementation, make a versioned explicit per-object/per-verb allowlist (derived from verified code paths including AUTH, catalog publish, game/poll/event flows, cleanup and startup recovery; account for cascades); reconcile against contract inventory and run regression. Never grant on all future tables by default. If any operation is uncertain, record it and verify rather than silently assume permission. Treat authorized DELETE/UPDATE as real application power; this does not prevent all row-level misuse or replace application authorization.

Use effective catalog inquiries (has_database_privilege, has_schema_privilege, has_table_privilege, has_column_privilege/has_any_column_privilege, has_sequence_privilege, has_function_privilege and applicable object-specific checks). Evaluate each privilege separately; comma-separated privilege lists must not be used as an AND assertion. Include PUBLIC ACL and default ACL exposure, inherited and grant-option paths; verify effective rights even when direct ACL looks safe. Revoke unnecessary PUBLIC access only within the confirmed dedicated target; consider default ACLs for each object creator; migration provisioner explicitly updates approved grants and checks after each schema change. No blanket revocation of required system catalog/builtin usage or shared provider privileges. Explicitly review unexpected routines, SECURITY DEFINER, executable foreign objects, search_path/shadowing, row-security policy implications; inventory and deny unknown dependency or privilege drift instead of silently approving it. Current strict public validator stays unchanged and separate.

## 5. D03 — runtime gate behavior and verification scope

Extend at existing startup boundary, not every request: separate small read-only role check composed with the current compatibility guard before any application startup DML, using the actual application engine/login. Design preference is same bounded read-only transaction and catalog snapshot, qualified pg_catalog calls/objects, controlled search_path where appropriate without silently accepting shadowed application objects. Validate transaction mode, identity, structural compatibility and effective policy; bounded 5s statement/lock defaults retained unless measured change approved; no new retry on rejected privileges. No auto GRANT/REVOKE, DDL, role switching, privilege probes that mutate, repair or elevated fallbacks in runtime. Missing/incomplete metadata, unknown object classes, query error or missing required permissions => sanitized fail-closed, no readiness. Existing CI negative probes can remain separate synthetic transactions, never committed.

A startup snapshot cannot guarantee privileges remain unchanged after startup. Restrict change authority to explicit migration/admin operations, require post-change strict structure/ACL checks and revalidation before service readiness; periodic/drift monitoring if later justified (not per-request overhead now). The narrow compatibility guard is not the complete structure/ACL validator; qualify both evidence layers. Keep performance baseline and existing absolute CI gates. F-05 role-only comparison needs separate isolated test design because owner login must be rejected by the new production gate; no production bypass or deploy exception.

## 6. Planned acceptance matrix (not executed)

| ID | Test | Expected |
|---|---|---|
| PRIV-01 | Actual restricted runtime identity, target, DB roles, explicit grant allowlist, PG16 | Read-only gate accepts before startup DML; valid application flows pass |
| PRIV-02 | Wrong DB/login/session identity, owner login, reused credential, unsafe flags tested individually | Reject; no readiness; no writes/secret leakage |
| PRIV-03 | Direct/indirect memberships, NOINHERIT with SET path, inherited path without SET, ADMIN option alone, privileged predefined roles | Reject each case, even if plain direct-ACL view looks safe |
| PRIV-04 | DB/schema ownership, table/index/sequence/routine/type or other unexpected ownership; implicit database-owner role | Reject with real catalog fixture; no name-only assertion |
| PRIV-05 | PUBLIC grants, CREATE/TEMP, grant option, TRUNCATE/REFERENCES/TRIGGER, column-only privilege, elevated sequence access | Reject each effective privilege; verify required controls individually |
| PRIV-06 | Missing required table privilege, sequence USAGE, schema USAGE or CONNECT | Reject actual target/connection where observable, no app DML |
| PRIV-07 | Unapproved schema, relation, routine/security-definer, default ACL, foreign access, shadowing; qb_migration write or accidental PUBLIC access | Reject or hold per reviewed object allowlist; no global system permission blanket |
| PRIV-08 | Real PostgreSQL 16 denied probes using synthetic isolated DB | Existing SEC-11..17c exactly 42501, roll back each; add relevant sequence/migration ACL probes using present valid objects, never production |
| PRIV-09 | Wrong read-only mode, failed catalog query, missing/unknown metadata, timeout | Sanitized rejection; no retries for bad privileges, no readiness |
| PRIV-10 | Valid login/register, content, Quiz/Poll/Event, cleanup, startup recovery, existing data on synthetic copy | Existing functional/capacity gates unchanged; no missing required grant; 297/297 afterward |
| PRIV-11 | Default ACL on new migration object, unexpected privilege change, post-migration restart/revalidation | No blanket inherited grants; fail or accept according to explicit revised allowlist and reviewed post-change evidence |
| PRIV-12 | Fresh Windows target and separately authorized hosted role evidence | Actual runtime identity/zero ownership/approved effective privileges verified independently; no live execution now |

Test acceptance distinguishes catalog gate rejection from SQL denial: only the latter requires exact SQLSTATE 42501; guard may reject before connection or before probe. Each negative fixture must first prove that intended fault exists, then verify rejection and unchanged target as appropriate. No intentional mutation probes against real data. No test-only bypass in product. 
F-02 remains production-blocking until implementation, disposable PG16 exact-head positive/negative CI, physical target and separately approved hosted evidence, and reviewer/owner disposition. F-01/F-03/F-04/F-05/F-07 remain open. F-03 physical compatibility; F-05 role-only performance; F-04 before first actual migration; no release waiver.

## 7. Delivery and next gate

One documentation file only. No runtime/CI/dependency/Compose/credential or live change. Start/Reviewed = `44944bac76a609cc66a225a63563fce060632b06`; closing commit established by remote compare and exact-head delivery CI. Design decisions proposed, implement after V05/V06/V07 and New Build Gate, including explicit final per-object grant inventory and hosted feasibility. Next V05 migration revision contract once this documentation's CI passes. Production Security Gate NO-GO.
