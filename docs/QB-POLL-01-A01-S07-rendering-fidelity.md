# QB-POLL-01-A01-S07 — Authored text fidelity across Poll surfaces

Date: 2027-01-02 Europe/Istanbul. Start/Reviewed: 70e185ec2a7971df014f35f3f6abdd333c05e8ff. S06-FIX01 exact-head Migration 53273825516 and Production Build 53273825417 SUCCESS (build job 164980473675).

BUILD JUSTIFIED: S06's structured editor and preview preserve embedded line breaks, but participant question/choice/receipt, display question/label, and owner live/history summary still use default collapsed whitespace. Keep the exact received text visible with pre-wrap and overflow-wrap:anywhere; bound the mobile grid so long choice text wraps instead of expanding the viewport. No voting, identity, result, network or persistence logic changes. Test existing join/duplicate/F5, display read-only/refresh/closed and owner history/live cases with multiline data; check computed whitespace, exact text, correct choice index and 320px viewport overflow on join/display. Browser behavior and physical display remain to be verified, not assumed.

No API/schema/grant changes, no main/live/user-PC intervention. Production Security Gate NO-GO; F-03/F-05/F-06 open. Exact-head hosted Migration and Production Build required.
