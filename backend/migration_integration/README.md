# Isolated physical migration harness

Test-only harness for disposable GitHub-hosted PostgreSQL 16.
No production URL, production env.py import, or application startup.
The physical CI job provisions a loopback-only temporary container, independent
random password and database marker, and a non-superuser database owner.
Environment and database identity guards are defense in depth, not protection
against a malicious runner or modified code. No production secrets may enter
this job. Local test transport deliberately uses no TLS; production TLS remains
unverified. The postgres:16 image tag is not digest-pinned.

The hash-pinned baseline is exercised both through direct Alembic Operations
(existing-schema and downgrade rejection) and command.upgrade using a temporary
test-only script directory and the guarded connection. Its version table lives
in qb_test_version, not public. The test explicitly checks its inventory, column
and revision; the unchanged public-schema V1 validator checks 297 entries.
This does not validate the locked production Alembic environment or prescribe
its eventual version-table location.

A real SQL division-by-zero fault after ten successful baseline DDL statements
must roll back the entire outer transaction, including the test version schema.
The initial catalog must be preserved; subsequent upgrade must apply all 110
DDL statements, and a repeated upgrade must apply none. Negative schema drift
and read-only tests run only in the disposable database. Cleanup is mandatory.

No application schema, production migration lock, or V1 contract is modified.
