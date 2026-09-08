# WireGuard VPN Quickstart

Use this after cloning the repo on your Windows laptop.

## 1. Create folders and local secret storage

```powershell
.\scripts\create-folders.ps1
```

## 2. Import your local WireGuard file

```powershell
.\scripts\import-wireguard-config.ps1 -Source "C:\Path\To\wireguard.conf"
```

This creates `.env`, copies the WireGuard profile outside the repo, strips IPv6 values from the imported profile, and keeps the web UIs bound to localhost.

The Gluetun/qBittorrent namespace intentionally has no broad physical-LAN outbound exception. Do not add `FIREWALL_OUTBOUND_SUBNETS` or `LAN_SUBNET` as a connectivity workaround; Radarr and Sonarr use Docker service addressing (`gluetun:8080`).

## 3. Run the default startup gate

```powershell
.\scripts\start.ps1
```

The default path validates Compose, starts containers, waits for Gluetun health and the qBittorrent Web API, enforces qBittorrent's security policy, runs the full privacy/kill-switch harness, and prints service URLs only after:

```text
PRIVACY GATE PASSED
```

### First qBittorrent startup

On a brand-new qBittorrent config, the first `start.ps1` run may intentionally stop short of ready state after bringing the containers up because no protected automation credential exists yet. Read/change qBittorrent's temporary WebUI password, then save the final credential:

```powershell
.\scripts\logs.ps1 qbittorrent
.\scripts\save-qbittorrent-credential.ps1
.\scripts\start.ps1
```

Do not treat the first failed gate as download-ready state.

## 4. Verify directly when needed

The authoritative test is:

```powershell
.\scripts\verify-privacy.ps1
```

Machine-readable evidence:

```powershell
.\scripts\verify-privacy.ps1 -Json
```

`scripts/check-vpn.ps1` is only a compatibility wrapper for the same harness.

## 5. Diagnostic bypass

Only for troubleshooting:

```powershell
.\scripts\start.ps1 -SkipPrivacyVerification
```

This prints `WARNING: UNSAFE DIAGNOSTIC MODE`, still enforces qBittorrent security policy, skips the full privacy suite, and does **not** print `PRIVACY GATE PASSED`. Do not use it as the normal download startup path.

## 6. Application URLs

After a successful normal gate:

```text
qBittorrent: http://localhost:8080
Jellyfin:    http://localhost:8096
Radarr:      http://localhost:7878
Sonarr:      http://localhost:8989
Prowlarr:    http://localhost:19696
```

Full VPN/security details: [vpn-verification.md](vpn-verification.md).
