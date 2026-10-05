# Linux migration evidence — 2026-10-05

## Prepared streamer and Plex continuation

The current working tree adds an isolated Plex/Jellyfin first-run command,
default-off per-service Intel grants, Plex's bounded transcode tmpfs, and exact
stopped-state/cleanup checks that keep Gluetun and qBittorrent unchanged. The
latest offline suite passes **65 tests on each official Compose version**
(2.38.2 and 5.6.0), including negative checks for root-owned Jellyfin cache,
grant/overlay drift, unknown downloader state and streamer-start timeout cleanup.
The current Plex/startup diff is still under independent review. No Plex daemon
GPU grant, Plex Pass entitlement, claimed-client playback, containerized
transcode, or app-stack startup is accepted by these offline checks.

The trusted owner separately passed a bounded host Intel test in a transient
systemd unit running as `ishank` with the verified Intel render group, no added
capabilities, `NoNewPrivileges`, 512 MiB memory, 64 PIDs and a 2-CPU limit. The
test rechecked the selected PCI alias, i915 driver and vendor identity, then
decoded a synthetic two-second, 48-frame H264 fixture through VAAPI, scaled and
encoded it to 160x90, verified the result with ffprobe, and removed its private
two-file working directory. This proves the host VAAPI path only; no Plex or
Jellyfin daemon/client path was accepted by that test.

The prior Intel Jellyfin continuation was independently reviewed:

The working tree additionally contains default-off Intel Jellyfin opt-in,
strict device/group/cache validation, offline encoding policy and a synthetic
container test. These changes have passed independent review of the prepared
source. The earlier hosted evidence below applies to the prior PR baseline.
[Hosted CI for Intel commit `e2dad31`](https://github.com/ishank26/media_server/actions/runs/37255187240)
passed the complete security-static workflow after publication.

The earlier local suite passed **56 tests with each official Compose version**
(2.38.2 and 5.6.0), including the real encrypted synthetic restore. Eleven new
tests exercise Intel PCI/vendor/driver/render identity, root ownership and GID,
off/on settings, exact optional overlay authority, live device/runtime/group
drift, tmpfs bounds, iHD capability parsing, output metadata and failure cleanup.
Eleven additional XML/workflow tests cover duplicate/DTD/entity/size/protection
rejection, encoding/cache/codec drift, OFF bootstrap, exact private prior-copy
preservation, stopped-state proof and configuration/write/readback failures.
The retained prior copy uses the same protected bounded bytes that were parsed,
with a regression test rejecting a second unbounded source read.
Read-only `inspect-intel` found the host's Intel render alias and GID; it changed
no settings and did not open the device or prove VAAPI. No Docker container,
hardware transcode, Jellyfin forced-client/direct-play session or reboot test
has run. Hosted CI validated the source/tests, not a live deployment.

## Published baseline

The executor read every tracked file at baseline commit `7717f62` before adding
the Linux path. The original Compose file and every PowerShell script are
unchanged. This evidence records implementation tests; it does not promote a
live Debian deployment.

| Check | Result | Scope |
| --- | --- | --- |
| Effective Linux Compose | PASS | Official standalone Compose v2.38.2 and v5.6.0 rendered both files with the sanitized Linux example. Structural gate validated explicit overlay mount safety plus effective service/network/mount/privacy/resource policy without a daemon. |
| Deterministic Python suite | PASS | 34 tests under each Compose version, including negative topology/port/socket/bind-mount/resource changes, omitted-false renderer compatibility, strict source/boolean mount checks, live DNS/LAN/IPv6/resource/duplicate-env drift, owner/root handling, unsafe paths/storage, unknown preference types, safe torrent transitions, lost stop-response cleanup, leaks/recovery failures, actual TCP/DNS probe parsing and unsafe archives. |
| Encrypted synthetic backup/restore | PASS | Official age v1.3.2: disposable config/secrets encrypted, authenticated/extracted, restored, prior state retained, wrong identity and modified ciphertext/checksum refused. No real application databases or credentials used. |
| Shell/Python syntax | PASS | POSIX entry script parsed and Python modules compiled. |
| Docker Engine / running stack | NOT RUN | Docker Engine absent on this host during the implementation phase. No containers started. |
| Live WireGuard/privacy gate | NOT RUN | Dedicated owner profile/credential and Docker required; mocked scenarios are not live VPN evidence. |
| Live application policy/containment | NOT RUN | Owner application configuration and running Docker required. API shapes remain unvalidated against these images on Debian. |
| Intel hardware transcoding | NOT RUN | No GPU device granted by this migration; enable a separately reviewed device overlay after host validation. |
| Plex/Tailscale discovery/playback | NOT RUN | Requires account claiming, private routing and a separate authorized client. |
| Book/ARR import workflow | NOT RUN | Requires configured authorized indexers/providers and bounded lawful acceptance items. |
| Real database restore/reboot | NOT RUN | Synthetic roundtrip is not application recovery or reboot acceptance. |
| X6 safety | PRESERVED | No mounting, write, formatting, migration or repurposing performed by this subtask. |

Run the deterministic suite locally with the normal Docker Compose plugin:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests/linux -v
```

For the daemon-free tooling prepared on maxcaddy:

```bash
PATH="$HOME/.local/share/maxcaddy-tools:$PATH" \
MEDIA_SERVER_COMPOSE_BINARY="$HOME/.local/share/maxcaddy-tools/docker-compose" \
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests/linux -v
```

The suite requires a real Compose binary. The encrypted roundtrip test clearly
skips when age/age-keygen are unavailable; it was executed successfully for the
evidence above. A skip must not be recorded as passing encrypted restore.
CI installs age and verifies both executables before the suite, within a bounded
five-minute step, so that the roundtrip cannot silently skip there.

The initial [hosted PR check](https://github.com/ishank26/media_server/actions/runs/37234015428/job/111529430909)
passed the Windows controls and encrypted roundtrip, but its Compose 2.38.2
renderer omitted `create_host_path: false` from JSON. The same two mount assertion
failures were reproduced with that official binary. After the compatibility
correction, all 34 tests passed locally with both 2.38.2 and 5.6.0, including the
encrypted roundtrip without skips. The [hosted retry for `0ae4c9b`](https://github.com/ishank26/media_server/actions/runs/37234550970)
passed the complete security-static workflow, including the Windows controls,
34 Linux tests and encrypted roundtrip.

Independent review identified and corrected the trusted root/user ownership path,
live VPN environment checks (including duplicate keys and unsafe DNS overrides),
reviewed resource bounds, and outage-probe ambiguity. TCP/IPv6 blocked verdicts
now require zero successful connections, zero completed-connect time and no remote
address with only connection-failure/timeout exits. TLS/empty-reply/receive errors
and post-connect timeouts fail closed. DNS requires the pinned BusyBox applet's
exact no-response timeout with no other output; NXDOMAIN, SERVFAIL, response plus
timeout, unknown output and missing tools fail closed. These parser checks use
deterministic fixtures; they are not live outage acceptance. Remaining limitations
are explicit: provider forwarding is blocked; continuous guard scheduling is not
enabled; noncritical floating image debt remains; all live application/privacy,
hardware and reboot tests remain outstanding. Normal startup rejects failed or
unknown policy rather than declaring download readiness.
