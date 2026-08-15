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

### 2. Create local folders

```powershell
.\scripts\create-folders.ps1
```

This creates folders under:

```text
C:\MediaServer
```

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

Or directly:

```powershell
docker compose up -d
```

### 5. Check logs

```powershell
.\scripts\logs.ps1 gluetun
```

Look for a successful VPN connection and healthy status.

Then check qBittorrent:

```powershell
.\scripts\logs.ps1 qbittorrent
```

LinuxServer's qBittorrent image usually prints a temporary Web UI password in the logs the first time it starts.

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

1. Change the default password immediately.
2. Set incomplete downloads:

```text
/data/downloads/incomplete
```

3. Set completed downloads:

```text
/data/downloads/complete
```

4. Keep active downloads low while using the laptop:

```text
Maximum active downloads: 1 or 2
Maximum active uploads: 1 or 2
```

## Configure Radarr

1. Open Radarr: http://localhost:7878
2. Add root folder:

```text
/data/media/movies
```

3. Add qBittorrent as download client:

```text
Host: gluetun
Port: 8080
Category: movies
```

## Configure Sonarr

1. Open Sonarr: http://localhost:8989
2. Add root folder:

```text
/data/media/tv
```

3. Add qBittorrent as download client:

```text
Host: gluetun
Port: 8080
Category: tv
```

## Configure Prowlarr

1. Open Prowlarr: http://localhost:9696
2. Add your allowed/legal indexers.
3. Connect Prowlarr to Radarr:

```text
Radarr URL: http://radarr:7878
```

4. Connect Prowlarr to Sonarr:

```text
Sonarr URL: http://sonarr:8989
```

## Configure Jellyfin

1. Open Jellyfin: http://localhost:8096
2. Add movie library:

```text
/data/media/movies
```

3. Add TV library:

```text
/data/media/tv
```

## Verify qBittorrent is behind the VPN

Run:

```powershell
.\scripts\check-vpn.ps1
```

The current compatibility check compares the public IP from the Gluetun network path against the normal Windows laptop public IP. The security hardening backlog adds stronger policy and kill-switch verification.

Full guide: [docs/vpn-verification.md](docs/vpn-verification.md)

## Port forwarding

Port forwarding is off by default because it is not required for the privacy boundary. Enable it only for a VPN plan that explicitly supports forwarded ports.

Notes: [docs/port-forward-sync.md](docs/port-forward-sync.md)

## Private scaling plan

The default setup binds app web UIs to localhost for private use. For storage growth, LAN-only Jellyfin access, remote private access, and when to move to a dedicated host, see [docs/private-scaling-plan.md](docs/private-scaling-plan.md).

## Stop the stack

```powershell
.\scripts\stop.ps1
```

## Useful commands

```powershell
# Start
.\scripts\start.ps1

# Stop
.\scripts\stop.ps1

# View all logs
.\scripts\logs.ps1

# View one service's logs
.\scripts\logs.ps1 gluetun
.\scripts\logs.ps1 qbittorrent

# Verify VPN route
.\scripts\check-vpn.ps1

# Back up app config
.\scripts\backup-config.ps1

# Restore app config
.\scripts\restore-config.ps1 "C:\MediaServer\backups\media-server-config-YYYYMMDD-HHMMSS.zip"

# Pull images only as part of a reviewed/tested update
# docker compose pull
```

## Storage upgrade path

Current testing path:

```text
C:\MediaServer\data
```

Long-term recommendation:

```text
External 4 TB+ drive
E:\MediaServer\data
```

When you add an external drive, update `.env`:

```env
MEDIA_SERVER_ROOT=E:/MediaServer
```

Full guide: [docs/external-drive-migration.md](docs/external-drive-migration.md)

## Backup and restore

Use this before moving drives, reinstalling Docker Desktop, or migrating to a mini PC:

```powershell
.\scripts\backup-config.ps1
```

Full guide: [docs/backup-restore.md](docs/backup-restore.md)
