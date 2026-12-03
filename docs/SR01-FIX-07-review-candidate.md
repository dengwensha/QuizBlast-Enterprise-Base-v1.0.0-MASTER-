# SR01-FIX-07 — Pre-acceptance review candidate (2026-12-03)

Status: REVIEW ONLY / production NO-GO. Exact code baseline 2bb079be7c6d741ed2f3f22ec626fb80f58a1d61, PR #117, three successful checks observed on exact head. This documentation commit adds no product code. Review the exact head of this PR and record the SHA in SR-02. This is not an integrated main release, immutable deployed image, or authorization to deploy.

## Traceability
Original SR-01 baseline: 425abb26fbd45b5cb19bdbd9b46999679fdfefc0 (#107). Stacked chain:
| PR | Short head | Scope |
|---|---|---|
|108|c0659b3c|Decision register|
|109|675e5695|Compose port isolation and CI guard|
|110|bc6e4264|Bounded Poll quota and boundary test|
|111|c9dd1455|Four F07 log settings|
|112|e4903e29|Synthetic Poll log CI probe|
|113|e8262630|Question duration contract and progress|
|114|31fffe83|Poll load harness|
|115|0b2e5ad6|Quiz load harness|
|116|6739a186|Reconnect harness|
|117|2bb079be|PDF concurrent dispatch harness|

All listed heads passed CI; the new load scripts are not exercised by that CI. Survey PR chain is excluded except the four independently ported F07 config changes. No blind merge of main or other branches.

## Open finding and acceptance matrix
| Finding | Current evidence | Required gate |
|---|---|---|
| SR01-01 | Compose config and CI guard | Strong DB credential migration with existing volume preserved; second-device port probe and Docker runtime verification before shared network |
| SR01-02 | Configurable 30 default / event 200 per 60s; CI boundary | Explicit selected target setting; 100 concurrent same-IP joins and votes, no 429; verify proxy trust |
| SR01-03 | Four log config changes + synthetic invalid capability CI probe | Valid invitations, errors and all edge/provider log layers verified; no raw capability exposure |
| SR01-04 | Portable harness code only | Independent harness audit and smoke execution, then target load: 100 users, 10 questions, exact counts, zero unexpected disconnects, delivery p95 <1s, HTTP p95 <500ms, sustained CPU <70%, RSS <60%; 200 separate stress run |
| SR01-05 | Concurrent PDF harness; limits unchanged | Actual decks preload, verify each page and rendering; correlated telemetry confirms overlap |
| SR01-06 | Conditional Render PDF-only approach | Confirm topology and supported format; no unsupported PPTX promise |
| SR01-07 | Source CSS indicates mitigation | Computed contrast, result views and projector verification |
| SR01-08 | Exact stacked code baseline recorded | Select target, review integration diff, approve controlled release and record image digest |
| SR01-09 | UI CI | Real device screenshots, keyboard, mobile, fit/fullscreen, no clipping |
| SR01-10 | No target operational evidence | DB backup/restore, readiness, restart, rollback rehearsal |
| SR01-11 | Additive duration field and unit CI | 10/15/30s across Host/Player/Display, F5, pause/resume |
| SR01-12 | Broad hardening deferred conditionally | HTTPS, actual edge headers, token handling; material risks block release |

## Review and operational sequence
SR-02 now, before collective physical acceptance. Reviewer must independently inspect all changed paths and reconcile original report and archive (hash in FIX-00). Inspect load scripts for correctness, endpoint contracts, cancellation/cleanup, actual concurrency, latency validity and silent failure paths. Run isolated smoke tests (small population first), then target tests only with authorized isolated disposable data; never infer capacity from green CI. Verify source and exact-head checks separately. Categorize each finding CLOSED/PARTIAL/OPEN/NOT VERIFIED with reproducible evidence and independent physical-test recommendation. Final production decision remains separate.

Target topology is not selected: local Compose for protected validation, or separately approved hosted staging/production. Hosted TLS, secrets, ingress/logs, persistent DB, backup, cost and limits require verification. Do not expose staging publicly before security gates. No real credentials in repo or test output; do not delete local volumes. Preload approved decks. No new feature development.

Proposed dates: Dec 3–4 SR-02 and corrections; Dec 4–5 protected collective physical tests if gates permit; Dec 6–8 capacity and recovery; Dec 10 real 20–30 participant rehearsal; Dec 11 freeze and final GO/NO-GO; Dec 12 50–100 participant event. Targets only; security and integrity gates take precedence. 
