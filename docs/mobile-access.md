# Private Mobile Requests with Seerr and Tailscale

This stack uses Seerr as the phone-friendly request/discovery UI for movies and TV. Seerr talks to Jellyfin, Radarr, and Sonarr over Docker application networks and does not join the Gluetun/qBittorrent download network.

Use the stack only for media you own, public-domain/Creative Commons media, personal media, or content you otherwise have rights to access and store.

## Architecture

```text
Phone
  |
  | Tailscale (private tailnet)
  v
Windows host: Tailscale Serve
  |
  | http://127.0.0.1:5055
  v
Seerr
  +--> Jellyfin: http://jellyfin:8096
  +--> Radarr:    http://radarr:7878
  +--> Sonarr:    http://sonarr:8989

Radarr/Sonarr --> qBittorrent at gluetun:8080 --> Gluetun/WireGuard
```

Seerr has no media or download volume mounts and is not connected to `download_control`, so it cannot directly address Gluetun/qBittorrent.

## 1. Update and start the stack

From the repository root:

```powershell
.\scripts\create-folders.ps1
.\scripts\start.ps1
```

After the normal privacy gate passes, open Seerr locally at:

```text
http://localhost:5055
```

The Seerr port follows `APP_BIND_IP`. Keep `APP_BIND_IP=127.0.0.1` when using Tailscale Serve so the request UI is not exposed directly on the LAN.

## 2. Configure Seerr

Complete the first-run setup in the Seerr UI.

Use the internal Docker service addresses:

```text
Jellyfin: http://jellyfin:8096
Radarr:   http://radarr:7878
Sonarr:   http://sonarr:8989
```

Use the Radarr and Sonarr API keys from each application's Settings > General page.

Keep Radarr and Sonarr configured to send downloads to qBittorrent at:

```text
Host: gluetun
Port: 8080
```

Do not configure Seerr to talk directly to qBittorrent.

## 3. Validate containment

Run:

```powershell
.\scripts\test-containment.ps1
```

The Seerr-specific checks should confirm that Seerr can resolve Jellyfin/Radarr/Sonarr but cannot resolve Gluetun.

## 4. Install Tailscale

Install Tailscale on the Windows media-server host and on the phone, then sign both devices into the same tailnet.

Do not use Tailscale Funnel for this stack. Funnel is public Internet exposure; the intended design here is tailnet-only access.

## 5. Publish only Seerr to the tailnet

On the Windows host, run:

```powershell
tailscale serve --bg localhost:5055
```

Then inspect the generated tailnet URL:

```powershell
tailscale serve status
```

Open the HTTPS URL shown by Tailscale from the phone while Tailscale is connected. Add that page to the phone home screen if desired.

To remove the Serve configuration:

```powershell
tailscale serve reset
```

Do not publish qBittorrent, Radarr, Sonarr, Prowlarr, or Gluetun control endpoints directly to the Internet.

## 6. Request flow

From the phone:

1. Open the Seerr tailnet URL.
2. Search for an authorized movie or TV title.
3. Submit the request.
4. Seerr sends the request to Radarr or Sonarr.
5. Radarr/Sonarr use their configured index/search sources and send an eligible download to qBittorrent.
6. qBittorrent downloads only through the Gluetun/WireGuard namespace.
7. Radarr/Sonarr import completed files into the media library.
8. Jellyfin scans and serves the imported media.

## Books

Seerr manages movie/TV requests through Radarr and Sonarr. The current stack does not include a book manager. Add books as a separate feature rather than mixing book automation into the movie/TV workflow.
