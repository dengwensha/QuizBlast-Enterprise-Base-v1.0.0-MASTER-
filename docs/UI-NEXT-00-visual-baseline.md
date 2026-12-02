# UI-NEXT-00 — Verify First (2026-12-02)

## Scope and baseline
Visual-only work for 12 December 2026, 50–100 attendees; 20–30 participant rehearsal. Development candidate c06052d2ba5c54f990d318cb9f39f01b5acc947d (PR #73), NOT a release-approved baseline. main lacks Event/Poll components. PR #73 branch head verified. No Survey dependency required for visuals. No deployment or merge authorized by this document.

## Source findings
tokens.css already defines blue palette, spacing, focus ring and semantic colors; reuse rather than replace. home-screen.css uses 920px shell, two columns and 560px mobile breakpoint, reduced motion. Layout.jsx has Container/Stack/Grid. JoinScreen.jsx preserves submit lock, PIN/nickname, QR hint and shared UI components. App.jsx routes Poll, Event Display, Slide Remote and Quiz; preserve routing, auth, session recovery, handlers. Display/final/Event source inventory exists; detailed review and physical screenshots pending.

## Conflict and security gates
Comparison #73 to #82 (7001d56066733c7937455e61cba8528172835c7c) shows frontend changes only in nginx.conf, nginx.remote.conf.template, PollExcelImport.jsx; backend, CI and deployment changes also exist. No direct overlap in planned visual files in this comparison; recheck each PR and integration. PR #80 explicitly fixes raw invitation capability exposure in NGINX/Uvicorn access logs including Live Poll; #73 does not contain that fix. Release BLOCKED until applicable security fixes are integrated and tested on exact release SHA without requiring unfinished Survey. External edge logging remains unverified. Review all later security changes for applicability, not just #80. Do not merge stacked Survey PRs merely to obtain visual work.

## Plan
Dec 2: 00A source/conflict inventory, 00B baseline acceptance.
Dec 3: 01A scoped tokens, 01B component presentation; 02A home.
Dec 4: 02B mobile home, 03 join.
Dec 5: 04A display questions/answers, 04B timer/waiting/ranking.
Dec 6: 05 final/podium.
Dec 7: 06 Event Studio (P1, defer if necessary).
Dec 8: 07 regression and physical acceptance.
Dec 9: 08 independent senior review and release freeze.
Dec 10–11: rehearsal, deployment checks and rollback rehearsal.
Dec 12: live event only on approved release.
All other stages P0; trim cosmetic scope rather than waive gates.

## Acceptance
Each micro-step: exact base SHA, separate branch/PR, file allowlist, diff review, matching-head CI PASS, physical evidence (or explicitly pending; no release until accepted). Keep backend/API/database/auth/WebSocket/scoring/timing/QR semantics and dependencies unchanged by visual PRs. Preserve answer colors and accessible contrast, keyboard focus, reduced motion. No new network requests/assets requiring external services. Test desktop 1280x720/1920x1080, mobile 360px and real Android/iOS; projector readability, no clipping, QR/PIN anonymous join, invalid PIN, reconnect/F5, host/admin protection, display sync, final score, Event slides/remote, Poll join/vote/close/display and duplicate prevention. Verify 20–30 person rehearsal and capacity evidence for 100, rollback, deployment log privacy. Capture before/after screenshots without secrets.
Historical #73 CI success 46246464648 and browser 46246464582; later cancelled 46342000815. Fresh matching-head CI required. Physical baseline, detailed source review, security integration and release SHA remain OPEN. No PASS inferred from screenshots or historical CI alone.
