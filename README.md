# Media Server

Windows + Docker Desktop media server stack with Gluetun, qBittorrent, SABnzbd, Radarr, Sonarr, Prowlarr, Jellyfin, and Seerr.

> Use this stack only for media you own, public-domain/Creative Commons media, personal media, or content you otherwise have rights to access and store.

## Security model

qBittorrent has no independent Docker egress path:

```text
Gluetun namespace
├── Gluetun firewall + WireGuard tun0
└── qBittorrent (network_mode: service:gluetun)

Normal application networks
├── Radarr
├── Sonarr
├── Prowlarr
├── Jellyfin
├── Seerr (request UI; no download/media mounts)
└── SABnzbd (Usenet client; download mount only)
```

The qBittorrent/Gluetun namespace disables IPv6, uses explicit DNS-over-TLS upstream policy, and has no broad physical-LAN outbound exception. qBittorrent is also bound to `tun0` by Web API policy. Gluetun's firewall is the runtime kill switch; Docker health only gates cold start.

SABnzbd uses a separate `usenet_control` network shared only with Radarr and Sonarr. Its provider-facing NNTP connection uses ordinary Docker egress and must be configured with provider TLS/SSL; it is not routed through the qBittorrent/Gluetun namespace.

The primary release invariant is fail closed: if VPN/privacy policy cannot be proven, the normal startup path must not declare the stack ready for qBittorrent downloads.

## Requirements

- Windows with Docker Desktop + WSL2
- a dedicated WireGuard/VPN profile appropriate for the intended torrent traffic
- PowerShell
- a test/integration setup for security validation; no real torrent content is required

## First-time setup

Clone the repository and create local folders/secrets:

```powershell
git clone https://github.com/ishank26/media_server.git
cd media_server
.\scripts\create-folders.ps1
```

Import a full WireGuard profile:

```powershell
.\scripts\import-wireguard-config.ps1 -Source "C:\Path\To\wireguard.conf"
```

The profile is stored outside Git at:

```text
C:\MediaServer\config\gluetun\wireguard\wg0.conf
```

Do not add `FIREWALL_OUTBOUND_SUBNETS` as a connectivity workaround.

## Normal startup: privacy-gated

Use:

```powershell
.\scripts\start.ps1
```

The normal flow validates Compose, starts the stack, waits for Gluetun health and qBittorrent Web API availability, enforces qBittorrent security policy, runs the authoritative VPN/privacy kill-switch suite, and prints service URLs only after:

```text
PRIVACY GATE PASSED
```

A failed/unknown privacy state prints:

```text
PRIVACY VERIFICATION FAILED. DO NOT START DOWNLOADS.
```

Containers are intentionally left running on gate failure for diagnosis.

### First qBittorrent run

A brand-new qBittorrent config does not yet have a protected automation credential. The first `start.ps1` run can bring the containers up but will intentionally refuse ready state. Read/change the temporary WebUI password, then save the final credential and rerun startup:

```powershell
.\scripts\logs.ps1 qbittorrent
.\scripts\save-qbittorrent-credential.ps1
.\scripts\start.ps1
```

The credential is stored as DPAPI-protected CLIXML under `C:\MediaServer\secrets\qbittorrent` rather than `.env` or command-line text.

## Authoritative security verification

Run directly when collecting evidence or troubleshooting:

```powershell
.\scripts\verify-privacy.ps1
.\scripts\verify-privacy.ps1 -Json
```

The suite verifies Gluetun health, shared network namespace, `tun0`, qBittorrent security preferences, IPv6 disablement, encrypted-DNS policy, no broad LAN egress, VPN-vs-host public IP separation, live TCP/DNS kill-switch behavior, and VPN recovery. Raw public IP values are not emitted in evidence.

`scripts/check-vpn.ps1` is a compatibility wrapper for the same harness.

Full details: [docs/vpn-verification.md](docs/vpn-verification.md) and [docs/privacy-test-matrix.md](docs/privacy-test-matrix.md).

## Diagnostic mode

For troubleshooting only:

```powershell
.\scripts\start.ps1 -SkipPrivacyVerification
```

This prints `WARNING: UNSAFE DIAGNOSTIC MODE`, still applies qBittorrent policy, skips the full privacy suite, and does **not** print `PRIVACY GATE PASSED`.

## Application configuration

After a successful normal gate, default loopback URLs are:

| App | URL |
| --- | --- |
| qBittorrent | http://localhost:8080 |
| SABnzbd | http://localhost:8081 |
| Jellyfin | http://localhost:8096 |
| Radarr | http://localhost:7878 |
| Sonarr | http://localhost:8989 |
| Prowlarr | http://localhost:9696 |
| Seerr | http://localhost:5055 |

Use these current container paths:

| Purpose | Path |
| --- | --- |
| Movies | `/data/media/movies` |
| TV | `/data/media/tv` |
| Incomplete downloads | `/data/downloads/incomplete` |
| Complete downloads | `/data/downloads/complete` |

Configure Radarr/Sonarr to reach qBittorrent through Docker service addressing:

```text
Host: gluetun
Port: 8080
```

Configure Radarr/Sonarr to reach SABnzbd through its isolated Usenet network:

```text
Host: sabnzbd
Port: 8080
```

Prowlarr reaches Radarr/Sonarr using `http://radarr:7878` and `http://sonarr:8989`.

Configure Seerr with the internal application addresses:

```text
Jellyfin: http://jellyfin:8096
Radarr:   http://radarr:7878
Sonarr:   http://sonarr:8989
```

Seerr intentionally has no download/media mounts and is not connected to `download_control` or `usenet_control`. For private phone access through Tailscale, see [docs/mobile-access.md](docs/mobile-access.md).

For SABnzbd + Usenet provider configuration, shared download paths, categories, and Radarr/Sonarr integration, see [docs/usenet.md](docs/usenet.md).

## qBittorrent policy

Security-owned preferences are enforced through the Web API:

```powershell
.\scripts\harden-qbittorrent.ps1
.\scripts\test-qbittorrent-policy.ps1
```

See [docs/qbittorrent-security-policy.md](docs/qbittorrent-security-policy.md).

## Secrets and backups

Local credentials live under `C:\MediaServer\secrets`, with restrictive ACLs where supported. Gluetun privacy-test and optional port-sync credentials are separate by purpose. See [docs/secrets.md](docs/secrets.md).

Normal configuration backups are sanitized:

```powershell
.\scripts\backup-config.ps1
.\scripts\test-backup-security.ps1
```

They exclude WireGuard private material, Gluetun control credentials, qBittorrent credential material, SABnzbd's provider/API-key-bearing `sabnzbd.ini`, and the external secrets directory. A plaintext `-IncludeSecrets` backup is refused. See [docs/backup-restore.md](docs/backup-restore.md).

## Port forwarding

Port forwarding is optional and disabled by default. It is not a privacy prerequisite. Do not enable router UPnP/NAT-PMP. The optional synchronization feature must use a separate least-privilege authenticated Gluetun role and retain the full privacy gate.

See [docs/port-forward-sync.md](docs/port-forward-sync.md).

## Operations

```powershell
# Normal gated start / stop
.\scripts\start.ps1
.\scripts\stop.ps1

# Logs
.\scripts\logs.ps1
.\scripts\logs.ps1 gluetun
.\scripts\logs.ps1 qbittorrent
.\scripts\logs.ps1 sabnzbd

# Sanitized backup / restore
.\scripts\backup-config.ps1
.\scripts\restore-config.ps1 "C:\MediaServer\backups\media-server-config-YYYYMMDD-HHMMSS.zip"
```

Do not treat `docker compose up -d` as the documented normal startup path because it bypasses the qBittorrent privacy readiness gate. Image pulls/upgrades must be reviewed and privacy-tested before promotion.
