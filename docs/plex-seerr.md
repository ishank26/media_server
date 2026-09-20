# Plex + Seerr

This stack runs Jellyfin and Plex side by side. Seerr currently supports one media-server type per instance, so the stack uses two independent Seerr instances:

```text
Seerr (Jellyfin)  http://localhost:5055
  +--> Jellyfin   http://jellyfin:8096
  +--> Radarr     http://radarr:7878
  +--> Sonarr     http://sonarr:8989

Seerr (Plex)      http://localhost:5056
  +--> Plex       http://plex:32400
  +--> Radarr     http://radarr:7878
  +--> Sonarr     http://sonarr:8989
```

The two Seerr containers use separate config directories and separate media-server networks. They can share the same Radarr and Sonarr instances because requests ultimately manage the same movie/TV libraries.

Use this stack only for media you own, public-domain/Creative Commons media, personal media, or content you otherwise have rights to access and store.

## 1. Update and start

From the repository root:

```powershell
git switch feat/seerr-mobile-requests
git pull
.\scripts\create-folders.ps1
docker compose config --quiet
.\scripts\start.ps1
```

The Plex image is pinned to an explicit official Plex Media Server version and immutable multi-platform digest. The existing Seerr image remains pinned to its existing version/digest.

## 2. Plex first-run setup

Open on the Windows host:

```text
http://localhost:32400/web
```

Sign in to the Plex account you want to own the server and complete the normal server setup. The Compose file intentionally does not store a `PLEX_CLAIM` token or Plex account credential in Git or `.env`.

Create these Plex libraries:

```text
Movies
Folder: /data/media/movies

TV Shows
Folder: /data/media/tv
```

The media mounts are read-only inside Plex. Radarr and Sonarr remain responsible for writing/importing final media.

The stack publishes Plex's primary TCP port `32400` plus the four GDM UDP discovery ports (`32410`, `32412`, `32413`, and `32414`), all bound to the explicit `PLEX_BIND_IP` address. The default remains loopback-only through `PLEX_BIND_IP=127.0.0.1`; using a concrete LAN address permits local TV discovery without exposing Plex on every interface. DLNA ports and router port forwarding remain disabled. Do not enable public exposure merely to make Seerr connectivity work; Seerr reaches Plex directly over `plex_net`.

## 3. Configure the Plex Seerr instance

Open:

```text
http://localhost:5056
```

Complete first-run setup using Plex. If Seerr asks for manual Plex connection details, use:

```text
Hostname: plex
Port:     32400
SSL:      off
```

If a Web App URL is optional, leave it blank initially so Seerr can use the normal Plex web behavior.

After the Plex connection succeeds, sync/select the Plex movie and TV libraries.

Configure Radarr in this Seerr instance with:

```text
Hostname:    radarr
Port:        7878
SSL:         off
Root folder: /data/media/movies
```

Configure Sonarr with:

```text
Hostname:    sonarr
Port:        8989
SSL:         off
Root folder: /data/media/tv
Series type: Standard
```

Use the existing Radarr/Sonarr API keys from those applications. Do not paste those keys into tickets, chat, screenshots, or Git.

The Plex Seerr instance must not be configured to talk directly to qBittorrent or SABnzbd. Radarr/Sonarr own download-client selection.

## 4. Existing Jellyfin Seerr stays unchanged

The existing instance remains at:

```text
http://localhost:5055
```

and continues to use:

```text
Jellyfin: http://jellyfin:8096
Radarr:   http://radarr:7878
Sonarr:   http://sonarr:8989
```

Do not switch that instance from Jellyfin to Plex; the second instance exists specifically to keep both media servers available without replacing the working Jellyfin integration.

## 5. Windows Plex config storage

Plex's official Docker documentation warns against storing `/config` on a Windows-host bind mount because Plex's database expects filesystem locking that Docker Desktop's Windows sharing path does not reliably provide.

For that reason this Compose file uses Docker named volumes:

```text
plex_config    -> /config
plex_transcode -> /transcode
```

The movie/TV media remains on the existing Windows-backed media folders because those are ordinary media files rather than Plex's live database.

Important consequences:

- `scripts/backup-config.ps1` does not include `plex_config`;
- `docker compose down` preserves the named volumes;
- `docker compose down -v` deletes them and therefore can destroy Plex configuration/database state;
- back up Plex's named volume separately if Plex configuration becomes important to disaster recovery.

## 6. Validate containment

Run:

```powershell
.\scripts\test-containment.ps1
```

The Plex-specific checks should prove:

```text
PLEX_MEDIA_READ_ONLY
SEERR_CANNOT_RESOLVE_PLEX
SEERR_PLEX_CAN_RESOLVE_REQUIRED_APPS
SEERR_PLEX_CANNOT_RESOLVE_DOWNLOAD_CLIENTS
SEERR_PLEX_CANNOT_RESOLVE_JELLYFIN
PLEX_ISOLATED_FROM_ARR_AND_DOWNLOADS
```

The existing qBittorrent/Gluetun privacy suite remains authoritative for the torrent path and must still pass through normal `start.ps1`.

## 7. Mobile access

The existing Tailscale Serve configuration for `localhost:5055` continues to publish only the Jellyfin Seerr instance to the tailnet. The new Plex Seerr instance at `localhost:5056` is intentionally not added to Tailscale automatically.

Keep it that way until the local Plex + Seerr integration is validated. If both request UIs should be available from the phone later, add a deliberate tailnet-only Serve route rather than enabling Tailscale Funnel or router port forwarding.
