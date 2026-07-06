# Proton VPN Quickstart

Use this after cloning the repo on your Windows laptop.

## 1. Create folders

```powershell
.\scripts\create-folders.ps1
```

## 2. Create your local env file

```powershell
copy .env.example .env
notepad .env
```

## 3. Generate a Proton manual WireGuard config

Recommended Proton choices:

| Setting | Value |
| --- | --- |
| Protocol | WireGuard |
| Platform | Linux, Router, or Generic WireGuard |
| Country | United States, or nearest country |
| Server type | P2P-capable server if shown |
| Port forwarding | Enabled |
| NetShield | Off for first setup |
| Moderate NAT | Off for first setup |
| VPN Accelerator | On if available |

Open the downloaded config file in Notepad. Copy the value after `PrivateKey =` and paste only that value into `.env` as `WIREGUARD_PRIVATE_KEY`.

Do not commit `.env`.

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
