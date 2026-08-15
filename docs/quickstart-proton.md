# WireGuard VPN Quickstart

Use this after cloning the repo on your Windows laptop.

## 1. Create folders

```powershell
.\scripts\create-folders.ps1
```

## 2. Import your local WireGuard file

```powershell
.\scripts\import-wireguard-config.ps1 -Source "C:\Path\To\wireguard.conf"
```

This creates `.env`, copies the WireGuard profile outside the repo, strips IPv6 values from the imported profile, and keeps the web UIs bound to localhost.

The Gluetun/qBittorrent namespace intentionally has no broad physical-LAN outbound exception. Do not add `FIREWALL_OUTBOUND_SUBNETS` or a `LAN_SUBNET` setting to make application connectivity work; Radarr and Sonarr should use Docker service addressing (`gluetun:8080`).

## 3. Generate a new manual WireGuard config when needed

Recommended choices:

| Setting | Value |
| --- | --- |
| Protocol | WireGuard |
| Platform | Linux, Router, or Generic WireGuard |
| Country | United States, or nearest country |
| Server type | P2P-capable server if your plan supports it |
| Port forwarding | Enabled only if your plan supports it |
| NetShield | Off for first setup |
| Moderate NAT | Off for first setup |
| VPN Accelerator | On if available |

Import the downloaded config with `scripts/import-wireguard-config.ps1`. Do not commit `.env` or the WireGuard config.

Full details: [proton-wireguard.md](proton-wireguard.md)

## 4. Start the stack

```powershell
.\scripts\start.ps1
```

qBittorrent waits until Gluetun is Docker-healthy before it starts.

## 5. Check VPN and qBittorrent

```powershell
.\scripts\logs.ps1 gluetun
.\scripts\logs.ps1 qbittorrent
.\scripts\check-vpn.ps1
```

For the fail-closed baseline checks, also follow [vpn-verification.md](vpn-verification.md).

Open qBittorrent:

```text
http://localhost:8080
```

Then open the rest:

```text
Jellyfin: http://localhost:8096
Radarr:   http://localhost:7878
Sonarr:   http://localhost:8989
Prowlarr: http://localhost:9696
```
