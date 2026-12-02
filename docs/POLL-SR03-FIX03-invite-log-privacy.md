# SR03-FIX03 — Invitation capability log privacy

**Scope:** Live Poll and Survey Form invitation and Display capabilities, in-app NGINX and Uvicorn access logs. This fix does not redesign URLs or authorization, change Poll/Survey API behavior, or deploy anything.

## Threat / tradeoff

- Existing `/poll-invites/{invite}`, `/survey-invites/{invite}` request paths carry bearer invite secrets. SPA URLs like `/?poll={invite}` and `/?survey={invite}` carry secrets in query strings. NGINX's default access log normally includes `$request`; Uvicorn's access log includes HTTP path. A successful poll join must **not** be treated as proof of log secrecy.
- For this minimal remedial change, disable raw NGINX access logs on **local**, **remote**, and **Render** templates (Render uses the local frontend template). Disable Uvicorn access logs for **Docker** and **Render**.
- This reduces request-level observability. Keep NGINX error logs and Uvicorn error/application logs; do not dump raw token-bearing URLs or Authorization headers in new application logs. A later independent design may reintroduce a sanitized route/status logger, with tested exclusion of all request-target and secret query strings.

## CI evidence gate

The Production Build workflow starts the actual frontend/backend Compose services and sends random invitation-shaped tokens to:
- `/api/poll-invites/{token}`
- `/api/survey-invites/{token}`
- `/?poll={token}`
- `/?survey={token}`
- direct backend `/poll-invites/{token}`

The gate checks that the random capability is absent from combined NGINX/Uvicorn container logs. It also inspects the Render launcher and remote frontend template for matching configuration.

**Boundary:** CI does not inspect **Render's external edge/load-balancer logs**, browser history, analytics, upstream WAF/CDN logs, user-shared links, screenshots, crash traces, or third-party telemetry. Configure deployment redaction and retention separately; avoid asserting F-07 end-to-end closure without provider-level confirmation. Display key in URL fragment is not sent in normal HTTP requests but can be exposed through browser-side telemetry.

## Acceptance

1. Matching-head Production Build and Event Clicker CI PASS.
2. All three NGINX configurations suppress raw access logs; all shipped Uvicorn launch paths suppress raw request paths.
3. A fresh token does not appear in in-app logs during public API path or SPA invite URL requests.
4. Legacy Live Poll QR/Player/Host/Display/Excel and Survey backend regressions PASS; neither URL format nor API contract changes.
5. Deployment-specific edge log exposure remains an explicit unresolved item until verified.
