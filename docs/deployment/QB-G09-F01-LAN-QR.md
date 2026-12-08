# G09-F01 — Windows LAN QR launcher (first increment)

Start and reviewed HEAD: e974f455e368de2ddd42b4e56955539f936cadbe. Branch: feature/G09-F01-lan-qr-launcher.

The physical QR and copied URLs were identical, with correct IP/PIN. Direct scanner opening failed, but copying the same URL into normal and private Chrome passed. Scanner/HTTPS acceptance remains OPEN; this change does not fix scanner restrictions.

On Windows, from the repository root, with the local Compose stack already running:

```powershell
.\tools\local\Open-QuizBlastLan.ps1
# If multiple active physical adapters are present:
.\tools\local\Open-QuizBlastLan.ps1 -InterfaceAlias "Wi-Fi"
# Detect and check without opening a browser:
.\tools\local\Open-QuizBlastLan.ps1 -NoLaunch
```

The launcher selects a unique preferred IPv4 on an up physical adapter with an IPv4 default gateway (explicit interface selection can work without a gateway), rejects loopback/APIPA and ambiguous addresses, checks the same-origin proxy readiness endpoint and opens the browser on port 5173. It never changes firewall, Docker, secrets or data. Existing invitation generation uses the browser origin when VITE_PUBLIC_APP_URL is unset. An explicit build-time URL still wins; verify it is not stale. Public HTTPS deployments use their configured public origin, not this launcher.

After changing networks, rerun the launcher before creating a new room. No rebuild required. An already open page/QR does NOT update automatically, and browser storage is origin-scoped: changing IP can require login and may lose client-side recovery pointers. Do not change network or origin during an active game. Continuous in-page network switching and localhost auto-discovery remain a separate design/acceptance task; do not claim full automatic adaptation.

CI checks deterministic address selection; real Windows adapter discovery, API access, Quiz/Event QR, different phone scanners and target HTTPS require physical evidence. No new frontend/backend runtime changes.
