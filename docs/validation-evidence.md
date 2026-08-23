# PR #27 acceptance evidence

This sanitized record covers the Windows + Docker Desktop host on 2026-08-23. A check is never represented as passing unless it was run; blocked external/client actions remain blocked.

## Current state

- Free space on the `MEDIA_SERVER_ROOT` volume: approximately 8.3 GiB; production reserve: 200 GiB.
- This is below the acceptance-test abort floor of 15 GiB. No torrent, NZB, book, Seerr request, queue resume, temporary storage override, or production-policy reduction was performed.
- qBittorrent admission is stopped and the SABnzbd queue is paused. There are no active incomplete qBittorrent torrents.
- The committed production threshold remains 200 GiB. No temporary override was persisted.

## PASS / FAIL / BLOCKED matrix

| Area | Result | Authoritative validation / evidence |
| --- | --- | --- |
| Docker / WSL runtime and Compose | PASS | `docker compose config --quiet`; normal `scripts/start.ps1`; every declared container running and Gluetun healthy. |
| Startup when Tailscale fails | PASS | `scripts/test-plex-tailscale-resilience.ps1` plus `start.ps1 -SkipPrivacyVerification` with Tailscale intentionally unavailable in that process: local/LAN Plex remained ready; only remote reconciliation degraded. |
| VPN containment and qB privacy | PASS | `scripts/verify-privacy.ps1`: shared Gluetun namespace, `tun0` binding, encrypted DNS, no LAN exception, differing VPN/host IPs, TCP/DNS kill-switch, and recovery all passed. |
| Proton forwarded-port sync | NOT APPLICABLE | Forwarding is intentionally disabled pending a compatible provider/profile. `scripts/test-port-sync-contract.ps1` passed and no listener setting was changed. |
| qB 5.x storage stop/recovery logic | PASS (deterministic) | `scripts/test-qbittorrent-storage-guard-transitions.ps1` proves low storage issues `addTags` then `stop`, recovery issues `start` then `removeTags`, and completed/seeding torrents are excluded. |
| qB live low-storage policy | PASS | `scripts/enforce-qbittorrent-storage-guard.ps1 -MinimumFreeGiB 200` and `scripts/test-qbittorrent-storage-guard.ps1 -MinimumFreeGiB 200`: admission stopped, canonical download paths, zero active incomplete torrents. |
| qB real guard state transition | BLOCKED | The host is below the 15 GiB abort floor, so no controlled torrent or temporary threshold may be used. The real 200 GiB policy remains active. |
| SAB paths and disk safety | PASS | `scripts/test-sabnzbd-storage-policy.ps1 -MinimumDownloadFreeGiB 200`: exact `download_dir=/data/downloads/incomplete`, `complete_dir=/data/downloads/complete`, both 200 GiB guards, auto-recovery, categories, and paused queue. |
| Arr / Prowlarr policy | PASS | `scripts/test-arr-policy.ps1`: indexer sync/search, category mapping, both clients, completed handling, hardlinks, import free-space checks, HD-or-better profiles, and no upgrade loops. |
| Torrent request → download → import → scan | BLOCKED | No legal bounded payload may be created below 15 GiB. Requires a 15+ GiB host, one authorized <=250 MB item, and an available legal torrent result. |
| Usenet request → unpack → import → scan | BLOCKED | Same storage floor; SAB's unrelated 316 GiB queue remains paused. Requires one authorized bounded item only. |
| Books: Bindery → indexer → SAB → import → metadata | BLOCKED | Bindery/SAB isolation, category, and mounts are proven, but authenticated search/handoff and a legal small payload require storage above 15 GiB and an authorized result. |
| Paths, mounts, and hardlink preconditions | PASS | `scripts/test-storage-readiness.ps1` (path/volume checks) and `scripts/test-containment.ps1` prove the shared canonical paths and media/download mount boundaries. Actual import hardlink count is BLOCKED with the acquisition paths. |
| Seerr privacy and routing | PASS / BLOCKED | `scripts/test-containment.ps1` proves Seerr/admin services cannot reach download clients and are not publicly bound; `scripts/test-tailscale-access.ps1` proves the private HTTPS route. A remote authenticated request remains BLOCKED on an authorized Tailscale client and title. |
| Plex local/Tailnet reachability | PASS | `scripts/test-plex-library-policy.ps1` and `scripts/test-tailscale-access.ps1` prove LAN identity, libraries, scan policy, current custom Tailnet URL, no stale Tailnet URLs, and responding private TCP forward. |
| Plex Direct Play / Direct Stream | BLOCKED | Requires an authorized separate Tailnet Plex client playing existing media with compatible codec/bandwidth; local endpoint testing cannot prove dashboard playback mode. |
| Network/mount containment | PASS | `scripts/test-containment.ps1` and `scripts/test-monitoring-containment.ps1` passed, including qB/Gluetun isolation, Seerr/Bindery boundaries, read-only media views, and no Docker socket in monitoring. |
| Backups and secret handling | PASS | `scripts/test-backup-security.ps1` created a sanitized backup, verified secret-bearing configs were excluded, and rejected plaintext secret backup. |
| Monitoring | PASS (expected degraded) | `monitor-host.ps1` and `monitor-media-stack.ps1` both reported expected low-storage/degraded status while VPN/tun0, qB admission, SAB pause, Plex, and Tailscale were ready. |
| Static security / images | PASS | All PowerShell scripts parsed; image pinning and port-sync contract tests passed; Compose rendered. The local diff review found no reportable issue in the modified guard/Plex/SAB paths. |

## Closure criteria still requiring external conditions

1. Free at least 15 GiB without deleting media or lowering the 200 GiB reserve. Then use exactly one authorized/legal item at a time (target <=250 MB, absolute maximum 500 MB), record before/after space, and restore/verify 200 GiB after each test.
2. From an authorized Tailnet device, authenticate to Seerr, submit one legal request, and use it for the bounded acquisition where practical.
3. From a separate authorized Tailnet Plex client, play existing media and capture a sanitized Dashboard indication of Direct Play or Direct Stream.
4. For books, authenticate to Bindery/indexer and use one legal small result; if none exists, capture the authenticated search and SAB handoff only.

No code/config defect remains from this acceptance pass. The outstanding rows are physical-capacity, authorized-content, or client-account conditions, not a reason to weaken VPN, tracker, queue, or storage controls.
