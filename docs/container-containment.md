# Container and Filesystem Containment

The containment policy limits both mounted data and Docker service reachability so a compromised media application does not automatically inherit the authority of every other application.

## Filesystem policy

| Service | Downloads | Final media | Config |
| --- | --- | --- | --- |
| qBittorrent | RW | no mount/access | own config RW |
| Radarr | RW | movies RW only | own config RW |
| Sonarr | RW | TV RW only | own config RW |
| Jellyfin | no downloads | movies + TV RO | own config RW |
| Prowlarr | none | none | own config RW |

The container paths remain compatible with the existing application configuration:

```text
/data/downloads/incomplete
/data/downloads/complete
/data/media/movies
/data/media/tv
```

but each service sees only the subset required for its role.

## Network policy

| Service | `download_control` | `arr_control` | `jellyfin_net` |
| --- | --- | --- | --- |
| Gluetun / qBittorrent namespace | yes | no | no |
| Radarr | yes | yes | no |
| Sonarr | yes | yes | no |
| Prowlarr | no | yes | no |
| Jellyfin | no | no | yes |

qBittorrent itself is **not** attached to any additional Docker network. It retains:

```yaml
network_mode: service:gluetun
```

Network membership is placed on Gluetun because Gluetun owns the shared namespace. `download_control` remains an ordinary Docker network because Gluetun needs underlying egress to establish the VPN tunnel; Gluetun's firewall remains the runtime kill switch for qBittorrent traffic on that namespace.

Radarr and Sonarr use `gluetun:8080` for the qBittorrent API. Prowlarr can resolve/reach Radarr and Sonarr on `arr_control` but is not attached to `download_control`. Jellyfin is isolated on its own network.

## Validation

After a gated start, run:

```powershell
.\scripts\test-containment.ps1
.\scripts\verify-privacy.ps1
```

The containment test verifies qBittorrent can write downloads but has no `/data/media`, Jellyfin cannot write the read-only movie mount, Radarr/Sonarr resolve Gluetun, Prowlarr resolves the Arr services but not Gluetun, and Jellyfin does not resolve the Arr services.

Also perform a real Radarr/Sonarr completed-download import in the integration environment. Static/path probes are not a substitute for that application-level import test.

## Phase 2

A qBittorrent `read_only: true` experiment with only required writable mounts/tmpfs is intentionally deferred until this mount/network segmentation is stable and the full privacy suite remains green. A larger non-root/container-permission migration should remain a separate change so it cannot obscure network/privacy regressions.
