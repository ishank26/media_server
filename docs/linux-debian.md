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
Offline checks and a disposable encrypted restore test have passed, and the
trusted owner completed a bounded host VAAPI synthetic test. The VPN gate,
containerized application transcoding, Plex account/client acceptance, private
remote clients and reboot acceptance remain unverified. See
[linux-validation.md](linux-validation.md).

The earlier Jellyfin Intel and bounded-cache foundation passed independent
review. The Plex/startup continuation has passed independent source review. Activation
still requires the live tests below; source review does not accept a deployed
release.

## Runtime and authority

The owner primarily streams with Plex. Keep Plex and Seerr-Plex as the primary
playback/request path; Jellyfin is the initial controlled Intel test service.
Jellyfin and Plex have separate default-off Intel overlays. Plex receives no GPU
unless `PLEX_INTEL_ACCELERATION=on` is explicitly set after its account and
hardware prerequisites are confirmed. That setting grants one verified Intel
render node; it does not enable Plex's hardware option in the Web App. A passing
Jellyfin synthetic test cannot be used as Plex acceleration evidence.

Plex acceptance should use the owner's normal client: claim the server locally,
check authenticated private connectivity and library roots, then play one small
personal-media item and observe Direct Play/Direct Stream versus conversion.
Force a separate bounded transcode for resource measurements. Plex's prepared
Intel grant remains off unless separately opted in after account and host
prerequisites are confirmed. Plex's current [hardware streaming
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
  state/                       # lock, sanitized privacy evidence, storage guard
  backups/                     # encrypted archives and checksums
```

The initial Linux policy accepts only a native writable filesystem on the
internal NVMe, at exactly `/srv/media-server`. Required paths must share one
device and may not be symlinks or nested external mounts. The 100 GiB production
reserve is the owner-selected operational floor. The controller
refuses a lower value. It never mounts or migrates the Crucial X6; changing this
storage policy requires a separately reviewed, owner-authorized migration.

`ishank` is the explicitly trusted primary account. Trusted administration must
install the reviewed 14-file Linux runtime source as a root-owned, non-writable
release under `/usr/local/lib/media-server/releases/<source-digest>/`, retaining
the repository-relative layout. The entry point resolves its Compose files,
Python modules and Homepage templates relative to that release. Do not invoke
root operations from a writable checkout. Runtime settings and secrets may be
owned by that account or root. Privileged operations accept that ownership, and
application configuration remains readable by the configured application UID
after root hardening/restore.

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
`age` for backups. Replace `APPROVED_SOURCE_DIGEST` below with the exact
digest-named source release installed by trusted administration, and keep
`MSCTL` set in each administrative shell. First prepare the runtime root:

```bash
# Trusted privileged administration only; no external drive is involved.
install -d -o ishank -g ishank -m 0700 /srv/media-server
MSCTL=/usr/local/lib/media-server/releases/APPROVED_SOURCE_DIGEST/scripts/linux/media-server
```

Initialize as `ishank` from the protected release, then use the same protected
entry point from the trusted root administrative shell for Docker operations:

```bash
sudo -u ishank -- "$MSCTL" init
"$MSCTL" storage
"$MSCTL" validate-config
"$MSCTL" streamers
```

`init` creates private runtime directories as `ishank` with mode 0700 and
creates the sanitized example `stack.env` with mode 0600. The root-owned source
release is read-only to the controller's runtime operations; the runtime tree
remains under `/srv/media-server`.

`streamers` is the isolated first-run path. It checks the effective Compose
model and internal NVMe reserve, proves Gluetun and qBittorrent are absent or
stopped, verifies the published UI ports are loopback-only, and starts only Plex
and Jellyfin with Compose `--no-deps`. It checks those two containers and proves
the downloader/VPN states are unchanged after startup. Unknown or malformed
stopped states block it. This command does not need a WireGuard profile, VPN
credentials, or a qBittorrent credential and does not report privacy or
application readiness. Use it for local Plex claiming and Jellyfin onboarding
before preparing the VPN path.

### ARR first-run onboarding without downloaders

After the reviewed source release is installed, run this command from the same
trusted root administrative shell:

```bash
"$MSCTL" arr-onboard
```

`arr-onboard` starts only Radarr, Sonarr and Prowlarr with `--no-deps`. It checks
the full effective Compose policy and internal NVMe reserve, requires those
three configuration directories to be empty and their containers stopped or
absent, then checks their live containment. Empty state is essential: restored
jobs, indexers or downloader credentials must never run through this first-run
path. Existing configuration is preserved and refused; do not delete it to
force this command through. All other application containers except the two
streamers must remain absent or stopped. Plex and Jellyfin retain their existing
container identities and running states. A startup failure stops the three ARR
containers and verifies cleanup.

Open the loopback-only UIs locally: Radarr at `http://127.0.0.1:7878`, Sonarr at
`http://127.0.0.1:8989`, and Prowlarr at `http://127.0.0.1:19696`. From a private
SSH client, forward those same ports to `127.0.0.1` on the server. Complete each
application's authentication wizard yourself and require authentication for
all addresses. Keep usernames/passwords/API keys local. Do not disable local
authentication. Do not add indexers, download clients, media, imports, searches
or downloads during this first-run step.

Generated ARR configuration files contain API credentials. After the three
authentication wizards are complete, run the core configuration command:

```bash
"$MSCTL" arr-configure
```

The controller checks ancestor symlinks, private directories, expected ownership,
regular file type and single-link files before narrowing generated `config.xml`
files from 0644/0600 to 0600 through their opened descriptors. It refuses unsafe
ownership/permissions and authentication
bypass. It uses the application-generated API credentials locally without
printing or exporting them. The configuration step checks storage and live
containment, preserves streamer state and requires unrelated apps to stay
stopped. It requires empty indexers, import lists, download clients, libraries
and queues. It creates `/data/media/movies` and `/data/media/tv` roots, enables
hardlinks, keeps import free-space checks with a 100 MiB minimum, creates
`Maxcaddy 1080p+ (no upgrades)`, and connects Prowlarr to the two apps over their
internal Docker endpoints. Select that profile when adding media later; creation
does not change defaults or assign it to any library item. A mode-0600 pre-change
journal stays under `/srv/media-server/state/`; it may contain API credentials
and must never be published. Failed partial core writes can be retried while
the empty-work gates still hold; authentication/containment failures do not
declare success. Owner provider authentication,
downloader setup and media acceptance remain separate. If owner authentication
or a prerequisite is incomplete, finish it locally and retry `arr-configure`.

This path does not require a WireGuard profile or torrent credentials. The
owner requested the repository's complete design: Gluetun/qBittorrent with
kill switch and `tun0` binding, SABnzbd with provider TLS, and the existing
Bindery/book workflow. Those services stay stopped pending private credentials
and the unchanged full-start privacy gates. It neither exercises
download/playback acceptance nor declares the
application stack ready. The empty-state command is intentionally one-time;
once the apps have created configuration, it will refuse subsequent invocation.
Restarting configured apps requires a separately reviewed continuation or the
normal credential/privacy-gated `start` path.

### SABnzbd first-run onboarding

After installing the reviewed source release, use the same trusted root shell:

```bash
"$MSCTL" sab-onboard
```

This starts only SABnzbd with `--no-deps`, after checking the effective Compose
policy, internal NVMe reserve, stopped/absent SAB container and entirely empty
`config/sabnzbd` directory. Existing configuration, queue or other state is
refused and retained; do not delete it to force onboarding. Plex, Jellyfin and
the three ARR apps retain their container IDs, running states and start times;
their running containers must pass containment before and after startup. All
other managed services must stay absent/stopped. Failure stops SABnzbd only and
checks that preserved apps remain unchanged.

Open `http://127.0.0.1:8081` locally or forward that port privately over SSH.
Complete owner authentication locally. Before adding any provider, set the
queue to paused; leave schedules, RSS, watched-folder ingestion and test downloads
disabled. Do not add NZBs or media during configuration. Set the
incomplete and complete directories to `/data/downloads/incomplete` and
`/data/downloads/complete`, set both free-space guards to at least 100 GiB (or
the configured higher reserve), and enable full-disk autoresume. Keep provider
credentials and API keys local. Every enabled provider must use TLS. Categories
`radarr`, `sonarr` and `books` are required by the application policy. Provider,
indexer and download-client configuration are separate steps; this command adds
none and admits no downloads. It is a one-time empty-state path, does not run
the torrent/privacy gates, and makes no production-readiness claim.
The generated `/srv/media-server/config/sabnzbd/sabnzbd.ini` contains credentials;
trusted administration must verify its ancestors, regular file type, single link
and expected ownership before setting it to 0600. Keep its private directory at
0700. The onboarding command does not read or export generated credentials.

### Seerr for Plex first-run onboarding

After the owner has completed Plex setup and ARR/SAB configuration, install the
reviewed source release and use the same trusted root shell:

```bash
"$MSCTL" seerr-plex-onboard
```

This starts only `seerr-plex` with `--no-deps`, after effective Compose and NVMe
storage validation. Its container must be stopped/absent and its protected
`config/seerr-plex` directory must be entirely empty. Existing state is refused
and retained; do not remove it to force this one-time path. Plex, Jellyfin, ARR,
SABnzbd and the separate Jellyfin `seerr` instance retain their container IDs,
running states and start times. Running preserved services must pass containment
before and after startup. Gluetun, qBittorrent, Bindery, Homepage and Kuma must
remain stopped/absent. Failure after startup attempts to stop only `seerr-plex`
and verifies its stop state and preservation of the other services. Unproven
cleanup requires local inspection before continuing.

Open `http://127.0.0.1:5056` locally or forward that port privately over SSH.
Complete owner Plex sign-in and select the owner's Plex server and libraries
locally. Keep credentials and API keys private. ARR connections and request
approval settings remain separate owner configuration steps; keep automatic
approval disabled and do not submit requests or trigger downloads during this
phase. This command does not authenticate, connect applications, run privacy
checks, start the full stack or prove production readiness. Once Seerr writes
configuration, this command refuses reuse; any later restart needs a separately
reviewed continuation.

Run secret provisioning interactively on the host through the same protected
release; never provide real values through chat, Git, arguments, or environment
variables:

```bash
"$MSCTL" setup-control-auth
"$MSCTL" import-wireguard /absolute/private/profile.conf
"$MSCTL" save-credential --initialize-qbittorrent
"$MSCTL" validate-config
"$MSCTL" storage
"$MSCTL" start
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

After the full application startup request has been attempted, any startup,
containment, application-policy or guarded recovery failure stops qBittorrent,
Radarr, Sonarr, Prowlarr, both Seerr services, SABnzbd and Bindery. Every stop and
strict stopped/absent check is attempted independently. Unknown or malformed
states do not count as stopped. Gluetun, Plex, Jellyfin, Homepage and Kuma remain
only when a fresh strict stopped/absent check or selected-service containment
check passes. A retained service with unknown state or failed containment is
stopped and checked individually. Cleanup never starts, recreates or deletes
services. Any failed stop or unproven shutdown reports a fixed critical error;
a fully verified cleanup re-raises the original failure. Before that application
startup request, failure keeps the existing qBittorrent-only cleanup scope.

These changes are reviewed source with 11 passing offline failure fixtures;
live behavior remains unverified. Isolated first-run onboarding commands
remain separate. An empty SABnzbd wizard has no provider or queued work;
existing SABnzbd config must pass offline safety checks before startup. Configure
its `/data/downloads` paths, both **100G** guards, provider TLS and categories.
Configure ARR authentication, indexers and client categories; use one authorized
bounded movie/TV metadata item for assigned-profile acceptance. Claim Plex locally
and set its movie/TV roots. Protect secret-bearing config with mode 0600. Rerun
normal startup only when its credential and deferred verification gates are met.

No privacy bypass is provided. Forwarding is blocked because the Linux periodic
port reconciler is not ported; keep `VPN_PORT_FORWARDING=off`. Tailscale routes,
Plex central discovery/direct playback, book workflow, transcoding, monitoring
widget authentication and reboot acceptance remain separate live requirements.

## Prepared Intel opt-in and bounded transcoding

Acceleration defaults to `off` for both streamers. Each can receive one verified
Intel i915 render node through its own optional Compose overlay. Use the native
controller so identity checks run before overlays are selected. A manual Compose
command bypasses those checks.
The controller refuses NVIDIA devices, additional devices/groups, GPU runtime
requests, changed permissions, and PCI/render identity drift. Plex and Jellyfin
each have a 512 MiB `/transcode` tmpfs included in their memory limit; Plex's
tmpfs is writable by its container service user and mode-bounded. These are
scratch areas, not backup data.

After the reviewed host Intel phase and a real host VAAPI test pass, inspect:

```bash
"$MSCTL" inspect-intel
```

This reads metadata and changes no configuration. It does not prove hardware
transcoding. First initialize Jellyfin with acceleration `off`: run `streamers`
and complete its local onboarding so `encoding.xml` exists. This first-run path
starts only Plex and Jellyfin after proving Gluetun and qBittorrent are stopped
or absent. It does not run the privacy gate or declare application readiness.
Do not interpret an available wizard as a passing startup gate.

After onboarding, stop through the native controller, then protect the generated
encoding XML through trusted local administration. Jellyfin can create this file
with broader permissions than the controller accepts:

```bash
"$MSCTL" stop
chmod 0600 /srv/media-server/config/jellyfin/encoding.xml
```

Once initialized, locally edit the protected `/srv/media-server/stack.env` only
after the host prerequisites pass: set `JELLYFIN_INTEL_ACCELERATION=on`, set
`INTEL_PCI` to the inspected full PCI address, set `INTEL_RENDER_NODE` to the
inspected render node name (`renderD128`-`renderD191`, for example `renderD129`)
and set `INTEL_RENDER_GID` to its numeric render group. Never assume a group or
node number from this document; take both from `inspect-intel`.

The render node name must be the device's real DRM index. libva/iHD resolve a
DRM device by node name, so mapping the host node onto a different container
index (for example host `renderD129` renamed to `/dev/dri/renderD128`) fails
closed with `Failed to a DRM display` and silently drops Jellyfin to software
transcoding. The controller now rejects that mismatch instead of letting it
pass: `inspect-intel` must report the same `node` as `INTEL_RENDER_NODE`, and
the overlay's container target is rendered from that value.

Then, through trusted administration:

```bash
"$MSCTL" jellyfin-configure
"$MSCTL" streamers
"$MSCTL" jellyfin-intel-test
```

`jellyfin-configure` stops Jellyfin, retains a private prior XML copy and writes
the selected offline policy; it leaves the service stopped. Initially only H264
hardware decode/encode is selected, with HDR, low-power encoders and HEVC/AV1
encoding disabled. Normal startup still runs all privacy and application gates.
An existing encoding configuration that differs from policy blocks startup.

The synthetic test generates its two-second H264 fixture inside the bounded
Jellyfin `/transcode` tmpfs, requires hardware decode and encode, validates the
output, and removes its two files and private directory on success or failure.
Its pages consume Jellyfin's existing 1,536 MiB memory limit; Plex's equivalent
scratch tmpfs consumes its existing 1,024 MiB limit.
Two encoding threads, throttling and segment deletion bound initial demand.
Large or concurrent streams can exhaust a cache or memory limit; measure a
controlled client session before accepting these initial limits.

The Intel test verifies container device metadata, configured-UID access, iHD
H264 capabilities, and a synthetic two-second hardware decode/scale/encode plus
output decode. It removes only its two synthetic files and nonce directory.
Successful execution proves that command path, while the actual Jellyfin daemon
UID/groups and forced client transcode still need separate live verification.
Record Intel utilization/CPU load, confirm no NVIDIA media activity, test direct
play and complete reboot acceptance. Other codecs, HDR and concurrent sessions
remain unaccepted. The command explicitly reports those missing checks.

## Plex playback and optional Intel acceleration

Claim Plex through the local loopback Web App with the owner's normal account and
complete the movie/TV library setup before configuring Seerr-Plex. Use the
owner's normal private Plex client for acceptance. First record whether playback
uses Direct Play, Direct Stream, or conversion; then force one bounded quality
conversion and inspect Plex Activity details. Plex Pass is required for hardware
acceleration. In `Settings > Server > Transcoder`, enable “Use hardware
acceleration when available” only after confirming the entitlement and Intel
host validation. During converted playback, Plex reports `(hw)` next to the video
format when hardware acceleration is active. A Direct Play session does not
exercise transcoding.

Plex's grant remains off by default, including when Jellyfin acceleration is
enabled. After confirming Plex Pass and the Intel host acceptance, set
`PLEX_INTEL_ACCELERATION=on` and the same inspected `INTEL_PCI`,
`INTEL_RENDER_NODE` and `INTEL_RENDER_GID` values in the private stack file. Run
`streamers` to recreate only Plex and Jellyfin with their selected overlays, then complete the controlled
Plex client session. The controller verifies Plex's one render-node mapping,
render-group access and bounded transcode tmpfs. It does not claim Plex
hardware acceleration from device access alone; only a real Plex session showing
`(hw)` accepts that path. If Plex Pass or the normal client is not available,
leave the grant off and record Plex transcoding as unverified.

To disable an Intel grant, set that service's mode to `off`; preserve
`INTEL_RENDER_NODE` and `INTEL_RENDER_GID` while either service remains enabled,
and clear both only after both grants are off. Stop the service, run `jellyfin-configure` when changing
Jellyfin's encoding policy, then use `streamers` to recreate only Plex and
Jellyfin. Shutdown remains available if the GPU disappears. To restore the prior
encoding XML, stop Jellyfin and restore the retained private copy locally; the
controller will reject policy drift until settings are reconciled.

## Operations

```bash
"$MSCTL" readiness      # fresh live privacy + app checks
"$MSCTL" privacy        # fresh authoritative outage test
"$MSCTL" harden         # preference enforcement, no ready claim
"$MSCTL" storage-guard  # stop incomplete work on low storage
"$MSCTL" stop           # preserves all configuration/volumes
"$MSCTL" logs gluetun
"$MSCTL" save-monitoring-secret radarr-api-key
```

### Retired services

`stack.env` may add `DISABLED_SERVICES=plex,seerr-plex` (either or both, nothing else).
`start` then leaves them stopped. `readiness` and containment skip Plex's policy and
seerr-plex's health check, and fail if a disabled service is running. The setting is
optional and empty by default. The Omarchy host has used it since 2026-11-23, after the
owner chose a Jellyfin-only stack. The isolated `streamers` operation still targets both
Plex and Jellyfin.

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
"$MSCTL" stop
"$MSCTL" backup --recipient age1YOUR_PUBLIC_RECIPIENT
"$MSCTL" restore-check /absolute/backup.tar.age --identity /absolute/private/identity
"$MSCTL" restore /absolute/backup.tar.age --identity /absolute/private/identity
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

### Private qBittorrent config writes and Docker capability spelling

The Linux qBittorrent environment now requires literal `UMASK=077`. The image's
usual `022` mask rewrites its configuration as `0644`, which correctly fails this
controller's private-file checks. After changing an existing stopped client,
retain a private prestate and narrow only its verified regular config descriptor
to `0600`; do not weaken `protected()` or reset its credential. Recreate only that
client to apply the mask, then verify config `0600` survives a graceful stop/start
and rerun the complete VPN outage/recovery gate. Other running applications need
not be restarted for this correction.

Docker inspect may report `CAP_NET_ADMIN` for Compose's `NET_ADMIN`. Live checks
canonicalize only that exact equivalent spelling; additional capabilities,
malformed values and all other containment drift remain rejected.


The pinned qBittorrent5.2.3 uses `QBT_SID_8080` for its port8080 WebUI session,
with successful login returning204. The Linux client accepts this exact cookie
name as well as legacy `SID`; an unrelated cookie or unsuccessful login remains
rejected. This follows the pinned upstream
[session-cookie implementation](https://github.com/qbittorrent/qBittorrent/blob/release-5.2.3/src/webui/webapplication.cpp)
and avoids treating a valid new session as a bad password.


The pinned BusyBox DNS probe can report a locally rejected UDP send as an exact
`Operation not permitted` line plus the exact no-response timeout. This is kernel
blocking, not a DNS answer. The gate accepts that precise explicit-resolver form
only; answers, NXDOMAIN/SERVFAIL/REFUSED, mixed output, unexpected targets and other
errors remain rejected. Live diagnosis recorded the VPN stopped before/after each
query and private firewall counters before enabling this classifier. No caching,
DNS forwarding, keep-nameserver or firewall policy was relaxed.
