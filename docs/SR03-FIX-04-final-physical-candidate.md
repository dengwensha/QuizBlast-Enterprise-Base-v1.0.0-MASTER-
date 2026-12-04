# SR03-FIX-04 — Final pre-physical review candidate (2026-12-04)

Status: REVIEW CANDIDATE / protected physical CONDITIONAL GO / production NO-GO. Exact baseline ace3d2a4a562e229d628aca56ada5d113aff9023 (PR #128). Review the exact head of this documentation-only PR after CI. No integration into main, deployment or operator changes authorized.

## Traceability
SR-03 reviewed 32241ddd731467c783ca357c794be5186ac1b4df (#124). Verified #128 is six commits ahead, zero behind, six changed files (two harnesses and four documents); no application/frontend changes in this range.
| PR | Exact head | Successful check IDs |
|---|---|---|
|125|4a940e6ecd1b212de13b3670d39f2ef6075438a6|144901751012, 144901750227, 144901745302|
|126|fc017ef16059519f9641240dac6cc8797b445402|144923436758, 144923400558, 144923400120|
|127|c61f4f14192a31725484dcc7f7c025578957ac36|144963889080, 144963830983, 144963830543|
|128|ace3d2a4a562e229d628aca56ada5d113aff9023|144969973308, 144969972628, 144969950902|

Exact-head successful checks observed for all four PRs; additional cancelled build checks also observed on #125–127. CI is not independent load-harness execution or target acceptance. Stacked PRs remain open.

## SR-04 independent closure review (user requested)
Read SR03-FIX-00 decision register, review diff from #124 to this exact head, and verify CI independently. Reproduce isolated smoke first, then unchanged repository harness for 100 players / 10 questions / 15s / 20 reconnects per question in default abort mode, separately with concurrent PDF. Confirm old sockets cleaned, 1000 answers, 200 planned reconnects (100 after answering), exact identity/score continuity, no unexpected closures, full reconnect p95 <3s, delivery p95 plus measured clock uncertainty <1s, HTTP p95 <500ms. Record graceful mode separately as diagnostic; never convert its failure to acceptance PASS. Verify actual login 429 exits nonzero before Poll creation/load and logs no secrets, retain paced and burst phase thresholds and observed counts. Audit operational RSS, CPU, NTP and restart evidence procedure; do not claim runtime acceptance from documentation. Review only material regression, security, integrity and acceptance-evidence blockers; no new features or speculative engine rewrite. Reviewer remains read-only and uses disposable isolated data. Report findings with severity, file/line, evidence and CLOSED/PARTIAL/OPEN/NOT VERIFIED; issue separate code/CI, physical and production decisions.

## Physical and release gates
Inherit all FT-01–11 from SR02-FIX-05-physical-candidate.md. FT-01 first: verified project, protected fresh disposable volume or authorized existing-volume backup/restore and migration, explicit DB credential, cross-container password rejection, second-device port probe, explicit event Poll quota 200/60, restricted logs, exact candidate image identity. Do not delete existing volumes. FT-02–09 real UI/device/projector, event decks and reconnect tests. FT-10 requires corrected harness smoke, target 100-player Quiz plus PDF, paced Poll 100 (100 joins/10s, votes/2s, separate p95 <500ms), exact counts, CPU/RSS and clock evidence per SR03-FIX-03; burst and 200 stress results preserved separately including FAIL. 200 capacity not approved. FT-11 20–30 real participant rehearsal. All runtime items NOT RUN for this candidate. Target selection, integration, image digest, TLS/headers, valid/error-path edge log privacy, Render trust boundary if selected, backup/restore/restart/rollback and explicit final GO remain open. No production release until all applicable gates pass.

Dec 4 evening protected setup/physical acceptance, Dec 5 physical continuation, Dec 6–8 target capacity/recovery, Dec 9 contingency, Dec 10 rehearsal, Dec 11 final decision, Dec 12 event (50–100): targets only. SR-04 closure review precedes target load acceptance; physical non-load tests may proceed only after applicable setup gates. Feature freeze retained.
