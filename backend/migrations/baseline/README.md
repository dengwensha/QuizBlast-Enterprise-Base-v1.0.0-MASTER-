# QuizBlast Schema Baseline Contract V1

Contract ID: QB-SBC-V1

## Purpose and evidence

Preserve the verified PostgreSQL 16 structure before AUTH and minimum privilege migrations.

Source: QB-AUTH-MP06-02-A03 (2026-12-13).
Source inventory SHA256:
7aadf97c2a07a4507dc90b1c814e084716f6053e371e706f5f81aebdfae9ab2c

## Structural scope

25 tables, 149 columns, 58 constraints, 54 indexes, 5 sequences, 5 sequence ownership dependencies and 5 sequence-backed server defaults. Python application defaults must not become database server defaults.

## Security scope

No application records or credential/token values are included. Environment-specific owners, ACLs and RLS policies are managed separately. This is a structural snapshot of the inspected public schema, not a complete security audit.

## Integrity

Verify schema_contract_v1.json against schema_contract_v1.sha256 before use. A checksum establishes file consistency, not independent approval. Changes require reviewed, versioned delivery.

## Execution boundary

Descriptive metadata only. No migration, stamp, upgrade, downgrade, ownership transfer or production deployment is authorized. The Foundation execution lock remains mandatory. Production adoption requires isolated schema reproduction, existing schema verification, security tests and Independent Senior Review.
