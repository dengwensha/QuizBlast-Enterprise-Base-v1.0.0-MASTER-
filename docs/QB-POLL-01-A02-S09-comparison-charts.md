# QB-POLL-01-A02-S09 — Comparison charts with a fixed percentage scale

Date: 2027-01-02 Europe/Istanbul. Start/Reviewed: 682fb5f5c7bb1f222bb6601ff3793c3097a5e526. S08 exact-head Migration 53280929769 and Production Build 53280929741 SUCCESS.

BUILD JUSTIFIED: S08 produces a validated numerical comparison table, but does not show the comparative magnitude visually. Add paired horizontal bars for response rate and each choice's valid-vote share, using exactly the existing counts/rate function and same compatible closed-session boundary. Each meter exposes fixed 0–100 bounds and visible value; A/B distinguished by label and color. Valid 0% has a zero-width fill; undefined rate receives a dashed track, em dash and no numeric meter. The numerical table remains available. CSS only; no new chart dependency or backend calls. No inferential or participant-level claims.

Acceptance: browser verifies all six paired meters against known percentages, true 0% and 100% vs undefined denominator, hidden charts for incompatible sessions, existing table/read-only checks retained. Hosted Migration and Production Build required; physical UI pending. No schema/grant/main/live/user-PC intervention. Production Security Gate NO-GO; F-03/F-05/F-06 open.
