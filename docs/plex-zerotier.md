# Plex Direct Streaming over ZeroTier

This is the preferred quick path for private remote Plex streaming when the server should stay off the public Internet.

The existing Docker design is intentionally preserved:

```text
Plex container -> 127.0.0.1:32400 on the Windows host
qBittorrent     -> Gluetun/WireGuard only
```

ZeroTier is installed on the Windows host, not added to the Docker Compose stack. A Windows port-proxy listener is bound only to the host's ZeroTier IPv4 address and forwards that private traffic to Plex on `127.0.0.1:32400`.

```text
Remote Plex client
  |
  | ZeroTier private network
  v
Windows ZeroTier IP:32400
  |
  | Windows portproxy
  v
127.0.0.1:32400
  |
  v
Plex container
```

No router port forwarding is required. Plex remains loopback-only in Docker, and the download/VPN path is not changed.

## 1. Install and join ZeroTier

Install ZeroTier on:

- the Windows media-server host;
- each phone, laptop, tablet, or other client that should stream Plex remotely.

Create or use a ZeroTier network, join all required devices to it, and authorize the devices in ZeroTier Central.

Wait until the Windows host has an active ZeroTier IPv4 address. The helper script can normally discover it automatically.

## 2. Start the media stack normally

Keep the repo's Plex binding private:

```env
PLEX_BIND_IP=127.0.0.1
```

Start the stack through the normal privacy-gated path:

```powershell
.\scripts\start.ps1
```

Confirm Plex works locally first:

```text
http://localhost:32400/web
```

## 3. Enable the ZeroTier-only Plex listener

Open **PowerShell as Administrator** from the repository root and run:

```powershell
.\scripts\setup-zerotier-plex.ps1
```

The script:

1. verifies that Plex is still configured with `PLEX_BIND_IP=127.0.0.1`;
2. discovers the active ZeroTier IPv4 address;
3. creates a Windows `netsh interface portproxy` listener on only that address at TCP `32400`;
4. creates a Windows Firewall allow rule scoped to that exact local ZeroTier address and TCP port;
5. stores only the listener metadata under `MEDIA_SERVER_ROOT\config\plex-zerotier.json` so a later run can replace stale forwarding cleanly.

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

Keep the existing Docker `ADVERTISE_IP`/loopback behavior unchanged. The custom server URL gives Plex clients an additional private route without making the container listen on the LAN or public Internet.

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

Plex continues to use its separate `plex_net` Docker network and read-only media mounts. The helper only creates a host-level private listener that terminates on Plex's existing loopback port.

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

This removes the stored Plex port-proxy listener, the dedicated Windows Firewall rule, and the helper state file. It does not alter Plex data, Docker volumes, media, or the download VPN configuration.

Also remove the ZeroTier URL from Plex's **Custom server access URLs** if the private route is no longer wanted.

## Troubleshooting

If the private URL does not open, verify in this order:

```powershell
# Plex must still answer locally
Test-NetConnection 127.0.0.1 -Port 32400

# Show Windows port-proxy listeners
netsh interface portproxy show v4tov4

# Confirm the ZeroTier address exists on this host
Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.InterfaceAlias -match 'ZeroTier' }
```

Also confirm the remote device is authorized in the same ZeroTier network. Do not solve a ZeroTier connectivity problem by changing `PLEX_BIND_IP` to `0.0.0.0` or by opening Plex on the router; those changes weaken the private-by-default design and are not required for this path.
