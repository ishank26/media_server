# Private Mobile Requests and Plex Streaming with Tailscale

This stack uses Seerr as the phone-friendly request/discovery UI for movies and TV. The primary Seerr instance talks to Jellyfin, Radarr, and Sonarr over Docker application networks and does not join the Gluetun/qBittorrent download network.

A separate Plex-specific Seerr instance is available locally on port 5056; see [plex-seerr.md](plex-seerr.md). Tailscale is the standard private remote-access plane for this stack. Do not enable the optional ZeroTier route alongside it.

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
Seerr (Jellyfin)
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

After the normal privacy gate passes, open the primary Seerr locally at:

```text
http://localhost:5055
```

The Seerr port follows `APP_BIND_IP`. Keep `APP_BIND_IP=127.0.0.1` when using Tailscale Serve so the request UI is not exposed directly on the LAN.

## 2. Configure Seerr

Complete the first-run setup in the primary Seerr UI.

Use the internal Docker service addresses:

```text
Jellyfin: http://jellyfin:8096
Radarr:   http://radarr:7878
Sonarr:   http://sonarr:8989
```

Use the Radarr and Sonarr API keys from each application's Settings > General page.

Keep Radarr and Sonarr configured to send torrent downloads to qBittorrent at:

```text
Host: gluetun
Port: 8080
```

Do not configure Seerr to talk directly to qBittorrent or SABnzbd.

## 3. Validate containment

Run:

```powershell
.\scripts\test-containment.ps1
```

The primary Seerr checks should confirm that it can resolve Jellyfin/Radarr/Sonarr but cannot resolve Gluetun, SABnzbd, Plex, or Bindery. The Plex-specific Seerr has its own complementary checks documented in [plex-seerr.md](plex-seerr.md).

## 4. Install Tailscale

Install Tailscale on the Windows media-server host and on the phone, then sign both devices into the same tailnet.

Do not use Tailscale Funnel for this stack. Funnel is public Internet exposure; the intended design here is tailnet-only access.

## 5. Publish only the primary Seerr to the tailnet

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

Do not publish qBittorrent, Radarr, Sonarr, Prowlarr, SABnzbd, Bindery, Plex admin endpoints, or Gluetun control endpoints directly to the Internet.

## 6. Plex Direct streaming on the same tailnet

Keep Plex bound to its configured private host address, then add a raw TCP Tailscale Serve forwarder. This is tailnet-only and preserves Plex's native protocol for Direct streaming:

```powershell
$plexIp = (Get-Content .env | Where-Object { $_ -match '^PLEX_BIND_IP=' }) -replace '^PLEX_BIND_IP=', ''
tailscale serve --bg --tcp=32400 "tcp://${plexIp}:32400"
```

Verify both the Seerr HTTPS route and the Plex TCP forwarder:

```powershell
.\scripts\test-tailscale-access.ps1
```

`start.ps1` reconciles the current tailnet address into Plex's **Custom server access URLs**, removes stale `100.x.x.x:32400` Tailscale entries, and preserves unrelated URLs. It also enables event-driven scans plus a 30-minute periodic scan fallback. If Tailscale is unavailable, startup still enforces the local/LAN Plex scan policy and remains usable; only remote Plex reconciliation is degraded. Validate with `scripts/test-plex-library-policy.ps1`, then test from a Tailscale-connected client. Playback should report **Direct** rather than Indirect/Relay when codec and bandwidth allow it.

Do not use Tailscale Funnel, a router port-forward, or `PLEX_BIND_IP=0.0.0.0` for this path.

## 7. Plex-specific Seerr mobile access

The second request UI runs locally at:

```text
http://localhost:5056
```

It is not automatically added to Tailscale Serve. Validate Plex and the second Seerr locally first. If you later want both request UIs on the phone, add a deliberate tailnet-only Serve route for port 5056 rather than replacing the current route blindly or enabling Funnel.

## 8. Request flow

From the phone:

1. Open the primary Seerr tailnet URL.
2. Search for an authorized movie or TV title.
3. Submit the request.
4. Seerr sends the request to Radarr or Sonarr.
5. Radarr/Sonarr use their configured index/search sources and send an eligible download to the configured download client.
6. qBittorrent downloads only through the Gluetun/WireGuard namespace; SABnzbd uses its separately configured provider TLS path.
7. Radarr/Sonarr import completed files into the media library.
8. Jellyfin and Plex scan their read-only views of the final media library.

## Books

Books stay separate from the movie/TV Seerr workflow. Bindery provides the book discovery/acquisition UI locally at:

```text
http://localhost:8787
```

Bindery uses SABnzbd over its dedicated `book_usenet` Docker network and imports completed books into `/data/media/books`; see [books.md](books.md).

Keep Bindery loopback-only during initial Windows validation. After the book flow and containment tests pass, private phone access may be added deliberately with a tailnet-only Tailscale Serve route for `localhost:8787`. Inspect `tailscale serve status` before changing routes so an existing Seerr route is not accidentally replaced. Do not use Funnel or router port forwarding for Bindery.
