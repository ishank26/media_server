# Next Release Requirements

This document is the living source of truth for the next media-server release. Update it whenever scope, validation status, security requirements, or release decisions change.

## Release rule

Do not ship release-critical work until every **Required** item is either:

- completed and validated on the Windows + Docker Desktop integration host; or
- explicitly deferred here with a reason and a follow-up issue/PR.

Security and privacy invariants take precedence over convenience or feature completeness.

---

## 1. Inherited baseline: PR #25

PR #25 — **Add Seerr mobile requests, SABnzbd, and isolated Plex integration** — was merged into `main` on 2026-08-16.

Merge commit:

```text
6f704eb46e2b90d43c22059c3c7ca1e9e10b2fda
```

The next release inherits this architecture as its baseline:

- Gluetun + Proton WireGuard
- qBittorrent behind Gluetun
- SABnzbd on the isolated Usenet path
- Radarr
- Sonarr
- Prowlarr
- Jellyfin
- Plex
- Seerr-Jellyfin
- Seerr-Plex

### Baseline status

- [x] PR #25 merged into `main`.
- [x] Plex + Seerr-Plex functionality live-validated on the Windows host.
- [ ] Preserve all PR #25 privacy, containment, backup-security, and network-isolation properties in the next release.
- [ ] Re-run the complete baseline test suite as part of next-release regression testing.

Do not infer historical test evidence that was not recorded. The next release must prove the inherited properties again through its own validation run.

### Non-negotiable torrent privacy invariant

qBittorrent must remain:

```yaml
network_mode: service:gluetun
```

The release must not add an alternate qBittorrent network, host-network path, direct outbound route, or other bypass around Gluetun.

Normal startup must remain fail-closed: if privacy verification fails, the stack must not declare the qBittorrent download path ready.

### Plex containment invariant

Plex must continue to:

- use the official Plex container image;
- store `/config` and `/transcode` in Docker named volumes;
- mount `/data/media/movies` read-only;
- mount `/data/media/tv` read-only;
- have no `/data/downloads` mount;
- join only `plex_net`;
- publish only the intended Plex web/API port by default;
- remain loopback-bound by default through `PLEX_BIND_IP=127.0.0.1`.

### Seerr isolation invariant

- Seerr-Jellyfin may reach Jellyfin, Radarr, and Sonarr.
- Seerr-Jellyfin must not directly reach Plex or download clients.
- Seerr-Plex may reach Plex, Radarr, and Sonarr.
- Seerr-Plex must not directly reach Jellyfin, qBittorrent/Gluetun, or SABnzbd.
- Radarr/Sonarr remain responsible for movie/TV download-client selection.

### SABnzbd invariant

- SABnzbd remains outside the Gluetun/qBittorrent network namespace.
- Provider-facing Usenet connections must use TLS.
- SABnzbd receives `/data/downloads` read/write access.
- SABnzbd does not receive final movie/TV media mounts.
- Prowlarr does not require direct SABnzbd access.

---

## 2. Next release objective: book discovery and library workflow

Status: **Planned**

The next release should add a self-hosted book discovery/request workflow without weakening any inherited privacy or containment boundary.

### Required product behavior

- [ ] Provide a mobile-friendly book discovery/search UI.
- [ ] Support title, author, and series discovery.
- [ ] Allow a discovered book to be added to a wanted/acquisition queue.
- [ ] Import completed books into a canonical final library.
- [ ] Use `/data/media/books` as the default final book-library path unless a reviewed migration changes it.
- [ ] Keep `/data/media/movies` and `/data/media/tv` unchanged.
- [ ] Document the full flow from discovery to completed library import.
- [ ] Keep acquisition/management separate from optional reading frontends.

### Book application selection

- [ ] Select an actively maintained book-discovery/manager application.
- [ ] Confirm Docker support and Windows + Docker Desktop compatibility.
- [ ] Confirm it supports the required metadata/discovery workflow.
- [ ] Confirm it can use SABnzbd or an equivalent reviewed Usenet workflow.
- [ ] Review its authentication, API-key, and secret-storage behavior.
- [ ] Review its backup/restore requirements.
- [ ] Pin a reviewed image version for release.
- [ ] Prefer an immutable digest where practical.

Do not treat an application choice as final until its current maintenance status and release documentation have been reviewed.

---

## 3. Initial acquisition scope

The first book implementation should use the already-isolated SABnzbd path unless a reviewed design demonstrates a need for torrent acquisition.

### Required

- [ ] Book acquisition works through SABnzbd.
- [ ] Provider-facing Usenet traffic uses TLS.
- [ ] Create a dedicated SABnzbd category such as `books`.
- [ ] Completed downloads remain under the shared `/data/downloads` tree.
- [ ] The book manager can import from the shared Docker-visible download path.
- [ ] Avoid Remote Path Mapping when both services see the same path.

### Torrent support

Torrent acquisition for books is **not required for the initial release**.

If added later:

- [ ] qBittorrent remains `network_mode: service:gluetun`.
- [ ] The book application reaches qBittorrent only through the existing reviewed Gluetun-backed path.
- [ ] No direct qBittorrent network attachment is introduced.
- [ ] No alternate non-VPN torrent egress is introduced.
- [ ] Privacy/kill-switch and containment tests are extended before release.

---

## 4. Book-service network isolation

The book service must receive only the Docker-network access required for its function.

### Required

- [ ] Use a dedicated book acquisition/control network where practical.
- [ ] Book manager can resolve SABnzbd when Usenet acquisition is enabled.
- [ ] Book manager cannot resolve Gluetun in the initial Usenet-only design.
- [ ] Book manager cannot reach qBittorrent through an alternate path.
- [ ] Book manager cannot resolve Plex unless a real integration requires it.
- [ ] Book manager cannot resolve Jellyfin unless a real integration requires it.
- [ ] Plex cannot resolve the book manager unless explicitly required.
- [ ] Jellyfin cannot resolve the book manager unless explicitly required.
- [ ] Prowlarr remains off download-client networks unless a separately reviewed requirement changes that design.

Preferred initial topology:

```text
Phone / browser
      |
      v
Book discovery / manager
      |
      +--> metadata / indexer services
      |
      +--> SABnzbd
              |
              v
        /data/downloads
              |
              v
       Book importer
              |
              v
      /data/media/books
```

The initial design must remain independent of the qBittorrent/Gluetun namespace.

---

## 5. Storage and permissions

- [ ] Add the host folder corresponding to `/data/media/books` in `scripts/create-folders.ps1`.
- [ ] Book manager receives only the read/write paths required to import and manage books.
- [ ] SABnzbd retains read/write access to `/data/downloads`.
- [ ] SABnzbd does not receive `/data/media/books` unless a reviewed workflow proves it is necessary.
- [ ] Plex movie/TV mounts remain read-only and unchanged.
- [ ] Jellyfin movie/TV mounts remain read-only and unchanged.
- [ ] Plex receives no book mount unless a future explicit requirement adds one.
- [ ] No media server receives unnecessary access to download staging directories.

---

## 6. Ports and exposure

All new administration/discovery UIs must be private by default.

- [ ] Bind the book UI to `${APP_BIND_IP}` or an equally restrictive dedicated variable.
- [ ] Default bind is `127.0.0.1`.
- [ ] No router port forwarding is added.
- [ ] No Tailscale Funnel/public exposure is added.
- [ ] If mobile access is enabled, use deliberate tailnet-only Tailscale Serve configuration.
- [ ] Document the local URL and port.
- [ ] Document any optional private mobile URL separately from the local URL.

---

## 7. Secrets and configuration

- [ ] Do not commit provider credentials, API keys, session tokens, account tokens, passwords, or claim tokens.
- [ ] Do not place secret values in `.env.example`.
- [ ] Identify all secret-bearing files created by the book application.
- [ ] Identify all secret-bearing fields stored in otherwise normal configuration files.
- [ ] If safe field-level scrubbing is unreliable, exclude the whole secret-bearing file from plaintext backups.
- [ ] Document post-restore reconfiguration for excluded files.
- [ ] Preserve existing qBittorrent, Gluetun, SABnzbd, and Plex secret boundaries.
- [ ] Keep Plex named-volume credentials/database state outside the normal plaintext ZIP backup.

---

## 8. Backup and restore

- [ ] `scripts/backup-config.ps1` safely handles the new book application's configuration.
- [ ] Normal backups contain no new provider credentials, API keys, passwords, or tokens.
- [ ] `scripts/test-backup-security.ps1` includes regression coverage for each new secret-bearing file or pattern.
- [ ] Restore documentation covers the book application.
- [ ] Restore documentation lists settings/credentials that must be entered manually after restore.
- [ ] Restore behavior is tested on Windows.
- [ ] No change weakens existing qBittorrent, Gluetun, SABnzbd, or Plex backup-security guarantees.

---

## 9. Containment tests

Extend `scripts/test-containment.ps1` with book-specific checks.

Minimum expected checks for the initial SABnzbd-backed design:

- [ ] `BOOK_APP_CAN_RESOLVE_SABNZBD`
- [ ] `BOOK_APP_CANNOT_RESOLVE_GLUETUN`
- [ ] `BOOK_APP_CANNOT_RESOLVE_PLEX`
- [ ] `BOOK_APP_CANNOT_RESOLVE_JELLYFIN`
- [ ] `BOOK_LIBRARY_RW`
- [ ] `SAB_BOOK_LIBRARY_ABSENT` or equivalent proof that SABnzbd does not receive unnecessary final-library access

If the selected application needs different connectivity, rename or adapt the checks while preserving least privilege.

Existing containment/privacy checks must continue to pass, including:

- [ ] qBittorrent/Gluetun privacy and fail-closed checks
- [ ] SABnzbd containment checks
- [ ] `PLEX_MEDIA_READ_ONLY`
- [ ] `SEERR_CANNOT_RESOLVE_PLEX`
- [ ] `SEERR_PLEX_CAN_RESOLVE_REQUIRED_APPS`
- [ ] `SEERR_PLEX_CANNOT_RESOLVE_DOWNLOAD_CLIENTS`
- [ ] `SEERR_PLEX_CANNOT_RESOLVE_JELLYFIN`
- [ ] `PLEX_ISOLATED_FROM_ARR_AND_DOWNLOADS`

---

## 10. Windows end-to-end validation

Run the release candidate on the Windows + Docker Desktop integration host.

### Stack gate

- [ ] `docker compose config --quiet` passes.
- [ ] `scripts/create-folders.ps1` succeeds.
- [ ] `scripts/start.ps1` succeeds without privacy bypass flags.
- [ ] `PRIVACY GATE PASSED` is observed.
- [ ] `scripts/test-containment.ps1` passes completely.
- [ ] `scripts/test-backup-security.ps1` passes completely.

### Existing-stack regression

- [ ] qBittorrent works at its expected loopback URL.
- [ ] SABnzbd works at its expected loopback URL.
- [ ] Jellyfin works.
- [ ] Plex works.
- [ ] Radarr works.
- [ ] Sonarr works.
- [ ] Prowlarr works.
- [ ] Seerr-Jellyfin works.
- [ ] Seerr-Plex works.
- [ ] Plex libraries remain readable but not writable from Plex.
- [ ] Original Seerr isolation still holds.
- [ ] Seerr-Plex isolation still holds.

### Book workflow

- [ ] Book discovery/search returns expected metadata.
- [ ] A test book can be placed in the wanted queue.
- [ ] An authorized test item can be sent to SABnzbd.
- [ ] SABnzbd completes the test item using provider TLS.
- [ ] The book application imports it into `/data/media/books`.
- [ ] Imported content is visible in the book application's library.
- [ ] Cleanup behavior does not remove unrelated downloads or media.
- [ ] No book operation weakens or bypasses the qBittorrent privacy design.

---

## 11. Documentation

- [ ] Update `README.md` architecture diagram.
- [ ] Update the README service/URL table.
- [ ] Add a dedicated book discovery/setup document.
- [ ] Document the selected book application and pinned version.
- [ ] Document its local URL/port.
- [ ] Document Docker networks.
- [ ] Document `/data/media/books`.
- [ ] Document download/import paths.
- [ ] Document the SABnzbd `books` category.
- [ ] Document metadata/indexer setup without credentials.
- [ ] Document backup and restore behavior.
- [ ] Document containment tests and expected PASS results.
- [ ] Document tailnet-only mobile access if enabled.
- [ ] State that the workflow is for content the user is authorized to access and store.

---

## 12. Dependency and upgrade policy

- [ ] Use official or well-established container images.
- [ ] Avoid unconstrained `latest` tags for release promotion.
- [ ] Pin reviewed application versions.
- [ ] Prefer immutable image digests where practical.
- [ ] Review upstream release notes before promotion.
- [ ] Document upgrade procedure for the new book service.
- [ ] Re-run privacy, containment, and backup-security validation after relevant image upgrades.

---

## 13. Release blockers

The next release must not ship while any of these statements is true:

- [ ] qBittorrent can obtain non-VPN egress.
- [ ] Normal startup can report ready after privacy verification fails.
- [ ] qBittorrent is attached to a network other than the Gluetun network namespace.
- [ ] Plex receives write access to final movie/TV libraries.
- [ ] Plex receives `/data/downloads` access.
- [ ] Plex is attached to ARR/download networks.
- [ ] A new service unnecessarily receives access to secrets, downloads, or unrelated media libraries.
- [ ] A normal plaintext backup contains provider credentials, API keys, WireGuard private material, passwords, or protected tokens.
- [ ] A new UI is publicly exposed by default.
- [ ] A required containment test fails.
- [ ] A required backup-security test fails.
- [ ] The Windows privacy gate fails.

Any checked item in this section is a release blocker and must be resolved before shipping.

---

## 14. Release completion checklist

- [x] PR #25 merged into `main` and established as the inherited baseline.
- [ ] Book feature implemented on a separate reviewed branch/PR.
- [ ] Book application selection and security review completed.
- [ ] Compose config validated on Windows.
- [ ] Privacy gate passed.
- [ ] All containment tests passed.
- [ ] Backup-security tests passed.
- [ ] Existing Plex/Jellyfin/Seerr/SABnzbd workflows regression-tested.
- [ ] End-to-end book discovery/acquisition/import validated.
- [ ] Documentation updated.
- [ ] Secrets review completed.
- [ ] Image versions/digests reviewed and pinned.
- [ ] Rollback path documented.
- [ ] Final PR review completed.
- [ ] Release notes prepared.

---

## 15. Change log

Append a row whenever release scope, validation state, or a security requirement changes.

| Date | Change | Reason |
| --- | --- | --- |
| 2026-08-16 | Initial next-release requirements created | Capture the PR #25 baseline and planned book discovery work in one source of truth |
| 2026-08-16 | PR #25 marked merged and moved to inherited baseline | PR #25 merged into `main`; next release must preserve and regression-test its security properties |
