# Monitoring: dashboard, queues, disk, traffic, and alerts

This stack uses two complementary monitoring layers:

- **Homepage** on `http://localhost:3000` for queue/activity visibility and service navigation;
- **Uptime Kuma** on `http://localhost:3001` for availability checks and notifications;
- **`scripts/monitor-host.ps1`** for authoritative Windows-host disk capacity and aggregate network throughput.
- **`scripts/monitor-media-stack.ps1`** for one privacy-safe operational state record covering disk, Gluetun, qBittorrent, SABnzbd, Plex, and Tailscale.

The monitoring plane is intentionally private and least-privilege relative to its job. Neither Homepage nor Uptime Kuma receives the Docker socket. Neither receives a writable media or download mount. Homepage receives only a read-only mount of `${MEDIA_SERVER_ROOT}/data` so its disk widget can report the backing data filesystem.

## Why a native Windows host monitor is included

Docker Desktop containers run inside a Linux VM. Container CPU/memory/network counters therefore do not necessarily represent the Windows host. Homepage's disk widget can inspect the read-only mounted media data path, but `scripts/monitor-host.ps1` is the authoritative view for the actual Windows drive that contains `MEDIA_SERVER_ROOT` and for aggregate Windows network-interface throughput.

Run once:

```powershell
.\scripts\monitor-host.ps1
```

Continuously refresh:

```powershell
.\scripts\monitor-host.ps1 -Watch
```

Machine-readable output for future dashboards/MCP:

```powershell
.\scripts\monitor-host.ps1 -Json
```

The output includes total/free/used bytes, used percentage, and current receive/send bytes per second across non-loopback Windows interfaces.

## Operational state record

Use the stack monitor for a single scheduler/dashboard-friendly state record. It reads protected local credentials only in process, never prints them, and does not require a Docker socket or a writable media mount in any monitoring container.

```powershell
.\scripts\monitor-media-stack.ps1 -Json -MinimumFreeGiB 200 -FailOnDegraded
```

It reports `disk`, `vpn` (Gluetun plus `tun0`), qBittorrent new-torrent admission, SABnzbd queue pause state, Plex identity availability, and the Tailscale Plex TCP forwarding contract. `LOW_STORAGE` yields `overallState=DEGRADED` only when qBittorrent admission and the SAB queue are correctly paused; any unavailable or unsafe component yields `overallState=ERROR`.

## Disk-space guard

The host monitor has a 200 GiB free-space threshold by default, matching both SABnzbd free-space guards used by this deployment. That reserve covers unpacking headroom for the currently largest queued job instead of allowing the shared download/library volume to reach a fatal disk-full state. Its `diskState=LOW_STORAGE`, `stackState=DEGRADED`, and `diskFreeBelowMinimum` JSON fields make low space unambiguous for a dashboard or scheduler. In the normal console view it prints a red `LOW_STORAGE/DEGRADED` warning.

Use a nonzero exit code for a scheduled alert:

```powershell
.\scripts\monitor-host.ps1 -MinimumFreeGiB 200 -FailOnLowDisk
```

Validate the shared download/library layout and the same guard before resuming a paused download queue:

```powershell
.\scripts\test-storage-readiness.ps1 -MinimumFreeGiB 200
```

The readiness test is non-destructive: it checks the required shared folders, verifies downloads and libraries are on one Windows volume so atomic moves/hardlinks remain possible, and fails if the free-space guard is not met. It never deletes media, changes a queue, or resumes a client.

The SABnzbd policy test checks matching temporary and completed/unpack runtime guards, automatic recovery, required `radarr`/`sonarr`/`books` categories, and that a queue is paused whenever the live disk is below its guard:

```powershell
.\scripts\test-sabnzbd-storage-policy.ps1 -MinimumDownloadFreeGiB 200
```

qBittorrent uses the same threshold without touching completed/seeding torrents. Below the threshold it stops admission of new torrents and uses qBittorrent 5.x `stop` only on active incomplete work; after storage returns it restores the prior admission setting and uses `start` only on incomplete torrents it tagged itself. Normal startup performs this reconciliation. If capacity is restored while the stack is already running, first prove the real 200 GiB reserve, then explicitly reconcile and verify—never lower the threshold merely to force recovery:

```powershell
.\scripts\test-storage-readiness.ps1 -MinimumFreeGiB 200
.\scripts\enforce-qbittorrent-storage-guard.ps1 -MinimumFreeGiB 200
.\scripts\test-qbittorrent-storage-guard.ps1 -MinimumFreeGiB 200
```

The last command is read-only validation.

The Arr policy test makes the complete request-to-import contract explicit without printing API keys: Prowlarr must fully sync an enabled search indexer to Radarr and Sonarr, the clients must have their exact categories, completed-download handling and hardlink imports must remain enabled, free-space import checks must remain enabled, and active libraries must use HD-or-better profiles without automatic upgrade loops.

```powershell
.\scripts\test-arr-policy.ps1
```

## Plex import visibility

Plex has both event-driven library scanning and a 30-minute periodic scan fallback enabled. The periodic setting is deliberate: Docker Desktop's Windows bind mounts may not consistently propagate filesystem-change events, while event-driven partial scans still make ordinary imports visible quickly.

Validate the Docker Plex server identity, scan policy, and exact movie/TV library roots without printing its server token or library titles:

```powershell
.\scripts\test-plex-library-policy.ps1
```

## First-time monitoring setup

From the repository root:

```powershell
.\scripts\create-folders.ps1
```

`create-folders.ps1` now calls `setup-monitoring.ps1`, which seeds Homepage configuration under:

```text
C:\MediaServer\config\homepage
```

and creates protected API-key placeholders under:

```text
C:\MediaServer\secrets\homepage
```

The templates in `templates/homepage` are copied only when the corresponding live Homepage config file does not already exist, so later local dashboard customization is not overwritten.

## Homepage API keys

Homepage v2 supports qBittorrent API-key authentication. qBittorrent API keys are available in qBittorrent 5.2+ and are separate from the normal WebUI password.

Generate the key in qBittorrent:

```text
Preferences -> WebUI -> API Key -> Generate
```

Then store it without putting it in Git or command-line history:

```powershell
.\scripts\save-monitoring-secret.ps1 -Name qbittorrent-api-key
```

Store the existing SABnzbd, Radarr, and Sonarr API keys the same way:

```powershell
.\scripts\save-monitoring-secret.ps1 -Name sabnzbd-api-key
.\scripts\save-monitoring-secret.ps1 -Name radarr-api-key
.\scripts\save-monitoring-secret.ps1 -Name sonarr-api-key
```

The helper prompts with secure input and stores the values under the ACL-protected external secrets tree. Homepage sees those files read-only through `HOMEPAGE_FILE_*` variables. The keys are not copied into `services.yaml`, `.env`, or the repository.

If one of the files is still empty, Homepage can start but that widget will show an authentication/configuration error until the key is populated.

## What Homepage shows

The provided dashboard template includes:

### Downloads

**qBittorrent**

- active leech count;
- download rate;
- seed count;
- upload rate;
- optional active download progress/size.

Homepage reaches qBittorrent at:

```text
http://gluetun:8080
```

This does **not** change qBittorrent networking. qBittorrent remains:

```yaml
network_mode: service:gluetun
```

Homepage merely joins the existing `download_control` network as a monitoring client.

**SABnzbd**

- current download rate;
- queue size;
- estimated time remaining.

Homepage reaches SABnzbd at:

```text
http://sabnzbd:8080
```

### Automation

Radarr and Sonarr widgets show wanted/missing/queued counts and enable Homepage's detailed queue view. This gives an application-level view of work waiting to download or import even when the underlying job is running in qBittorrent or SABnzbd.

Bindery and Prowlarr are linked from the same dashboard. Bindery currently has no dedicated Homepage widget in this configuration, so its detailed queue remains in Bindery itself.

### Disk

Homepage receives:

```text
${MEDIA_SERVER_ROOT}/data -> /media-data:ro
```

and the resources widget reports disk usage for `/media-data`. The mount is read-only and does not expose `config` or `secrets`.

Treat `scripts/monitor-host.ps1` as authoritative if Docker Desktop reports a capacity value that differs from Windows Explorer/PowerShell.

## Uptime Kuma setup

Uptime Kuma uses a Docker named volume:

```text
uptime_kuma_data
```

for `/app/data`. This keeps its SQLite database, local authentication state, monitor configuration, and notification credentials on Docker's Linux filesystem instead of a Windows bind mount.

Open:

```text
http://localhost:3001
```

Create the local admin account, then add HTTP monitors for the internal service addresses below:

| Service | Internal monitor URL |
| --- | --- |
| Homepage | `http://homepage:3000` |
| qBittorrent | `http://gluetun:8080` |
| SABnzbd | `http://sabnzbd:8080` |
| Bindery | `http://bindery:8787` |
| Radarr | `http://radarr:7878` |
| Sonarr | `http://sonarr:8989` |
| Prowlarr | `http://prowlarr:9696` |
| Jellyfin | `http://jellyfin:8096` |
| Plex | `http://plex:32400/web` |
| Seerr-Jellyfin | `http://seerr:5055/api/v1/settings/public` |
| Seerr-Plex | `http://seerr-plex:5055/api/v1/settings/public` |

Use ordinary HTTP/HTTPS monitor types rather than Docker-container monitors. Uptime Kuma's upstream documentation warns that Docker socket access gives the monitoring container control of the Docker daemon; this repository intentionally does not mount `/var/run/docker.sock`.

Configure notifications in Uptime Kuma only after local monitoring works. Notification tokens/webhooks are sensitive and live inside Kuma's named-volume state; do not put them in Git or screenshots.

## Monitoring network model

Homepage and Uptime Kuma join the existing application networks as monitoring clients:

```text
monitoring plane
├── Homepage
└── Uptime Kuma
     ├── download_control
     ├── arr_control
     ├── usenet_control
     ├── book_usenet
     ├── jellyfin_net
     └── plex_net
```

This is deliberately broader network reach than an ordinary application receives, so both monitoring UIs must remain private. The tradeoff is explicit: the monitoring services can query the apps directly without weakening the apps' own network memberships or adding a Docker socket.

The monitoring services do **not** provide a new qBittorrent egress path. qBittorrent itself still has no independent Docker network and continues to share Gluetun's namespace.

## Containment validation

After startup run:

```powershell
.\scripts\test-monitoring-containment.ps1
```

Expected evidence includes:

```text
[PASS] HOMEPAGE_NO_DOCKER_SOCKET
[PASS] HOMEPAGE_MEDIA_DATA_READ_ONLY
[PASS] HOMEPAGE_SECRETS_READ_ONLY
[PASS] HOMEPAGE_NO_DOWNLOAD_OR_LIBRARY_WRITE_MOUNTS
[PASS] UPTIME_KUMA_NO_DOCKER_SOCKET
[PASS] UPTIME_KUMA_ONLY_APP_DATA_MOUNT
[PASS] MONITORING_NETWORK_REACHABILITY_IS_EXPLICIT
ALL MONITORING CONTAINMENT TESTS PASSED
```

Also rerun the existing authoritative checks:

```powershell
.\scripts\verify-privacy.ps1
.\scripts\test-containment.ps1
.\scripts\test-backup-security.ps1
```

Monitoring must not be considered successfully integrated if any inherited qBittorrent/Gluetun privacy check or existing containment test regresses.

## Backup boundary

Homepage's committed/template configuration contains only references to external secret files, not the secret values themselves. Its live config remains under `config\homepage` and can be included in the normal sanitized configuration backup.

The actual Homepage API-key files are under `C:\MediaServer\secrets\homepage` and are therefore outside normal plaintext backups.

Uptime Kuma's `uptime_kuma_data` named volume is also outside `backup-config.ps1`. It can contain account credentials, notification secrets, monitor history, and SQLite state. Treat it as a separate sensitive backup class, similar to Plex's named-volume configuration. Do not add it to the ordinary plaintext ZIP.

## Exposure

Both UIs are loopback-bound by default through `APP_BIND_IP`:

```text
Homepage:    http://localhost:3000
Uptime Kuma: http://localhost:3001
```

Do not expose either one with router port forwarding or Tailscale Funnel. If you later need mobile access, use a deliberate authenticated/tailnet-only design and review Homepage/Uptime Kuma authentication before publishing the route.

## Release validation

Before merging the release candidate, validate all of the following on Windows + Docker Desktop:

1. `docker compose config --quiet` passes.
2. `scripts/start.ps1` still reaches `PRIVACY GATE PASSED`.
3. Homepage opens at port 3000.
4. qBittorrent/SABnzbd/Radarr/Sonarr widgets authenticate and show real queue/rate data.
5. Homepage's disk number is compared with the native Windows value.
6. `scripts/monitor-host.ps1 -Watch` shows changing network receive/send rates during a controlled download.
7. Uptime Kuma opens at port 3001 and monitors the intended internal endpoints.
8. `scripts/test-monitoring-containment.ps1` passes.
9. Existing privacy, containment, and backup-security tests still pass.
