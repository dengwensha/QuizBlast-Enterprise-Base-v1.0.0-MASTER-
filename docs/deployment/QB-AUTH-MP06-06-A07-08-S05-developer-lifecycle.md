# QB-AUTH-MP06-06-A07-08-S05 — Developer lifecycle and clean installation runbook

Date: 2027-01-01 Europe/Istanbul. Start/Reviewed: `f8ab1818e87d96dbe1bb342b5ef8e488576c8ae7`. S04 exact-head [Migration Foundation](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/53150409650) and [Production Build](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/53150409649) SUCCESS. Physical job 164588093407 records actual fresh developer Compose loopback proxy, real runtime auth/quiz/Poll/event, Redis/PPTX and stopped backend not-ready. S04 hosted accepted; physical Windows still pending.

## BUILD JUSTIFIED — exact receipt-bound lifecycle
S04 only created a new stack. S05 adds a developer-only receipt with engine/context, clean checkout SHA/path, operation labels, exact container/image/network IDs, volume fingerprints, PostgreSQL system ID, loopback port, feature flag and hashes of random runtime/application credentials; no raw passwords. Existing container environment retains only runtime credentials and application secret. No admin/migrator role in runtime. A trusted local Docker administrator can inspect the environment; this is not production credential protection or rotation. The receipt is not authority: re-observe all bindings before each action. No arbitrary target, new migration, image build or container recreation on start/stop. Only complete running/stopped states accepted; partial/faulted setup quarantined. No repair/adoption/automatic cleanup.

## Developer clean setup — candidate, not yet physical-accepted
Run only after hosted S05 exact-head PASS and authorization for clean workstation validation. Windows Docker Desktop Linux engine (default/desktop-linux local pipe), or Linux default local Unix socket; Docker Compose v2, Git, Python 3.11+ available; clean checkout of **this exact reviewed commit**, no remote Docker, regular production/legacy Compose or DB environment overrides. No manual SQL. All image builds may take longer on cold cache. Do not use an existing live checkout/data volume. New project and volumes are randomly minted; frontend bound only to IPv4 loopback. Start normal default with Poll **disabled**, no synthetic data. The `--smoke-poll` creation flag is for disposable test runs only: explicitly enables Poll and creates synthetic records.

### Windows PowerShell
Run from the clean repository's `backend` directory. Choose a fresh receipt outside the checkout and keep it private; never commit or overwrite it.

```powershell
$receiptDir = Join-Path $env:LOCALAPPDATA 'QuizBlastDev'
New-Item -ItemType Directory -Force -Path $receiptDir | Out-Null
$receipt = Join-Path $receiptDir ('qb-' + [guid]::NewGuid().ToString('N') + '.json')
python -B -m local_tools.developer_lifecycle --create $receipt
# Only if created returned successfully: open the printed frontend_url.
# Stop the exact verified project (retains persisted data and all containers):
python -B -m local_tools.developer_lifecycle --stop $receipt
# Start the same stopped project, no migration or build:
python -B -m local_tools.developer_lifecycle --start $receipt
```

### Linux equivalent
From the clean repository's `backend` directory:

```bash
receipt_dir="$(mktemp -d)"
receipt="$receipt_dir/quizblast.json"
python3 -B -m local_tools.developer_lifecycle --create "$receipt"
python3 -B -m local_tools.developer_lifecycle --stop "$receipt"
python3 -B -m local_tools.developer_lifecycle --start "$receipt"
```

Keep the exact receipt path after closing the shell. Each lifecycle command can run in a new process/session against the same local engine, checkout and commit; a Compose version/engine/source change requires re-evaluation. If the receipt is lost, pending, modified, unknown, partial, or the command reports quarantine, **stop and investigate**; do not repeatedly run, repair, switch contexts, use broad Compose down/prune, delete volumes or manually reset credentials. No automatic port fallback. If the original loopback port is unavailable, the start fails closed or remains quarantined without claiming readiness. Stop closes frontend first, then backend, Redis/PPTX and PG last. PG clean exit is mandatory; stateless PPTX may be force-stopped by Docker's bounded timeout (not an OOM), never PG. Start PG first, then dependencies, backend direct readiness and runtime identity/denial, then frontend/proxy; no traffic before these gates. Docker data remains after stop; no live exposure. A new installation uses a different fresh receipt and new project; it does not adopt old data. Destructive cleanup is not part of this command: separate explicit approval/verification of every full container/network ID and named volume mountpoint/creation/labels, backup where necessary, no force or broad prune.

## Acceptance
28 mocked developer unit tests PASS (21 prior + 7 new); Python/YAML and shell syntax PASS. Hosted S05 required: separate create/stop/start/stop processes with the same record, real restricted V2 app, foreign operation receipt rejected, exact IDs and fingerprints unchanged, PG system identity unchanged, synthetic registered user and quiz still exist after restart, strict direct/proxy readiness. Both exact-head workflows required. No physical Windows run or live deployment. The runbook is a candidate until hosted and physical acceptance, not evidence of workstation success. DEV-04/05 hosted pending and physical Windows open; F-03/F-05/F-06 open; Production Security Gate NO-GO. No product schema or default Compose change; Poll schema-free discovery allowed independently.

## S05-FIX01 — actual Docker transition evidence
Start: `18d8f9bdd586003cb91f1b38d003eda083cbda0a`. Migration run [53184878726](https://github.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/actions/runs/53184878726), physical job 164696731336: S01–S04 PASS, synthetic full stack creation succeeds, foreign receipt correctly rejected (DEV_RECEIPT_BACKEND), then DEV_LIFECYCLE_STOP rejects successful command transport because its presentation stdout did not equal the full supplied container ID. The exact returned string and resulting state were not preserved in the log; do not claim the stopped state from this failed run.

Minimum correction: require the exact ID from the verified project, retain command exit success, immediately inspect the same full ID and require actual running/exited state, then retain all existing full project/volume/network/image/exit checks. No reliance on presentation stdout, no relaxed identity or readiness gate, no blind retry. Two targeted tests cover empty/abbreviated output with valid independent state, wrong identity/state and foreign ID rejection. 30 developer mocked unit tests PASS; actual S05 CI and both workflows required again. No changes to production, schema or workstation.
