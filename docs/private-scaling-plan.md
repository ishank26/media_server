# Private Scaling Plan

This stack is private by default and aimed at one household or one user. Keep it that way until there is a specific reason to open access.

## Current local plan

- Run Docker Desktop on the Windows machine.
- Store app config and media data under `MEDIA_SERVER_ROOT`.
- Keep qBittorrent behind Gluetun/WireGuard.
- Bind web UIs to `127.0.0.1` so they only open from this machine.
- Back up `MEDIA_SERVER_ROOT\config` before Docker, drive, or app upgrades.

## Storage growth path

Start with:

```text
C:\MediaServer
```

Move to an external or dedicated drive before the internal disk becomes tight:

```text
E:\MediaServer
```

After copying the folder, update:

```env
MEDIA_SERVER_ROOT=E:/MediaServer
```

Keep the container paths unchanged inside the apps:

```text
/data/media/movies
/data/media/tv
/data/downloads/complete
/data/downloads/incomplete
```

## Private access options

Recommended order:

1. Localhost only: leave `APP_BIND_IP`, `JELLYFIN_BIND_IP`, and `QBITTORRENT_BIND_IP` as `127.0.0.1`.
2. Private LAN access: set only `JELLYFIN_BIND_IP` to the server's LAN IP for TVs or phones on the same network.
3. Remote private access: use a private overlay network such as WireGuard, Tailscale, or ZeroTier, then keep app bindings private.

Avoid public port forwarding for Radarr, Sonarr, Prowlarr, or qBittorrent. If Jellyfin must be reachable remotely, put it behind authenticated private networking or a hardened reverse proxy.

## VPN plan

The imported WireGuard config runs Gluetun in custom-provider mode:

```env
VPN_SERVICE_PROVIDER=custom
VPN_TYPE=wireguard
WIREGUARD_CONFIG_MODE=file
```

The full WireGuard profile is stored outside the repo:

```text
MEDIA_SERVER_ROOT\config\gluetun\wireguard\wg0.conf
```

For free VPN profiles, keep:

```env
VPN_PORT_FORWARDING=off
```

For long-term torrent performance, use a VPN plan that explicitly supports P2P and port forwarding, then regenerate the WireGuard profile and rerun:

```powershell
.\scripts\import-wireguard-config.ps1 -Source "C:\Path\To\new-wireguard.conf" -EnablePortForwarding
```

## When to move off the laptop

Move to a small dedicated box or NAS when any of these are true:

- The library is larger than the laptop can comfortably store.
- Multiple users stream at the same time.
- You need the server available while the laptop sleeps, travels, or reboots.
- Backups and drive health matter more than portability.

Keep Docker Compose for the first dedicated-host move. Consider Kubernetes or Swarm only after the single-host setup is no longer enough.

## Maintenance rhythm

- Weekly: check free disk space and Gluetun health.
- Monthly: run `docker compose pull` and restart during a quiet window.
- Before upgrades: run `.\scripts\backup-config.ps1`.
- After upgrades: run `.\scripts\check-vpn.ps1` before starting new downloads.
