# Validation evidence matrix

This is the sanitized acceptance record for the Windows + Docker Desktop integration host on 2026-08-23. It intentionally records blocked or unrun checks as such; an unrun check is never represented as PASS.

## Current operating state

- Windows volume containing `MEDIA_SERVER_ROOT`: approximately 18.7 GiB free of 932.8 GiB; policy reserve: 200 GiB.
- Overall state: `DEGRADED` / `LOW_STORAGE`.
- SABnzbd queue: paused. qBittorrent new-torrent admission: paused. No active incomplete qBittorrent torrents were present.
- No media, downloads, queues, tracker settings, or credentials were deleted or reset during this validation.

## Evidence

| Invariant | Authoritative check | Result | Classification / boundary |
| --- | --- | --- | --- |
| Docker Compose topology | `docker compose config --quiet` | PASS | Current Compose is valid. |
| WSL2/Docker Desktop runtime | `wsl --status`, `docker version`, and `docker ps` | PASS | WSL default version is 2; Docker Engine 29.6.1 and all declared containers were running. |
| Docker Desktop service state | `scripts/start.ps1 -SkipPrivacyVerification` | PASS | Containers remained running; the newly added qBittorrent storage guard executed. This intentionally did not rerun the unrelated full kill-switch suite. |
| qBittorrent/Gluetun privacy | `scripts/verify-privacy.ps1` earlier in this integration session | PASS | Full namespace, kill-switch, DNS, WebUI, and recovery suite passed before the storage/Arr/Plex-only changes. |
| qBittorrent admission at low storage | `scripts/test-qbittorrent-storage-guard.ps1 -MinimumFreeGiB 200` | PASS | Canonical paths have no drift; new admission is stopped and there are no active incomplete torrents. Completed/seeding work is not selected by the guard. |
| SABnzbd disk safety | `scripts/test-sabnzbd-storage-policy.ps1 -MinimumDownloadFreeGiB 200` | PASS | Both temporary-download and completed/unpack guards are at least 200 GiB; full-disk recovery is enabled; queue is paused. |
| Host degraded reporting | `scripts/monitor-host.ps1 -Json -MinimumFreeGiB 200 -FailOnLowDisk` | PASS (expected exit 2) | Reports `diskState=LOW_STORAGE` and `stackState=DEGRADED`. |
| Cross-service operational reporting | `scripts/monitor-media-stack.ps1 -Json -MinimumFreeGiB 200 -FailOnDegraded` | PASS (expected exit 2) | Disk is degraded while Gluetun/tun0, qB admission pause, SAB pause, Plex, and Tailscale TCP forwarding are ready. |
| Storage readiness | `scripts/test-storage-readiness.ps1` at 200 GiB / 1 GiB | FAIL-CLOSED / PASS | Correctly refuses the 200-GiB threshold and confirms all paths share one Windows volume at the non-policy diagnostic threshold. |
| Arr request-to-import contract | `scripts/test-arr-policy.ps1` | PASS | Prowlarr full-sync, search-capable indexers, completed handling, hardlinks, import free-space checks, non-upgrading HD-or-better profiles, and both qBittorrent + SABnzbd clients/categories for Radarr and Sonarr. |
| Arr-to-qBittorrent reachability | Radarr and Sonarr download-client connection tests | PASS | Both use the Gluetun service endpoint; protected credentials were used only in process and not emitted. |
| Plex library and private URL policy | `scripts/test-plex-library-policy.ps1` | PASS | Docker Plex identity, exact movie/TV roots, event+periodic scans, current Tailscale custom URL, and no stale `100.x.x.x:32400` entries. |
| Tailnet access | `scripts/test-tailscale-access.ps1` | PASS | Tailnet running; Seerr HTTPS Serve and Plex TCP forward configured and responding. |
| Image policy | `scripts/test-image-pinning.ps1` | PASS | Gluetun and qBittorrent use documented immutable digests; remaining image pinning debt is documented in `container-versions.md`. |
| Backup secrecy | `scripts/test-backup-security.ps1` earlier in this integration session | PASS | Sanitized backup excludes external secrets, SABnzbd and Bindery secret-bearing configuration, and live Seerr logs. |
| Network/mount containment | `scripts/test-containment.ps1` and `scripts/test-monitoring-containment.ps1` earlier in this integration session | PASS | Download, library, book, monitoring, and Docker-socket boundaries were validated. |

## Deliberately unclaimed behavior

| Area | Status | Why / required next evidence |
| --- | --- | --- |
| Real torrent or Usenet download, import, and throughput classification | BLOCKED by storage | The 200-GiB safety reserve is not met. Do not resume queues, force downloads, lower the guard, or create a synthetic large job. After capacity is restored, use one small authorized item and classify any poor rate as NETWORK, VPN, PORT FORWARDING, TRACKER, SWARM, QBITTORRENT, DISK, CPU, MEMORY, DOCKER/WSL, or QUEUE from the relevant live metrics. |
| qBittorrent storage-guard recovery | BLOCKED by storage | Recovery is designed to restore the prior admission setting and resume only guard-tagged incomplete torrents, but it must be witnessed only after the real 200-GiB threshold is met. Simulating recovery by lowering the live threshold would weaken the current safety policy. |
| Proton forwarded-port synchronization | NOT APPLICABLE / BLOCKED by provider profile | Port forwarding is explicitly disabled. The kill-switch remains fail-closed; do not enable forwarding until a compatible Proton profile has been verified, then run the existing port-sync contract and live forwarded-port check. |
| Private-tracker announce, ratio, H&R, and swarm health | BLOCKED by authorized tracker activity | No live private-torrent tracker job was exercised. Do not manufacture tracker traffic or alter ratio/seeding rules. |
| Seerr remote authenticated request | BLOCKED by user-owned tailnet account and authorized title | Tailnet routing is proven, but submitting a real request requires an authorized remote client and a title the operator is entitled to obtain. |
| Plex remote Direct playback | BLOCKED by external client | The TCP forward and server policy are proven locally. Confirm **Direct** (not Indirect/Relay) from a separate authorized Tailscale-connected Plex client using existing media. |
| Bindery search → indexer → SAB → import → metadata/library | BLOCKED by Bindery/indexer credentials and storage | Container isolation, mount mapping, SAB `books` category, and secret backup boundary are proven; no book acquisition was run. |
| WSL restart persistence | BLOCKED by disruptive host action | Docker Desktop and the current Compose runtime are healthy. A full WSL/Docker Desktop restart was not performed because it would interrupt healthy services and does not address the active low-storage incident. |
