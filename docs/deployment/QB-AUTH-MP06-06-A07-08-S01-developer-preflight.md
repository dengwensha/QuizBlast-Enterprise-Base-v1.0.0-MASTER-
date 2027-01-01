# A07-08-S01 — Read-only developer installation preflight

Start/Reviewed: c19968ff6d2206446ef40a196db9ef0263b39ae1; exact-head 53140770416 and 53140770333 SUCCESS. [HARDEN] V01 identified no existing usable developer entry point; hosted-only guards remain unchanged. S01 is a preflight/plan, not a functioning clean installer.

## Explicit developer command (read-only, after checkout of this candidate)
From the repository root in PowerShell or a Linux terminal:
```
python -B backend/local_tools/developer_preflight.py --plan-only
```
Requires Python 3.9+, Git and Docker Compose 2 or newer on the verified local Linux-container engine. Initial allowlist: standard local Unix Docker endpoint, default Windows local named pipe, Docker Desktop Windows desktop-linux named pipe. Rootless/custom/remote contexts require separate review; no arbitrary target or environment override. Worktree must be clean for initial setup. Do not set GitHub-hosted flags or supply credentials. This command only emits non-secret JSON; it does not start containers, create volumes or write configuration. Plan IDs are informational, not reusable authorization tokens.

## Acceptance
- Explicit opt-in; reject Docker/Compose/Git/DB environment overrides before any subprocess; fixed local context endpoint, Linux engine, Compose version, repeated engine/context/source identity. No shell invocation or error output leakage.
- Verify exact V1/V2 file inventory and five historical migration/contract/grant SHA-256 pins; fail before Docker if dirty, missing, unexpected or tampered.
- Unique candidate project/resources with no collision by name or Compose label, no implicit adoption/cleanup. Output loopback binding, no database published port, versioned mode and writes=false; all resource inventory operations read-only.
- Twelve database-free test methods cover positive Linux and Windows context shapes, negative opt-in/env/remote/dirty/pins/engine/Compose/resource/context cases. Delivery-side tests run in isolated cloud scratch with fetched exact pinned source bytes, no real Docker/PC access. Hosted CI additionally exercises actual plan and remote override denial with unchanged Docker resource inventory. Both exact-head workflows required.
- DEV-01 partial until an actual mutating installer rechecks the source and resource binding immediately before writes. DEV-02–05 OPEN. No product revisions, default Compose, app, main or live change. No Windows physical claim. Production Security Gate NO-GO.

Next S02: build the explicit developer-only fresh installer path using checked local engine and separate target/volumes; preserve the hosted guards and fixed product V2 contracts.
