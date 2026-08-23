# PR #27 acceptance evidence

This sanitized record covers the Windows + Docker Desktop host on 2026-08-23. A check is never represented as passing unless it was run; blocked external/client actions remain blocked.

## Current state

- Free space on the `MEDIA_SERVER_ROOT` volume: approximately 12.4 GiB; production reserve: 200 GiB.
- One explicit, nonpersistent 5 GiB abort floor was used only for bounded legal torrent acceptance tests. The real 200 GiB production guard was restored and verified after every transition.
- qBittorrent admission is stopped at the production threshold and SABnzbd's unrelated queue remains paused. No large queued job was resumed.
- The legal low-quality test movie is retained in the Radarr library, assigned the normal HD profile, and unmonitored so it cannot trigger a future grab.

## PASS / FAIL / BLOCKED matrix

| Area | Result | Authoritative validation / evidence |
| --- | --- | --- |
| Docker / WSL runtime and Compose | PASS | `docker compose config --quiet`; normal `scripts/start.ps1`; every declared container running and Gluetun healthy. |
| Startup when Tailscale fails | PASS | `scripts/test-plex-tailscale-resilience.ps1` plus `start.ps1 -SkipPrivacyVerification` with Tailscale intentionally unavailable in that process: local/LAN Plex remained ready; only remote reconciliation degraded. |
| VPN containment and qB privacy | PASS | `scripts/verify-privacy.ps1`: shared Gluetun namespace, `tun0` binding, encrypted DNS, no LAN exception, differing VPN/host IPs, TCP/DNS kill-switch, and recovery all passed. |
| Proton forwarded-port sync | NOT APPLICABLE | Forwarding is intentionally disabled pending a compatible provider/profile. `scripts/test-port-sync-contract.ps1` passed and no listener setting was changed. |
| qB 5.x storage stop/recovery logic | PASS | Deterministic checks prove low storage issues `addTags` then `stop`, recovery issues `start` then `removeTags`, and completed/seeding torrents are excluded. |
| qB live low-storage policy | PASS | `scripts/enforce-qbittorrent-storage-guard.ps1 -MinimumFreeGiB 200` and `scripts/test-qbittorrent-storage-guard.ps1 -MinimumFreeGiB 200`: admission stopped, canonical download paths, zero active incomplete torrents. |
| qB live guard state transition | PASS | With 7.95 GiB free and a 64.66 MiB selected file, the real 200 GiB guard tagged and stopped the incomplete torrent. A temporary 5 GiB recovery started only the guard-tagged torrent, then 200 GiB was immediately restored. |
| qB completed/seeding preservation | PASS | The legal test completed at 63,883,499 bytes and remained `stalledUP` after the real 200 GiB guard, with no guard tag. |
| SAB paths and disk safety | PASS | `scripts/test-sabnzbd-storage-policy.ps1 -MinimumDownloadFreeGiB 200`: exact `download_dir=/data/downloads/incomplete`, `complete_dir=/data/downloads/complete`, both 200 GiB guards, auto-recovery, categories, and paused queue. |
| Arr / Prowlarr policy | PASS | `scripts/test-arr-policy.ps1`: indexer sync/search, category mapping, both clients, completed handling, hardlinks, import free-space checks, HD-or-better profiles, and no upgrade loops. |
| Torrent transfer → import → scan | PASS (partial provenance) | A Creative Commons *Elephants Dream* file was limited to 64.66 MiB, downloaded through qBittorrent/Gluetun, completed and seeded. Radarr imported/scanned it at `/data/media/movies/Elephants Dream (2006)` and a Windows hardlink was verified at source and library paths. Its public Internet Archive Prowlarr indexer test timed out, so the torrent was injected directly to qB with category `radarr`; an Arr-originated public-indexer grab remains external. |
| Torrent speed trend and quality controls | PASS (bounded public source) | An additional 44.9 MiB selected legal file completed in 16 one-second samples: four seconds of source discovery, then qBittorrent reported 2.7–3.9 MiB/s sustained with a 3.88 MiB/s peak and 2.93 MiB/s mean active rate. Global download/upload limits were unlimited and alternative limits were off; conservative 3-download/5-torrent queue limits and asynchronous disk I/O did not constrain the single job. Public web seeds and trackers supplied the content. qBittorrent correctly reports `firewalled` because Proton forwarding is intentionally disabled; no VPN or queue control was weakened. Arr's production profiles remain HD-or-better; the retained 640×360 legal test artifact remains unmonitored. |
| Usenet request → unpack → import → scan | BLOCKED | Same storage floor; SAB's unrelated 316 GiB queue remains paused. Requires one authorized bounded item only. |
| Books: Bindery → indexer → SAB → import → metadata | BLOCKED | Bindery/SAB isolation, category, and mounts are proven, but authenticated search/handoff and a legal small payload require storage above 15 GiB and an authorized result. |
| Paths, mounts, and hardlinks | PASS | Final qB and SAB tests prove canonical paths; containment proves mount boundaries. `fsutil hardlink list` verified the legal completed file at both qB source and Radarr library paths. |
| Seerr privacy and routing | PASS / BLOCKED | `scripts/test-containment.ps1` proves Seerr/admin services cannot reach download clients and are not publicly bound; `scripts/test-tailscale-access.ps1` proves the private HTTPS route. A remote authenticated request remains BLOCKED on an authorized Tailscale client and title. |
| Plex local/Tailnet reachability | PASS | `scripts/test-plex-library-policy.ps1` and `scripts/test-tailscale-access.ps1` prove LAN identity, libraries, scan policy, current custom Tailnet URL, no stale Tailnet URLs, and responding private TCP forward. |
| Plex account direct Tailnet discovery | FAIL | The direct `http://100.116.216.78:32400` endpoint responds and is locally configured, but plex.tv does not publish it for the current `twin_peaks` registration. Plex logs show repeated HTTP 403 responses while updating the server's device connections and a `Mapped - Not Published (Not Reachable)` state. The policy test now verifies central discovery so a local-only setting cannot produce a false PASS. |
| Plex Direct Play / Direct Stream | BLOCKED | Requires an authorized separate Tailnet Plex client playing existing media with compatible codec/bandwidth; local endpoint testing cannot prove dashboard playback mode. |
| Network/mount containment | PASS | Final `scripts/test-containment.ps1` and `scripts/test-monitoring-containment.ps1` passed, including qB/Gluetun isolation, Seerr/Bindery boundaries, Homepage read-only media/secrets mounts, and no Docker socket in monitoring. |
| Backups and secret handling | PASS | `scripts/test-backup-security.ps1` created a sanitized backup, verified secret-bearing configs were excluded, and rejected plaintext secret backup. |
| Monitoring | PASS (expected degraded) | `monitor-host.ps1` and `monitor-media-stack.ps1` both reported expected low-storage/degraded status while VPN/tun0, qB admission, SAB pause, Plex, and Tailscale were ready. |
| Static security / images | PASS | Every PowerShell script parsed; image pinning, port-sync contract, quiet Compose render, and disabled port-sync safety gate passed. |

## Closure criteria still requiring external conditions

1. Configure a reachable, authorized torrent indexer in Prowlarr, then perform one legal bounded Arr search/grab to prove the Arr-originated torrent history path.
2. Use one authorized tiny Usenet result without resuming unrelated queue entries.
3. From an authorized Tailnet device, authenticate to Seerr and submit one legal test request.
4. Reauthenticate/reclaim the existing Plex server with its owning Plex account so plex.tv accepts its device-connection update and publishes the current Tailnet URL; then, from a separate authorized Tailnet Plex client, play compatible media and capture a sanitized Dashboard indication of Direct Play or Direct Stream.
5. For books, authenticate to Bindery/indexer and use one legal small result; if none exists, capture authenticated search and SAB handoff only.

## Defects fixed during this acceptance pass

1. qBittorrent 5.x authentication validation now accepts the successful HTTP 204 cookie-login response and does not let optional log collection mask a pass.
2. Containment and monitoring mount checks now explicitly enumerate Docker JSON arrays on Windows PowerShell, preventing false failures while preserving the mount invariant.
3. Homepage was recreated from its existing Compose policy so its declared read-only media-data and secrets mounts took effect.
4. The legal manual-import fallback initially lacked language metadata and exposed Radarr's `MovieFiles.Languages` NOT NULL constraint. Rescanning the canonical movie folder derived English metadata; normal Arr-originated grabs provide release-language metadata.

The temporary 5 GiB floor was removed, the 200 GiB production policy is restored, and no VPN, tracker, queue, or secret-handling control was weakened. The outstanding rows require external indexer, account, or client conditions rather than more code/config changes.
