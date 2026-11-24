# Usenet with SABnzbd

This stack supports separate Usenet download paths alongside qBittorrent.

Use it only for content you are authorized to access and store.

## Architecture

```text
Movies / TV
Seerr
  -> Radarr / Sonarr
  -> Prowlarr / Newznab indexer
  -> SABnzbd
  -> Usenet provider over TLS
  -> /data/downloads
  -> Radarr / Sonarr import
  -> Jellyfin / Plex

Books
Bindery
  -> directly configured Newznab book indexer
  -> SABnzbd
  -> Usenet provider over TLS
  -> /data/downloads
  -> Bindery import
  -> /data/media/books
```

SABnzbd joins two narrowly scoped Docker networks:

- `usenet_control` with Radarr and Sonarr;
- `book_usenet` with Bindery.

Prowlarr and both Seerr instances do not need direct access to SABnzbd. Bindery does not join `usenet_control`; it reaches SABnzbd only through `book_usenet`.

The SABnzbd Web UI is loopback-bound by the repository default at:

```text
http://localhost:8081
```

Inside Docker, Radarr, Sonarr, and Bindery reach it at:

```text
http://sabnzbd:8080
```

## Network/privacy boundary

qBittorrent remains fail-closed through Gluetun. SABnzbd is intentionally **not** placed in the Gluetun network namespace because that would couple the two clients and weaken the current isolation model.

SABnzbd therefore uses ordinary Docker egress. Configure the Usenet provider connection with TLS/SSL. If policy requires the Usenet connection itself to traverse a VPN, use a separate reviewed design rather than weakening or overloading the qBittorrent/Gluetun namespace.

Bindery can also send Torznab results to qBittorrent through the dedicated `download_control` network. It reaches the qBittorrent Web API at `http://gluetun:8080`; torrent traffic still exits only through Gluetun.

## First startup

For native Debian, use the reviewed protected release's `sab-onboard` command
from the trusted root shell; follow [Linux onboarding](linux-debian.md#sabnzbd-first-run-onboarding).
It admits only an empty SAB configuration and starts SAB alone while preserving
running Plex, Jellyfin and ARR apps. Keep the queue paused and schedules, RSS,
watched-folder ingestion and test downloads disabled throughout setup. Existing
SAB state is refused and retained. Provider and indexer settings are entered
locally, after authentication and storage guards are configured.

For the legacy Windows deployment, run:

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

UsenetServer documents SSL ports 563, 443, and 8080 and supports multiple simultaneous connections. Start below your account maximum and increase only if useful.

Do not put the UsenetServer username/password into Prowlarr, Bindery, Radarr, Sonarr, Seerr, Git, `.env`, issues, screenshots, or chat.

## SABnzbd folders

In SABnzbd, configure:

```text
Temporary Download Folder: /data/downloads/incomplete
Completed Download Folder: /data/downloads/complete
```

SABnzbd, Radarr, Sonarr, and Bindery all see the same `/data/downloads` path in this repository. Do not add Remote Path Mappings for this Docker deployment.

Native Debian requires **at least 100 GiB** (or the configured higher reserve)
for both the incomplete and complete free-space guards. The legacy Windows
deployment uses a 10 GiB guard. Enable full-disk auto-resume; a guard-triggered
queue can recover after sufficient capacity is restored. Large downloads can
require additional temporary unpacking space.

## SABnzbd categories

Create these categories in SABnzbd:

```text
radarr
sonarr
books
```

The category folders can remain blank so completed jobs stay under the configured Completed Download Folder. Radarr, Sonarr, or Bindery then performs the final library import for its own media type.

## SABnzbd API key

Find the SABnzbd API key under:

```text
Config -> General -> Security
```

Do not share the key. Radarr, Sonarr, and Bindery need it to manage their own jobs.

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

## Bindery download client

Configure Bindery as documented in [books.md](books.md):

```text
Host:       sabnzbd
Port:       8080
Use SSL:    No
API Key:    your SABnzbd API key
Category:   books
```

The Docker-internal SABnzbd connections are plain HTTP because they stay inside private Docker networks; the provider-facing NNTP connection is the one that must use TLS.

## Prowlarr / NZB indexer

Prowlarr continues to synchronize configured Newznab indexers into Radarr and Sonarr. It does not need direct SABnzbd access for the Seerr -> Radarr/Sonarr automation path.

For the initial book release, configure a compatible Newznab book indexer directly in Bindery instead of broadening Docker network access between Bindery and Prowlarr.

After adding or changing a movie/TV indexer, verify it appears in:

```text
Radarr -> Settings -> Indexers
Sonarr -> Settings -> Indexers
```

## Verification

After SABnzbd and Bindery are configured, run:

```powershell
.\scripts\start.ps1
.\scripts\test-containment.ps1
.\scripts\test-backup-security.ps1
```

Expected SAB/Bindery containment evidence includes:

```text
[PASS] SAB_DOWNLOADS_RW
[PASS] SAB_FINAL_MEDIA_ABSENT
[PASS] SAB_BOOK_LIBRARY_ABSENT
[PASS] RADARR_CAN_RESOLVE_SABNZBD
[PASS] SONARR_CAN_RESOLVE_SABNZBD
[PASS] SAB_CAN_RESOLVE_BINDERY
[PASS] PROWLARR_CANNOT_RESOLVE_SABNZBD
[PASS] PROWLARR_CANNOT_RESOLVE_BINDERY
[PASS] SEERR_CANNOT_RESOLVE_SABNZBD
[PASS] SEERR_CANNOT_RESOLVE_BINDERY
```

The backup test intentionally excludes `sabnzbd.ini` because it contains provider credentials/API keys and excludes Bindery's complete secret-bearing config tree. After a sanitized restore, reconfigure SABnzbd and Bindery locally unless their secret-bearing configuration was restored from a separately protected backup.
