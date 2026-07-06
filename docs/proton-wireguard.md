# Proton VPN WireGuard Setup

This guide is for this repo's setup:

```text
Windows laptop
Docker Desktop
Gluetun
Proton VPN Plus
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
| Port forwarding | Enabled |
| NetShield | Off for first setup |
| Moderate NAT | Off for first setup |
| VPN Accelerator | On, if available |

## Recommended setup for a full `.conf` file

Use the import script:

```powershell
.\scripts\import-wireguard-config.ps1 -Source "C:\Users\neo\Downloads\media_server_wireguard-US-FREE-57.conf"
```

This copies the full profile to:

```text
C:\MediaServer\config\gluetun\wireguard\wg0.conf
```

and configures Gluetun in custom-provider WireGuard mode. This keeps the private key out of the repo `.env` file.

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

## Common problems

### Gluetun says authentication failed

Check that `WIREGUARD_PRIVATE_KEY` contains only the key value from the Proton `.conf` file.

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

Also confirm your `.env` has the correct LAN subnet:

```env
LAN_SUBNET=192.168.1.0/24
```

If your laptop IP is `192.168.0.x`, use:

```env
LAN_SUBNET=192.168.0.0/24
```

## Security reminders

- Do not commit `.env`.
- Do not share the WireGuard private key.
- Do not paste VPN keys into GitHub issues.
- Back up `.env` in a password manager or other secure location.
