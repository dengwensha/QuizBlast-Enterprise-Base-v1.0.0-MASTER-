# Isolated physical migration harness

Test-only harness for a disposable GitHub-hosted PostgreSQL 16 container.
No production URL, no production env.py import, no application startup.
Do not use on a workstation or deployed application.

A03 provides a guarded transaction and direct Alembic Operations execution
of the hash-pinned baseline. The CI provisioning job is not yet implemented.
It must generate independent random 64-character lowercase hex password and
marker, start a disposable container bound only to 127.0.0.1 on a dynamic
port, create qb_migration_test with qb_test_migrator and set the database
comment to qb-physical-test:<marker> using the container's own administration
channel before invoking Python. No production secrets may enter that job.
The local test transport deliberately uses no TLS; this is not a production
TLS test. Environment checks and marker are defense in depth, not a security
boundary against a malicious runner or modified code.

Direct Operations execution does not create alembic_version or test standard
Alembic CLI lifecycle. That verification remains a separate physical-test
scenario. The existing production migration lock remains unchanged.
