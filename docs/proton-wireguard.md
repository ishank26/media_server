# Proton VPN WireGuard Setup

This guide is for this repo's setup:

```text
Windows laptop
Docker Desktop
Gluetun
Proton VPN
qBittorrent behind Gluetun
Radarr / Sonarr / Prowlarr / Jellyfin outside the VPN
```

## Recommended Proton settings

When generating the Proton manual WireGuard configuration, use these settings:

| Proton option | Recommended value |
| --- | --- |
| Protocol | WireGuard |
| Platform / device | Linux, Router, or Generic WireGuard |
| Country | United States, or your nearest country |
| Server type | P2P-capable server if Proton shows this option |
| Port forwarding | Enabled only if your plan supports it |
| NetShield | Off for first setup |
| Moderate NAT | Off for first setup |
| VPN Accelerator | On, if available |

## Recommended setup for a full `.conf` file

Use the import script:

```powershell
.\scripts\import-wireguard-config.ps1 -Source "C:\Path\To\wireguard.conf"
```

This copies the full profile to:

```text
C:\MediaServer\config\gluetun\wireguard\wg0.conf
```

and configures Gluetun in custom-provider WireGuard mode. This keeps the private key out of the repo `.env` file. The import helper removes IPv6 values from `Address`, `AllowedIPs`, and `DNS` entries because the current security baseline is intentionally IPv4-only.

## Legacy Proton-provider mode

Download the generated WireGuard `.conf` file and open it in Notepad.

You should see a section like this:

```ini
[Interface]
PrivateKey = xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx=
Address = 10.x.x.x/32
DNS = 10.x.x.x

[Peer]
PublicKey = ...
Endpoint = ...
AllowedIPs = 0.0.0.0/0, ::/0
```

If you choose Proton-provider mode instead of the full-config import, copy only this value:

```ini
PrivateKey = xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx=
```

Paste only the key value into `.env`:

```env
WIREGUARD_PRIVATE_KEY=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx=
```

Do not paste the words `PrivateKey =`.

## Recommended `.env` values

For full-config mode, start with:

```env
VPN_SERVICE_PROVIDER=custom
VPN_TYPE=wireguard
WIREGUARD_CONFIG_MODE=file
SERVER_COUNTRIES=
VPN_PORT_FORWARDING=off
```

For Proton-provider mode, start with:

```env
VPN_SERVICE_PROVIDER=protonvpn
VPN_TYPE=wireguard
WIREGUARD_PRIVATE_KEY=your_private_key_here
SERVER_COUNTRIES=United States
VPN_PORT_FORWARDING=off
```

Keep the server selection simple at first. Use only `SERVER_COUNTRIES` until the VPN connects successfully. Enable port forwarding only if your VPN plan supports it.

Do not configure `FIREWALL_OUTBOUND_SUBNETS` for the Gluetun/qBittorrent namespace. Radarr and Sonarr reach qBittorrent over Docker networking at `gluetun:8080`; broad physical-LAN egress is intentionally excluded from the privacy boundary.

## Optional server filters

After the basic setup works, you can narrow the Proton server selection if needed.

In `.env`:

```env
SERVER_CITIES=New York
# or
SERVER_HOSTNAMES=node-us-123.protonvpn.net
```

Then uncomment the matching lines in `docker-compose.yml`:

```yaml
# - SERVER_CITIES=${SERVER_CITIES}
# - SERVER_HOSTNAMES=${SERVER_HOSTNAMES}
```

Do not enable both city and hostname filters unless you know they match.

## Start and verify

Start the stack:

```powershell
.\scripts\start.ps1
```

Check Gluetun logs:

```powershell
.\scripts\logs.ps1 gluetun
```

Then run the VPN route check:

```powershell
.\scripts\check-vpn.ps1
```

Also follow [vpn-verification.md](vpn-verification.md) to confirm Gluetun health, `tun0`, the shared network namespace, explicit IPv6 disablement, and absence of a LAN egress exception.

## Common problems

### Gluetun says authentication failed

Check that `WIREGUARD_PRIVATE_KEY` contains only the key value from the Proton `.conf` file when using legacy provider mode.

Do not use your normal Proton account password as the WireGuard private key.

### No matching servers found

Remove optional filters first:

```env
SERVER_COUNTRIES=United States
# SERVER_CITIES=...
# SERVER_HOSTNAMES=...
```

Then restart:

```powershell
.\scripts\stop.ps1
.\scripts\start.ps1
```

### qBittorrent does not open

qBittorrent is exposed through Gluetun at:

```text
http://localhost:8080
```

If it does not open, check:

```powershell
.\scripts\logs.ps1 gluetun
.\scripts\logs.ps1 qbittorrent
```

Confirm Gluetun is healthy and that the qBittorrent Web UI is bound/published on the expected loopback port. Do not add a LAN firewall bypass to repair this path.

## Security reminders

- Do not commit `.env`.
- Do not share the WireGuard private key.
- Do not paste VPN keys into GitHub issues.
- Prefer the full-config import so private WireGuard material stays outside the repo.
