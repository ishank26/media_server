# Usenet with SABnzbd

This stack supports a separate Usenet download path alongside qBittorrent.

Use it only for content you are authorized to access and store.

## Architecture

```text
Seerr
  -> Radarr / Sonarr
  -> Prowlarr / Newznab indexer
  -> SABnzbd
  -> Usenet provider over TLS
  -> /data/downloads
  -> Radarr / Sonarr import
  -> Jellyfin
```

SABnzbd is isolated on the `usenet_control` Docker network with Radarr and Sonarr. Prowlarr and Seerr do not need direct access to SABnzbd.

The SABnzbd Web UI is loopback-bound by the repository default at:

```text
http://localhost:8081
```

Inside Docker, Radarr and Sonarr reach it at:

```text
http://sabnzbd:8080
```

## Network/privacy boundary

qBittorrent remains fail-closed through Gluetun. SABnzbd is intentionally **not** placed in the Gluetun network namespace in this initial integration because qBittorrent already owns port 8080 there and sharing the namespace would couple the two clients.

SABnzbd therefore uses ordinary Docker egress. Configure the Usenet provider connection with TLS/SSL. If policy requires the Usenet connection itself to traverse a VPN, use a separate reviewed design rather than weakening or overloading the qBittorrent/Gluetun namespace.

## First startup

Run:

```powershell
.\scripts\create-folders.ps1
.\scripts\start.ps1
```

Then open:

```text
http://localhost:8081
```

The LinuxServer SABnzbd container persists configuration under:

```text
C:\MediaServer\config\sabnzbd
```

and receives the shared download tree at:

```text
/data/downloads
```

## UsenetServer provider settings

For UsenetServer, configure SABnzbd with:

```text
Server:      news.usenetserver.com
Port:        563
SSL/TLS:     enabled
Username:    your UsenetServer username
Password:    your UsenetServer password
Connections: 10-15 initially; never exceed your account limit
```

UsenetServer documents SSL ports 563, 443, and 8080 and currently supports up to 20 simultaneous connections. Start below the maximum and increase only if useful.

Do not put the UsenetServer username/password into Prowlarr, Radarr, Sonarr, Seerr, Git, `.env`, issues, screenshots, or chat.

## SABnzbd folders

In SABnzbd, configure:

```text
Temporary Download Folder: /data/downloads/incomplete
Completed Download Folder: /data/downloads/complete
```

Because SABnzbd, Radarr, and Sonarr all see the same `/data/downloads` path, do not add Remote Path Mappings for this Docker deployment.

## SABnzbd categories

Create these categories in SABnzbd:

```text
radarr
sonarr
```

The category folders can remain blank so completed jobs remain under the configured Completed Download Folder and the *Arr application handles the final library import.

## SABnzbd API key

Find the SABnzbd API key under:

```text
Config -> General -> Security
```

Do not share the key. Radarr and Sonarr need it to manage their own jobs.

## Radarr download client

In Radarr:

```text
Settings -> Download Clients -> + -> SABnzbd
```

Use:

```text
Name:       SABnzbd
Host:       sabnzbd
Port:       8080
Use SSL:    No
API Key:    your SABnzbd API key
Category:   radarr
```

Click **Test**, then **Save**.

## Sonarr download client

In Sonarr:

```text
Settings -> Download Clients -> + -> SABnzbd
```

Use:

```text
Name:       SABnzbd
Host:       sabnzbd
Port:       8080
Use SSL:    No
API Key:    your SABnzbd API key
Category:   sonarr
```

Click **Test**, then **Save**.

The Docker-internal SABnzbd connection is plain HTTP because it stays inside the local Docker network; the provider-facing NNTP connection is the one that must use TLS.

## Prowlarr / NZB indexer

Prowlarr continues to synchronize the configured Newznab indexer into Radarr and Sonarr. It does not need direct SABnzbd access for the Seerr -> Radarr/Sonarr automation path.

After adding or changing an indexer, verify it appears in:

```text
Radarr -> Settings -> Indexers
Sonarr -> Settings -> Indexers
```

## Verification

After SABnzbd is configured, run:

```powershell
.\scripts\start.ps1
.\scripts\test-containment.ps1
.\scripts\test-backup-security.ps1
```

Expected additional containment checks include:

```text
[PASS] SAB_DOWNLOADS_RW
[PASS] SAB_FINAL_MEDIA_ABSENT
[PASS] RADARR_CAN_RESOLVE_SABNZBD
[PASS] SONARR_CAN_RESOLVE_SABNZBD
[PASS] PROWLARR_CANNOT_RESOLVE_SABNZBD
[PASS] SEERR_CANNOT_RESOLVE_SABNZBD
```

The backup test intentionally excludes `sabnzbd.ini` because it contains the Usenet provider credentials and SAB API keys. After a sanitized restore, reconfigure SABnzbd locally.
