# SR03 F-09 — Survey Host F5 recovery contract

## Constraint and decision
The existing SURVEY-03A design stores **only SHA-256 digests** of invitations and Display keys. It is deliberately impossible to retrieve plaintext original capability secrets from the database. After a Host browser refresh, a lost invitation cannot be displayed again from the backend. Never implement a hash reversal or return secrets to unauthorized visitors.

Implement **explicit, owner-authenticated invitation rotation** rather than adding a recoverable plaintext secret to storage.

## API
- `GET /surveys/{form_id}/sessions` — owner-only, most recent 100 sessions, including status and invite SHA-256 digest as optimistic concurrency marker, **no plaintext invite or Display key**. A 404 is returned for a foreign owner.
- `POST /survey-sessions/{session_id}/rotate-invite` — owner-only, `{"expected_invite_digest": "<64-char SHA-256>"}`. Requires an open session and exact current digest match (409 on stale state). Creates 256-bit random new invite, updates digest within the same row lock used by join/close, returns the new invitation **once**.

## Semantics
1. Host refreshes, reloads owned session list, and selects the active session.
2. Host deliberately chooses **Regenerate QR** and is warned: **the previously shared QR and invitation become invalid**. Existing participants and their scoped bearer credentials remain valid; previously joined browsers can `/me` and rejoin through the *new* invite with the same join key. A browser holding only the old invite but not yet joined needs the replacement link.
3. Host must persist/display newly issued invite in local browser state; on subsequent loss, repeat the explicit rotation. **Do not rotate on F5 automatically**, because that would invalidate every displayed QR.
4. The Display key is unchanged, remains hash-only in the database, and **cannot be recovered** using this endpoint. A separate owner-authorized Display key rotation/recovery decision is required in SURVEY-04/05.

## Non-goals / release gates
This micro-PR delivers server API and PostgreSQL HTTP test proof only. **It does not implement a new Survey Host UI or QR rendering**; those belong to SURVEY-04, with visual approval and physical F5 proof. Live Poll Host localStorage/QR behavior is untouched.

A full F-09 closure requires SURVEY-04 Host controls, persistent browser state, confirmed old-QR invalidation messaging, separate Display credential handling, and physical acceptance. This is not a Live Poll 12 December release prerequisite.
