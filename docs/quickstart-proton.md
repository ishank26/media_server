# WireGuard VPN Quickstart

Use this after cloning the repo on your Windows laptop.

## 1. Create folders

```powershell
.\scripts\create-folders.ps1
```

## 2. Import your local WireGuard file

```powershell
.\scripts\import-wireguard-config.ps1 -Source "C:\Users\neo\Downloads\media_server_wireguard-US-FREE-57.conf"
```

This creates `.env`, copies the WireGuard profile outside the repo, detects your LAN subnet, and keeps the web UIs bound to localhost.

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

## 4. Set your LAN subnet

Run:

```powershell
ipconfig
```

If your laptop IP starts with `192.168.1`, use:

```env
LAN_SUBNET=192.168.1.0/24
```

If your laptop IP starts with `192.168.0`, use:

```env
LAN_SUBNET=192.168.0.0/24
```

## 5. Start the stack

```powershell
.\scripts\start.ps1
```

## 6. Check VPN and qBittorrent

```powershell
.\scripts\logs.ps1 gluetun
.\scripts\logs.ps1 qbittorrent
.\scripts\check-vpn.ps1
```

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
