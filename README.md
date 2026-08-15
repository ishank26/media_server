# Media Server

Starter Docker setup for a Windows laptop running a home media server stack.

## Stack

- **Gluetun**: VPN container using a full WireGuard config file
- **qBittorrent**: download client, forced through Gluetun
- **Prowlarr**: indexer manager
- **Radarr**: movie library manager
- **Sonarr**: TV library manager
- **Jellyfin**: media player/server

> Use this stack only for media you own, public-domain media, Creative Commons media, personal videos, or content you otherwise have rights to access and store.

## Network design

qBittorrent shares Gluetun's network namespace and has no independent Docker network path:

```text
Gluetun / VPN
└── qBittorrent

Normal Docker networking
├── Jellyfin
├── Radarr
├── Sonarr
└── Prowlarr
```

The Gluetun/qBittorrent namespace explicitly disables IPv6 and uses Gluetun DNS with DNS-over-TLS upstream resolution. No broad physical-LAN outbound subnet is granted to Gluetun. Radarr and Sonarr reach the qBittorrent Web API through Docker networking at `http://gluetun:8080` rather than through a LAN exception.

Gluetun's firewall is the runtime kill switch. qBittorrent also waits for Gluetun's Docker health check before starting.

## Requirements

1. Windows laptop
2. Docker Desktop with WSL 2 enabled
3. WireGuard VPN profile for Gluetun
4. P2P/port-forwarding VPN plan recommended for long-term torrent performance
5. At least 30-40 GB free space while testing
6. Recommended later: external 4 TB+ drive

## First-time setup

### 1. Clone the repo

```powershell
git clone https://github.com/ishank26/media_server.git
cd media_server
```

### 2. Create local folders and secret storage

```powershell
.\scripts\create-folders.ps1
```

This creates the normal config/data directories plus an ACL-protected local secret root under the configured media-server root, normally:

```text
C:\MediaServer\secrets
```

See [docs/secrets.md](docs/secrets.md).

### 3. Import your WireGuard config

```powershell
.\scripts\import-wireguard-config.ps1 -Source "C:\Path\To\wireguard.conf"
```

This creates `.env`, copies the WireGuard profile to:

```text
C:\MediaServer\config\gluetun\wireguard\wg0.conf
```

and sets private localhost bindings for the app web UIs. The import helper strips IPv6 values from `Address`, `AllowedIPs`, and `DNS` entries because this security baseline is IPv4-only.

If your VPN plan supports port forwarding, import with:

```powershell
.\scripts\import-wireguard-config.ps1 -Source "C:\Path\To\wireguard.conf" -EnablePortForwarding
```

You can also create `.env` manually:

```powershell
copy .env.example .env
notepad .env
```

For manual full-config setup, set at least:

```env
MEDIA_SERVER_ROOT=C:/MediaServer
VPN_SERVICE_PROVIDER=custom
VPN_TYPE=wireguard
WIREGUARD_CONFIG_MODE=file
```

and place the WireGuard profile at:

```text
C:\MediaServer\config\gluetun\wireguard\wg0.conf
```

Do not add `FIREWALL_OUTBOUND_SUBNETS` to Gluetun as a convenience fix. The qBittorrent path is intentionally not allowed broad physical-LAN egress.

### 4. Start the stack

```powershell
.\scripts\start.ps1
```

Or directly while doing low-level troubleshooting:

```powershell
docker compose up -d
```

### 5. Establish the qBittorrent credential

Inspect qBittorrent's first-start log only long enough to obtain/change its temporary Web UI password, then save the final credential in DPAPI-protected local storage:

```powershell
.\scripts\save-qbittorrent-credential.ps1
```

The policy scripts can then authenticate without putting the password in `.env` or command-line text:

```powershell
.\scripts\harden-qbittorrent.ps1
.\scripts\test-qbittorrent-policy.ps1
```

See [docs/qbittorrent-security-policy.md](docs/qbittorrent-security-policy.md).

## App URLs

Open these in your browser:

| App | URL |
| --- | --- |
| qBittorrent | http://localhost:8080 |
| Jellyfin | http://localhost:8096 |
| Radarr | http://localhost:7878 |
| Sonarr | http://localhost:8989 |
| Prowlarr | http://localhost:9696 |

## Folder paths to use inside apps

All containers currently see the shared data folder as `/data`.

Use these paths inside the apps:

| Purpose | Container path |
| --- | --- |
| Movies | `/data/media/movies` |
| TV | `/data/media/tv` |
| Incomplete downloads | `/data/downloads/incomplete` |
| Complete downloads | `/data/downloads/complete` |

## Configure qBittorrent

In qBittorrent Web UI:

1. Change the temporary/default password immediately.
2. Set incomplete downloads to `/data/downloads/incomplete`.
3. Set completed downloads to `/data/downloads/complete`.
4. Run `scripts/harden-qbittorrent.ps1` rather than relying on manual security settings.

## Configure Radarr

1. Open Radarr: http://localhost:7878
2. Add root folder `/data/media/movies`.
3. Add qBittorrent as download client:

```text
Host: gluetun
Port: 8080
Category: movies
```

## Configure Sonarr

1. Open Sonarr: http://localhost:8989
2. Add root folder `/data/media/tv`.
3. Add qBittorrent as download client:

```text
Host: gluetun
Port: 8080
Category: tv
```

## Configure Prowlarr

Connect Prowlarr to the Arr services over Docker service names:

```text
Radarr URL: http://radarr:7878
Sonarr URL: http://sonarr:8989
```

## Configure Jellyfin

Add movie and TV libraries from:

```text
/data/media/movies
/data/media/tv
```

## Verify qBittorrent is behind the VPN

Run the current route check:

```powershell
.\scripts\check-vpn.ps1
```

Also enforce and test qBittorrent's own VPN-interface/security policy:

```powershell
.\scripts\harden-qbittorrent.ps1
.\scripts\test-qbittorrent-policy.ps1
```

Full network guide: [docs/vpn-verification.md](docs/vpn-verification.md).

## Port forwarding

Port forwarding is off by default because it is not required for the privacy boundary. Enable it only for a VPN plan that explicitly supports forwarded ports and only through the authenticated synchronization path once that optional feature is validated.

Notes: [docs/port-forward-sync.md](docs/port-forward-sync.md).

## Private scaling plan

The default setup binds app web UIs to localhost for private use. For storage growth, LAN-only Jellyfin access, remote private access, and when to move to a dedicated host, see [docs/private-scaling-plan.md](docs/private-scaling-plan.md).

## Useful commands

```powershell
# Start/stop
.\scripts\start.ps1
.\scripts\stop.ps1

# Logs
.\scripts\logs.ps1
.\scripts\logs.ps1 gluetun
.\scripts\logs.ps1 qbittorrent

# qBittorrent credential and policy
.\scripts\save-qbittorrent-credential.ps1
.\scripts\harden-qbittorrent.ps1
.\scripts\test-qbittorrent-policy.ps1

# Verify VPN route
.\scripts\check-vpn.ps1

# Create a sanitized configuration backup
.\scripts\backup-config.ps1

# Restore sanitized config
.\scripts\restore-config.ps1 "C:\MediaServer\backups\media-server-config-YYYYMMDD-HHMMSS.zip"

# Pull images only as part of a reviewed/privacy-tested update
# docker compose pull
```

## Storage upgrade path

Current testing path:

```text
C:\MediaServer\data
```

For an external drive, update `.env`, for example:

```env
MEDIA_SERVER_ROOT=E:/MediaServer
```

Full guide: [docs/external-drive-migration.md](docs/external-drive-migration.md).

## Backup and restore

Normal backups are deliberately sanitized. They exclude WireGuard private material, Gluetun control credentials, qBittorrent credential material, and the external `secrets` directory:

```powershell
.\scripts\backup-config.ps1
```

A plaintext `-IncludeSecrets` backup is refused. Secret-bearing disaster-recovery copies must use a separately verified encrypted/protected destination.

Full guide: [docs/backup-restore.md](docs/backup-restore.md).
