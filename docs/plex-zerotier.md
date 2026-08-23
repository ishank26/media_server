# Legacy Plex Direct Streaming over ZeroTier

> **Retired and cleanup-only.** This stack standardizes on Tailscale for private remote access; use [mobile-access.md](mobile-access.md) for the active Seerr and Plex routes. `setup-zerotier-plex.ps1` now refuses activation and supports only `-Remove`, so a second private access plane cannot be enabled accidentally.

This is the preferred quick path for private remote Plex streaming when the server should stay off the public Internet.

ZeroTier is installed on the Windows host, not added to the Docker Compose stack. A Windows port-proxy listener is bound only to the host's ZeroTier IPv4 address and forwards that private traffic to the address where Plex is already published on the Windows host.

For the default private configuration that target is `127.0.0.1:32400`. If Plex is already intentionally bound to a concrete LAN address such as `192.168.68.53:32400`, the helper preserves that binding and forwards ZeroTier traffic to it instead.

```text
Remote Plex client
  |
  | ZeroTier private network
  v
Windows ZeroTier IP:32400
  |
  | Windows portproxy
  v
Existing PLEX_BIND_IP:32400
  |
  v
Plex container
```

No router port forwarding is required. The download/VPN path is not changed.

## 1. Install and join ZeroTier

Install ZeroTier on:

- the Windows media-server host;
- each phone, laptop, tablet, or other client that should stream Plex remotely.

Create or use a ZeroTier network, join all required devices to it, and authorize the devices in ZeroTier Central.

Wait until the Windows host has an active ZeroTier IPv4 address. The helper script can normally discover it automatically.

## 2. Start the media stack normally

Keep Plex bound to a concrete private address. Supported examples:

```env
PLEX_BIND_IP=127.0.0.1
```

or an intentional LAN binding such as:

```env
PLEX_BIND_IP=192.168.68.53
```

Do not use `PLEX_BIND_IP=0.0.0.0` for this setup.

Start the stack through the normal privacy-gated path:

```powershell
.\scripts\start.ps1
```

Confirm Plex works at its existing host address before continuing.

## 3. Enable the ZeroTier-only Plex listener

Open **PowerShell as Administrator** from the repository root and run:

```powershell
.\scripts\setup-zerotier-plex.ps1
```

The script:

1. reads the existing `PLEX_BIND_IP` from `.env` and verifies it is a concrete IPv4 address assigned to this host (loopback is also supported);
2. discovers the active ZeroTier IPv4 address;
3. creates a Windows `netsh interface portproxy` listener on only that ZeroTier address at TCP `32400`;
4. forwards to the existing Plex host binding without changing Docker Compose;
5. creates a Windows Firewall allow rule scoped to that exact local ZeroTier address and TCP port;
6. stores only the listener metadata under `MEDIA_SERVER_ROOT\config\plex-zerotier.json` so a later run can replace stale forwarding cleanly.

If the host has more than one ZeroTier IPv4 address, specify the intended address explicitly:

```powershell
.\scripts\setup-zerotier-plex.ps1 -ZeroTierIp 10.147.20.5
```

The script prints a private Plex URL similar to:

```text
http://10.147.20.5:32400/web
```

## 4. Advertise the ZeroTier address in Plex

In Plex Web on the server, open:

```text
Settings > Network > Show Advanced > Custom server access URLs
```

Add the private URL without `/web`, for example:

```text
http://10.147.20.5:32400
```

Keep the existing Docker `ADVERTISE_IP` behavior unchanged. The custom server URL gives Plex clients an additional private route without public router exposure.

Restart/reopen the Plex client after saving the setting.

## 5. Test direct playback

On a remote client:

1. connect ZeroTier;
2. confirm the client is joined to the same ZeroTier network;
3. open the private Plex URL printed by the helper script;
4. start a video;
5. inspect the Plex playback/dashboard details and confirm that the connection is **Direct**, not **Indirect/Relay**.

Because the ZeroTier address is not necessarily treated as a local LAN by Plex, also set the client Remote Streaming quality to **Maximum** or **Original** if you want full source quality.

Actual streaming bitrate is then primarily limited by the media-server Internet upload speed, the remote client's download speed, codec/client support, and any transcoding required by the media itself.

## Download/VPN isolation

This setup does **not** put qBittorrent, SABnzbd, Radarr, Sonarr, or Gluetun on ZeroTier.

qBittorrent continues to use:

```text
qBittorrent -> network_mode: service:gluetun -> Proton/WireGuard
```

Plex continues to use its separate `plex_net` Docker network and read-only media mounts. The helper only creates a host-level private listener that forwards to Plex's existing host-published address.

Run the existing containment/privacy tests normally after stack changes:

```powershell
.\scripts\test-containment.ps1
.\scripts\verify-privacy.ps1
```

## Remove ZeroTier Plex access

From an elevated PowerShell window:

```powershell
.\scripts\setup-zerotier-plex.ps1 -Remove
```

This removes the stored Plex port-proxy listener, the dedicated Windows Firewall rule, and the helper state file. It does not alter Plex data, Docker volumes, media, the existing Plex LAN binding, or the download VPN configuration.

Also remove the ZeroTier URL from Plex's **Custom server access URLs** if the private route is no longer wanted.

## Troubleshooting

If the private URL does not open, verify in this order:

```powershell
# Confirm Plex answers on the configured host binding
$plexIp = (Get-Content .env | Where-Object { $_ -match '^PLEX_BIND_IP=' }) -replace '^PLEX_BIND_IP=', ''
Test-NetConnection $plexIp -Port 32400

# Show Windows port-proxy listeners
netsh interface portproxy show v4tov4

# Confirm the ZeroTier address exists on this host
Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.InterfaceAlias -match 'ZeroTier' }
```

Also confirm the remote device is authorized in the same ZeroTier network. Do not solve a ZeroTier connectivity problem by changing `PLEX_BIND_IP` to `0.0.0.0` or by opening Plex on the router; those changes weaken the private-by-default design and are not required for this path.
