# Native Debian migration

The Debian path is additive. `docker-compose.yml`, `.env.example`, the PowerShell
scripts and existing Windows deployment remain available. Linux uses
`compose.linux.yaml` together with the original Compose file and the native
`scripts/linux/media-server` controller. The overlay uses JSON syntax, which is
valid YAML and avoids introducing YAML libraries into the runtime controller.
The gate validates every overlay mount's explicit boolean
`bind.create_host_path: false`, source, target, type and access mode before
checking Docker's rendered configuration. Compose 2.38.2 omits false booleans
from rendered JSON; a present empty bind object is accepted only after this
source validation. True, null, strings, numbers and unknown bind options reject
the gate. Compose 2.38.2 and 5.6.0 have both passed the offline suite.

This implementation is staged, **not a deployed or production-validated stack**.
Docker and owner credentials are prerequisites. Offline checks and a disposable
encrypted restore test have passed; live VPN, applications, Intel transcoding,
private remote clients and reboot acceptance have not been tested on Debian.
See [linux-validation.md](linux-validation.md).

The Intel and bounded-cache additions have passed independent review of the
prepared source. Activation still requires host validation and the live tests
below; source review does not accept a deployed release.

## Runtime and authority

The owner primarily streams with Plex. Keep Plex and Seerr-Plex as the primary
playback/request path; Jellyfin is the initial controlled Intel test service.
The optional Jellyfin overlay grants no GPU to Plex. A passing Jellyfin synthetic
test cannot be used as Plex acceleration evidence.

Plex acceptance should use the owner's normal client: claim the server locally,
check authenticated private connectivity and library roots, then play one small
personal-media item and observe Direct Play/Direct Stream versus conversion.
Force a separate bounded transcode for resource measurements. Plex hardware
acceleration needs its own reviewed Intel grant/configuration and a live Plex
session; it is not enabled by this overlay. Plex's current [hardware streaming
requirements](https://support.plex.tv/articles/115002178853-using-hardware-accelerated-streaming/)
include Plex Pass. Its [remote playback account requirements](https://support.plex.tv/articles/requirements-for-remote-playback-of-personal-media/)
can also apply; test the actual private-client classification rather than
assuming a tunnel changes it. Account entitlement and client details have not
been inspected.

All state lives outside Git:

```text
/srv/media-server/
  stack.env                    # non-secret Linux settings, mode 0600
  config/<application>/        # private state and application databases
  config/gluetun/wireguard/wg0.conf
  secrets/gluetun/              # internal control API role/key
  secrets/qbittorrent/          # mode-0600 host automation credential
  secrets/homepage/             # widget credential files
  data/downloads/{complete,incomplete}/
  data/media/{movies,tv,books}/
  cache/plex-transcode/         # temporary data, excluded from backup
  state/                       # lock, sanitized privacy evidence, storage guard
  backups/                     # encrypted archives and checksums
```

The initial Linux policy accepts only a native writable filesystem on the
internal NVMe, at exactly `/srv/media-server`. Required paths must share one
device and may not be symlinks or nested external mounts. The 200 GiB production
reserve preserves the last documented Windows production policy. The controller
refuses a lower value. It never mounts or migrates the Crucial X6; changing this
storage policy requires a separately reviewed, owner-authorized migration.

`ishank` is the explicitly trusted primary account. Initialize as that user after
trusted administration prepares its mode-0700 directory. Runtime settings and
secrets may be owned by that account or root. Privileged operations accept that
ownership, and application configuration remains readable by the configured
application UID after root hardening/restore.

Docker operations use only the local `/var/run/docker.sock` through the host CLI.
Use a trusted root administrative shell when the account has no Docker group
membership; Docker group access is root-equivalent and is not required by this
design. Hermes and monitoring containers receive neither the host CLI authority
nor the Docker socket. The controller is an administrative tool, not a remote
conversational capability.

## Retained controls

| Control | Linux behavior |
| --- | --- |
| qBittorrent namespace | Exactly `network_mode: service:gluetun`, no independent network or host ports. |
| Firewall/DNS | Original Gluetun IPv4-only, DNS-over-TLS, no broad LAN outbound exception. Live non-secret environment and sysctls are checked against the effective model. |
| Interface/auth | Offline binding before client startup, followed by supported-preference enforcement/readback of `tun0`, no UPnP, no auth bypass, CSRF/clickjacking/Host-header protection and canonical download paths. |
| Privacy test | Healthy literal-IP HTTPS and two direct public-DNS preflights, authenticated VPN-only outage, proven absence of TCP connections and DNS responses while containers remain alive, and finally VPN recovery. The IPv6 probe uses the same connection proof. |
| Failure | Missing tools, unsupported preferences, endpoint failures, unknown state, leaks and recovery failures reject the gate. The controller stops qBittorrent and checks that shutdown succeeded. |
| Segmentation | The complete existing application service/network membership and exact mount subsets are retained; Plex and the two request flows remain distinct. |
| SABnzbd | Separate ordinary egress, canonical paths, production storage guards, categories and enabled provider TLS. Restored unsafe paths/guards/plaintext providers are refused before startup. |
| Bindery | Only its config, book library, downloads, and existing three networks. Its database moves from a named volume to a private native Linux bind mount. |
| Monitoring | Existing broad read network plane, private UIs, read-only Homepage data/secrets, no Docker socket. Empty widget secrets remain an onboarding gap. |
| App policy | Native checks retain ARR sync/search/categories/client endpoints, hardlinks/import-space checks, assigned HD profiles without upgrade loops; Plex scans and canonical roots. Owner setup remains necessary. |
| Resources | Per-service memory limits total 7,552 MiB, no container swap, 512 PID limits, bounded local logs, and CPU quotas. These are initial bounds, not measured operating demand. |

The existing approved VPN/client image digests are preserved. Other floating
application images retain their documented pinning debt; this migration does not
promote them or claim an image upgrade has passed live tests.

Linux sets `restart: "no"` for every service. Docker daemon restart/reboot must
not bypass the privacy gate. Services stay stopped after reboot until trusted
orchestration invokes normal startup. Enable boot orchestration only after the
Linux live gates and controlled reboot acceptance pass. This deliberately
prioritizes fail-closed behavior over automatic availability during migration.

## Provision locally

Requires Python 3.12 or newer, supported Docker Engine/Compose, `findmnt`, and
`age` for backups. The root directory must already be prepared for `ishank`:

```bash
# Trusted privileged administration only; no external drive is involved.
install -d -o ishank -g ishank -m 0700 /srv/media-server
```

As `ishank`, from this checkout:

```bash
./scripts/linux/media-server init
```

Then use the trusted root administration path for operations that need Docker or
root-owned runtime files. Run secret provisioning interactively on the host;
never provide real values through chat, Git, arguments, or environment variables:

```bash
./scripts/linux/media-server setup-control-auth
./scripts/linux/media-server import-wireguard /absolute/private/profile.conf
./scripts/linux/media-server save-credential --initialize-qbittorrent
./scripts/linux/media-server validate-config
./scripts/linux/media-server storage
./scripts/linux/media-server start
```

The imported source profile must already be protected by mode 0600. Import accepts
one plain IPv4 WireGuard peer, full IPv4 routing, and no executable hooks. Export
an IPv4-only profile instead of silently stripping unknown provider options.
Existing profiles are not overwritten automatically. Rotation is a reviewed
local administrative operation followed by normal startup.

`--initialize-qbittorrent` requires an empty config directory and locally creates
a PBKDF2 password hash compatible with the pinned qBittorrent release, plus a
mode-0600 automation credential. The Linux credential file is **access-controlled
plaintext**, not Windows DPAPI encryption. For an existing client, use
`save-credential` without that flag; existing credentials/configuration are not
silently reset. Applications must be configured under the same service UID/GID.

Normal startup validates effective Compose, internal storage and secret policy;
proves qBittorrent stopped; applies its offline interface protections; recreates
Gluetun and waits for health; recreates qBittorrent; enforces/readbacks API policy;
checks storage; runs the authoritative privacy outage/recovery test; starts the
other applications; validates live containment and application policy; and only
then permits guarded storage recovery and prints `PRIVACY GATE PASSED`.

First-run applications can remain available locally for onboarding after a failed
application gate, while qBittorrent is stopped. An empty SABnzbd wizard has no
provider or queued work; existing SABnzbd config must pass its offline safety
checks before it may start. Configure its `/data/downloads` paths, both **200G**
guards, provider TLS, and categories before restarting. Configure ARR authentication,
indexers and client categories; use one authorized bounded movie/TV metadata item
for assigned-profile acceptance. Claim Plex locally and set its movie/TV roots.
Protect secret-bearing configuration files with mode 0600. Rerun normal startup.

No privacy bypass is provided. Forwarding is blocked because the Linux periodic
port reconciler is not ported; keep `VPN_PORT_FORWARDING=off`. Tailscale routes,
Plex central discovery/direct playback, book workflow, transcoding, monitoring
widget authentication and reboot acceptance remain separate live requirements.

## Prepared Intel opt-in and bounded transcoding

Acceleration defaults to `off`; Plex receives no GPU. Jellyfin alone can receive
one verified Intel i915 render node through the optional
`compose.jellyfin-intel.yaml`. Use the native controller so identity checks run
before the overlay is selected. A manual Compose command bypasses those checks.
The controller refuses NVIDIA devices, additional devices/groups, GPU runtime
requests, changed permissions, and PCI/render identity drift.

After the reviewed host Intel phase and a real host VAAPI test pass, inspect:

```bash
./scripts/linux/media-server inspect-intel
```

This reads metadata and changes no configuration. It does not prove hardware
transcoding. First initialize Jellyfin with acceleration `off`: run normal
startup and complete its local onboarding so `encoding.xml` exists. That first
startup can leave Jellyfin available for onboarding while the application gate
fails; qBittorrent is stopped and no readiness declaration is made. Do not
interpret an available wizard as a passing startup gate.

After onboarding, stop through the native controller, then protect the generated
encoding XML through trusted local administration. Jellyfin can create this file
with broader permissions than the controller accepts:

```bash
./scripts/linux/media-server stop
chmod 0600 /srv/media-server/config/jellyfin/encoding.xml
```

Once initialized, locally edit the protected `/srv/media-server/stack.env` only
after the host prerequisites pass: set `JELLYFIN_INTEL_ACCELERATION=on`, use the inspected full PCI
address for `JELLYFIN_INTEL_PCI`, and its numeric render group for
`JELLYFIN_RENDER_GID`. Never assume a group number from this document.

Then, through trusted administration:

```bash
./scripts/linux/media-server jellyfin-configure
./scripts/linux/media-server start
./scripts/linux/media-server jellyfin-intel-test
```

`jellyfin-configure` stops Jellyfin, retains a private prior XML copy and writes
the selected offline policy; it leaves the service stopped. Initially only H264
hardware decode/encode is selected, with HDR, low-power encoders and HEVC/AV1
encoding disabled. Normal startup still runs all privacy and application gates.
An existing encoding configuration that differs from policy blocks startup.

Every Linux Jellyfin instance has a 512 MiB `/transcode` tmpfs with private
UID/GID ownership and noexec/nosuid/nodev. Its pages consume the existing
1,536 MiB Jellyfin memory limit; this is not an additional memory allowance.
Two encoding threads, throttling and segment deletion bound initial demand.
Large or concurrent streams can exhaust the cache or memory limit; measure a
controlled client session before accepting these initial limits.

The Intel test verifies container device metadata, configured-UID access, iHD
H264 capabilities, and a synthetic two-second hardware decode/scale/encode plus
output decode. It removes only its two synthetic files and nonce directory.
Successful execution proves that command path, while the actual Jellyfin daemon
UID/groups and forced client transcode still need separate live verification.
Record Intel utilization/CPU load, confirm no NVIDIA media activity, test direct
play and complete reboot acceptance. Other codecs, HDR and concurrent sessions
remain unaccepted. The command explicitly reports those missing checks.

To disable acceleration, stop Jellyfin through trusted administration, set mode
`off` and clear `JELLYFIN_RENDER_GID`, run `jellyfin-configure`, then normal
startup. Shutdown remains available even if the GPU disappears. To restore the
prior encoding XML, stop Jellyfin and restore the retained private copy locally;
normal startup will still reject policy drift until settings are reconciled.

## Operations

```bash
./scripts/linux/media-server readiness      # fresh live privacy + app checks
./scripts/linux/media-server privacy        # fresh authoritative outage test
./scripts/linux/media-server harden         # preference enforcement, no ready claim
./scripts/linux/media-server storage-guard  # stop incomplete work on low storage
./scripts/linux/media-server stop           # preserves all configuration/volumes
./scripts/linux/media-server logs gluetun
./scripts/linux/media-server save-monitoring-secret radarr-api-key
```

Logs are local diagnostic output and can contain temporary passwords. Do not
publish them. Privacy evidence contains only named booleans and a timestamp,
never raw public IPs. The last-run file is historical evidence; it is not reused
as a future readiness pass. A lock prevents overlapping administrative privacy,
start, backup and restore operations.

The outage TCP probe captures only bounded curl connection metadata privately.
Only connection-failure or timeout exits with zero successful connects, zero
completed-connect time and no remote address qualify as blocked. TLS, empty-reply,
receive errors and post-connect timeouts reject the gate. The explicit BusyBox
DNS probe accepts only its exact no-response timeout as blocked; any response
(including NXDOMAIN/SERVFAIL), execution error or unknown output rejects the gate.

The storage guard tags/stops active incomplete work, excludes completed/seeding
torrents and manual stopped work, and preserves prior admission settings.
Automatic restart of guard-tagged incomplete work occurs only after a fresh
successful normal gate. Continuous storage reconciliation is not enabled yet;
use trusted scheduling after live guard transitions pass. Gluetun's firewall and
qBittorrent's interface binding remain the runtime VPN boundary after the test.

## Encrypted backup and restore

Every application is stopped and inspected before backup. Linux encrypted archives
include `config`, `secrets`, and `stack.env`, including native bind-mounted Plex,
Bindery and Kuma databases. Downloads, media, cache and state are excluded.
Plaintext staging is private on internal NVMe and removed on exit; encrypted
archives are mode 0600. A plaintext secret-inclusive backup option is absent.

Generate an age identity through trusted administration. Retain its private key
in separately protected recovery storage outside the archive; use its public
recipient for backup:

```bash
./scripts/linux/media-server stop
./scripts/linux/media-server backup --recipient age1YOUR_PUBLIC_RECIPIENT
./scripts/linux/media-server restore-check /absolute/backup.tar.age --identity /absolute/private/identity
./scripts/linux/media-server restore /absolute/backup.tar.age --identity /absolute/private/identity
```

The example recipient is a placeholder. Restore verifies checksum and age
authentication, bounds decrypted size/capacity/member count, rejects traversal,
symlinks, hardlinks, devices, duplicate members and media/cache scope, and checks
recovered environment/secrets before replacing live paths. Existing config and
secrets are retained in a private `before-restore-*` directory. If path replacement
fails, rollback is attempted. Services remain stopped; rerun normal startup.

Back up after configuration changes and before upgrades. Initially retain the
latest three verified encrypted backups, manually retaining a pre-upgrade copy
until rollback is no longer needed. Automated deletion/retention is not enabled.
Store a separately verified encrypted copy on approved backup storage before
calling backup coverage complete; same-NVMe archives do not protect against NVMe
loss. The original X6 Windows backup remains protected and untouched.

## Source checks

[Docker's merge rules](https://docs.docker.com/reference/compose-file/merge/) define
volume uniqueness by container target, which the Linux overlay uses to replace
the Windows/named-volume sources while preserving mount boundaries. The pinned
client's [password implementation](https://github.com/qbittorrent/qBittorrent/blob/release-5.2.3/src/base/utils/password.cpp)
defines its PBKDF2 format. Gluetun's [control API](https://github.com/qdm12/gluetun-wiki/blob/main/setup/advanced/control-server.md)
defines the limited status routes used during the live test.
[curl's connection metadata](https://curl.se/docs/manpage.html#-w) and
[error definitions](https://curl.se/libcurl/c/libcurl-errors.html) distinguish
completed TCP connections from application failures.
[BusyBox's resolver implementation](https://github.com/mirror/busybox/blob/master/networking/nslookup.c)
prints responder metadata for every received packet, including error/malformed
replies, so only an otherwise empty timeout is treated as no response.
Compose 2.38.2 uses [compose-go 2.7.1](https://github.com/docker/compose/blob/v2.38.2/go.mod),
whose [bind boolean serialization](https://github.com/compose-spec/compose-go/blob/v2.7.1/types/types.go#L543)
omits false values; the same boolean maps to the Engine's
[CreateMountpoint option](https://github.com/docker/compose/blob/v2.38.2/pkg/compose/create.go#L1143).
