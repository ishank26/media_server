# Deferred Arr, SAB and Seerr-Plex fixture checks

Owner resumed offline fixture execution on 2026-10-07. Arr (17), SAB (8),
Seerr-Plex (10) and full-start cleanup (11) now pass: 46 methods, zero skips.
The initial Arr run caught request/response aliasing in its fake API; recording
a separate request snapshot fixed the fixture without changing application code.
The independent reviewer accepted that fix. These suites remain manual-only;
do not add them to automatic discovery without a separate scope decision.

To repeat these authorized offline checks, run from the repository root with
bytecode disabled:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -B tests/deferred/arr_setup_cases.py -v
PYTHONDONTWRITEBYTECODE=1 python3 -B tests/deferred/sab_onboarding_cases.py -v
PYTHONDONTWRITEBYTECODE=1 python3 -B tests/deferred/seerr_plex_onboarding_cases.py -v
```

The files deliberately use `*_cases.py`, outside `tests/linux`, so the existing
Linux checks and unittest's default `test*.py` discovery do not select them.
No dependency installation, administrator access, Docker, or running applications
are needed for these manual fixture commands.

The suite uses bounded synthetic API responses, synthetic keys, disposable
temporary files, and fake container state. Process and network entry points are
blocked during each case. It neither reads `/srv/media-server`, owner credentials,
nor live application state. Failed assertions use sanitized messages for keys.
Its temporary journal contents are synthetic; real Arr pre-change journals are
private and may contain credentials, so do not share real journals or API dumps.

Coverage includes the single-object quality schema, grouped cutoff IDs, masked
Prowlarr linkage keys, preserving original snapshots before mutation, updates of
existing managed objects, schema drift, authentication bypass rejection, existing
indexers/clients/import lists/library records, malformed or nonempty queues, a
integration guard race, and partial transaction failure. Onboarding cases
cover empty first-run state, Arr-only startup with no dependencies, excluded
provider/download services, preservation of streamer identities, and cleanup
after readiness, containment, identity, or stop failures.
SAB cases cover fresh SAB-only startup, retained configuration/orphan queue
state, running/unknown excluded services, containment of preserved running
streamer/ARR apps before startup, preservation of their IDs/running/start times,
and SAB-only cleanup after readiness, containment, identity or stop failures.
[Seerr-Plex cases](seerr_plex_onboarding_cases.py) cover target-only startup,
retained settings/database state, dependency/shared-network refusal, excluded
services, preservation of streamer/ARR/SAB and separate Jellyfin Seerr identities,
running states and start times, pre/post containment, and target-only cleanup.
Configuration wrapper cases preserve the safe UI after an owner authentication
rejection and stop Arr when a streamer's preserved identity/state changes or
initial containment fails. An initial containment failure must precede API
bootstrap and configuration permission changes. Cutoff readback must retain the
selected integer group ID; wrong, boolean, string, and missing values are rejected
while the original synthetic journal remains available.

These are offline behavioral checks, not live acceptance. Even passing them
would not verify owner authentication in current images, Docker containment,
provider TLS, VPN privacy/fail-closed behavior, a legal bounded download and
import, library assignment, Plex owner claim, client playback, hardware
transcoding, or reboot recovery. Those remain separate owner-authorized live
checks. This manual fixture command does not start services, configure providers,
connect indexers/download clients, or admit media work.


## Configured startup failure cleanup — offline checks passed

`start_cleanup_cases.py` contains 11 passing manual-only synthetic cases for late
full-start failure cleanup. Repeat as an ordinary user from this repository
(never sudo); it remains outside CI/default discovery:

```sh
python3 -I -B tests/deferred/start_cleanup_cases.py -v
```

The entry point and every fixture refuse root. Future execution compiles only
selected source AST definitions for startup/cleanup and strict stop-state helpers;
it does execute those candidate functions, but does not import source modules,
helpers or dependencies. All process/container/credential/hardware/storage/API
boundaries are fake. Global subprocess/privilege calls are blocked. No source
function opens a runtime path; the unused fake root is a placeholder, and no
fixture writes files. No live Docker, systemd, router, download or auth operation
occurs. The filename remains outside unittest/pytest default `test*.py` discovery.

Prepared cases cover fixed work/retained scopes, pre-bulk failure preservation,
bulk-up timeout after effects, containment/app-policy/guarded-recovery failures,
independent qBittorrent cleanup/proof, stop errors and nonzero results, malformed
or running stop states, fresh contained/stopped/absent retained-service decisions,
exact-target cleanup on unknown/inspection/containment failures, continuation
when retained cleanup fails, and unchanged success gate order. The critical error
check excludes fixture detail and raw exception causes. Real Compose stop timing,
inspection races and selected containment are not established by fake responses.
Authoring used AST syntax checks only. The owner subsequently authorized offline
execution; all 11 methods passed on 2026-10-07, without live operations.
