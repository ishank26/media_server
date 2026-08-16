# Next Release Requirements

This document is the living source of truth for the next media-server release. Update it as requirements are completed, changed, or explicitly deferred.

## Release rule

Do not ship or merge release-critical work until every item marked **Required** is either:

- completed and validated on the Windows + Docker Desktop integration host; or
- explicitly deferred in this document with a reason and follow-up issue/PR.

Security and privacy invariants take precedence over convenience or feature completeness.

---

## 1. Current baseline: PR #25

PR #25 adds Seerr mobile requests, SABnzbd, Plex, and a second Plex-specific Seerr instance.

### Required before PR #25 can merge

- [ ] Confirm `docker compose config --quiet` passes on the Windows integration host.
- [ ] Confirm normal `scripts/start.ps1` completes with `PRIVACY GATE PASSED`.
- [ ] Confirm the qBittorrent/Gluetun fail-closed privacy suite passes without bypass flags.
- [ ] Confirm `scripts/test-containment.ps1` passes all checks.
- [ ] Confirm `scripts/test-backup-security.ps1` passes.
- [x] Live-validate Plex + Seerr-Plex functionality on the Windows host.
- [ ] Record final validation evidence in PR #25 before merge.

### Non-negotiable torrent privacy invariant

qBittorrent must remain:

```yaml
network_mode: service:gluetun
```

The release must not add an alternate qBittorrent network, host-network path, direct outbound route, or other bypass around Gluetun.

### Existing Plex containment invariant

Plex must continue to:

- use the official Plex container image;
- store `/config` and `/transcode` in Docker named volumes;
- mount `/data/media/movies` read-only;
- mount `/data/media/tv` read-only;
- have no `/data/downloads` mount;
- join only `plex_net`;
- publish only the intended Plex web/API port by default;
- remain loopback-bound by default through `PLEX_BIND_IP=127.0.0.1`.

### Existing Seerr isolation invariant

- Seerr-Jellyfin may reach Jellyfin, Radarr, and Sonarr.
- Seerr-Jellyfin must not directly reach Plex or the download clients.
- Seerr-Plex may reach Plex, Radarr, and Sonarr.
- Seerr-Plex must not directly reach Jellyfin, qBittorrent/Gluetun, or SABnzbd.
- Radarr/Sonarr remain responsible for download-client selection.

---

## 2. Next release feature: book discovery and library workflow

Status: **Planned**

The next release should add a self-hosted book discovery/request workflow without weakening the existing torrent privacy boundary or Plex/Jellyfin isolation.

### Product requirements

- [ ] Provide a mobile-friendly way to discover/search books.
- [ ] Support author/title/series discovery.
- [ ] Support adding a wanted book from the discovery UI.
- [ ] Support importing completed books into a final library path.
- [ ] Use `/data/media/books` as the canonical final book-library path unless a documented migration requires otherwise.
- [ ] Keep existing movie and TV paths unchanged.
- [ ] Document the user flow from discovery to completed library import.
- [ ] Provide a clear path for optional reading/library frontends later without making one mandatory for acquisition.

### Initial acquisition scope

For the first book release, prefer the already-isolated SABnzbd path unless there is a reviewed reason to add torrent acquisition.

- [ ] Book acquisition works through SABnzbd.
- [ ] Provider-facing Usenet traffic continues to use TLS.
- [ ] Book application uses a dedicated SABnzbd category such as `books`.
- [ ] Completed book downloads use the shared `/data/downloads` tree in a path compatible with the book application's importer.
- [ ] No Remote Path Mapping is required when both containers see the same Docker path.

### Torrent scope

Torrent support for books is **not required for the initial book release**.

If torrent support is added later:

- [ ] qBittorrent remains `network_mode: service:gluetun`.
- [ ] The book application must reach qBittorrent only through the existing reviewed Gluetun-backed control path.
- [ ] No new direct qBittorrent network attachment is allowed.
- [ ] Existing privacy/kill-switch tests must be extended before release.

---

## 3. Book-service network isolation

The book service must have the minimum Docker-network access required for its function.

### Required

- [ ] Create a dedicated network for book acquisition/control if needed rather than broadly joining existing networks.
- [ ] The book service can reach SABnzbd when Usenet acquisition is enabled.
- [ ] The book service cannot directly resolve Gluetun unless a reviewed torrent integration explicitly requires it.
- [ ] The book service cannot directly resolve qBittorrent through an alternate path.
- [ ] The book service cannot directly resolve Plex unless a real integration requires it.
- [ ] The book service cannot directly resolve Jellyfin unless a real integration requires it.
- [ ] Plex remains unable to resolve the book service unless explicitly required.
- [ ] Prowlarr remains off download-client networks unless a reviewed design change requires otherwise.

### Preferred initial topology

```text
Book discovery/manager
  -> metadata/indexer service(s)
  -> SABnzbd
  -> /data/downloads
  -> book importer
  -> /data/media/books
```

This must remain independent of the qBittorrent/Gluetun namespace for the initial Usenet-only implementation.

---

## 4. Book storage and permissions

- [ ] Add the host folder corresponding to `/data/media/books` in `scripts/create-folders.ps1`.
- [ ] Book manager receives read/write access only to the paths required to import/manage books.
- [ ] SABnzbd continues to have read/write access to `/data/downloads`.
- [ ] SABnzbd must not receive final-media mounts unless a reviewed workflow requires them.
- [ ] Plex movie/TV mounts remain read-only and unchanged.
- [ ] Jellyfin movie/TV mounts remain read-only and unchanged.
- [ ] No media server receives unnecessary access to download staging directories.

---

## 5. Ports and host exposure

All new administrative/request UIs must be private by default.

- [ ] New book UI binds to `${APP_BIND_IP}` or an equally restrictive dedicated bind variable.
- [ ] Default bind remains `127.0.0.1`.
- [ ] No router port forwarding is added.
- [ ] No Tailscale Funnel/public exposure is added.
- [ ] If mobile access is added, use deliberate tailnet-only Tailscale Serve configuration.
- [ ] Document the local URL and any private mobile URL.

---

## 6. Secrets and configuration

- [ ] Do not commit provider credentials, API keys, session tokens, account tokens, or claim tokens.
- [ ] Do not place secret values in `.env.example`.
- [ ] Identify every new application's secret-bearing config files before adding it to normal backups.
- [ ] If a config file mixes secrets with ordinary settings and cannot be safely scrubbed, exclude the full file from plaintext backups.
- [ ] Document post-restore reconfiguration steps for excluded secret-bearing files.
- [ ] Keep Plex named-volume credentials/database state outside the normal plaintext ZIP backup.

---

## 7. Backup and restore requirements

- [ ] `scripts/backup-config.ps1` safely handles the new book application's config.
- [ ] Normal backups contain no new provider credentials or API keys.
- [ ] `scripts/test-backup-security.ps1` includes regression coverage for any new secret-bearing files.
- [ ] Restore documentation covers the book application.
- [ ] Restore documentation identifies which credentials/settings must be re-entered manually.
- [ ] No change weakens the existing qBittorrent, Gluetun, SABnzbd, or Plex backup-security guarantees.

---

## 8. Containment test requirements

Extend `scripts/test-containment.ps1` with book-specific checks.

Minimum expected checks for an initial SABnzbd-backed design:

- [ ] `BOOK_APP_CAN_RESOLVE_SABNZBD`
- [ ] `BOOK_APP_CANNOT_RESOLVE_GLUETUN`
- [ ] `BOOK_APP_CANNOT_RESOLVE_PLEX`
- [ ] `BOOK_APP_CANNOT_RESOLVE_JELLYFIN`
- [ ] `BOOK_LIBRARY_RW`
- [ ] `SAB_BOOK_LIBRARY_ABSENT` or equivalent proof that SABnzbd does not receive unnecessary final-library access

If the selected application needs different connectivity, rename or adjust the checks but preserve the least-privilege intent.

Existing checks must continue to pass, including:

- [ ] `PLEX_MEDIA_READ_ONLY`
- [ ] `SEERR_CANNOT_RESOLVE_PLEX`
- [ ] `SEERR_PLEX_CAN_RESOLVE_REQUIRED_APPS`
- [ ] `SEERR_PLEX_CANNOT_RESOLVE_DOWNLOAD_CLIENTS`
- [ ] `SEERR_PLEX_CANNOT_RESOLVE_JELLYFIN`
- [ ] `PLEX_ISOLATED_FROM_ARR_AND_DOWNLOADS`
- [ ] SABnzbd containment checks
- [ ] qBittorrent/Gluetun containment/privacy checks

---

## 9. End-to-end validation requirements

Run on the Windows + Docker Desktop integration host.

### Stack validation

- [ ] `docker compose config --quiet`
- [ ] `scripts/create-folders.ps1`
- [ ] `scripts/start.ps1`
- [ ] Confirm `PRIVACY GATE PASSED`.
- [ ] `scripts/test-containment.ps1`
- [ ] `scripts/test-backup-security.ps1`

### Existing media regression

- [ ] qBittorrent UI reachable at its expected loopback URL.
- [ ] SABnzbd UI reachable at its expected loopback URL.
- [ ] Jellyfin works.
- [ ] Plex works.
- [ ] Radarr works.
- [ ] Sonarr works.
- [ ] Prowlarr works.
- [ ] Seerr-Jellyfin works.
- [ ] Seerr-Plex works.
- [ ] Plex libraries remain readable but not writable from Plex.

### Book workflow

- [ ] Book discovery/search returns expected metadata.
- [ ] A test book can be added to the wanted queue.
- [ ] A legal/authorized test item can be sent to SABnzbd.
- [ ] SABnzbd completes the test item over provider TLS.
- [ ] The book application imports it into `/data/media/books`.
- [ ] The imported file is visible in the book application's library.
- [ ] No book operation bypasses the existing qBittorrent privacy design.
- [ ] Delete/cleanup behavior is validated so the importer does not unexpectedly remove unrelated downloads or media.

---

## 10. Documentation requirements

- [ ] Update `README.md` architecture diagram and service table.
- [ ] Add a dedicated book-discovery/setup document.
- [ ] Document local URL/port.
- [ ] Document Docker networks.
- [ ] Document `/data/media/books` and download paths.
- [ ] Document SABnzbd `books` category.
- [ ] Document indexer/metadata setup without including credentials.
- [ ] Document backup/restore behavior.
- [ ] Document containment tests and expected PASS output.
- [ ] Document private mobile access if enabled.
- [ ] Explicitly state that the feature is for media/content the user is authorized to access and store.

---

## 11. Dependency and image requirements

Before implementation is considered release-ready:

- [ ] Select the book-discovery/manager application after reviewing active maintenance status and Windows/Docker compatibility.
- [ ] Use an official or well-established container image.
- [ ] Pin the application to a reviewed version rather than relying on an unconstrained `latest` tag for release promotion.
- [ ] Prefer an immutable digest where practical.
- [ ] Record the selected version and upgrade process in documentation.
- [ ] Review release notes before future upgrades.

---

## 12. Release-blocking security rules

The next release must not ship if any of the following are true:

- [ ] qBittorrent can obtain non-VPN egress.
- [ ] Normal startup can report ready after privacy verification fails.
- [ ] qBittorrent is attached to a network other than the Gluetun network namespace.
- [ ] Plex receives write access to the final movie/TV libraries.
- [ ] Plex receives `/data/downloads` access.
- [ ] Plex is attached to ARR/download networks.
- [ ] A new service unnecessarily receives access to secrets, downloads, or unrelated media libraries.
- [ ] A normal plaintext backup contains provider credentials, API keys, WireGuard private material, or other protected tokens.
- [ ] A new UI is publicly exposed by default.
- [ ] A required containment or backup-security test fails.

Any checked item in this section is a release blocker and must be resolved before shipping.

---

## 13. Release completion checklist

- [ ] PR #25 merged only after its full validation gate is recorded.
- [ ] Book feature implemented on a separate reviewed branch/PR.
- [ ] Compose config validated on Windows.
- [ ] Privacy gate passed.
- [ ] All containment tests passed.
- [ ] Backup-security tests passed.
- [ ] Existing Plex/Jellyfin/Seerr workflows regression-tested.
- [ ] End-to-end book discovery/acquisition/import validated.
- [ ] Documentation updated.
- [ ] Secrets review completed.
- [ ] Image versions/digests reviewed and pinned for release.
- [ ] Rollback path documented.
- [ ] Final PR review completed.
- [ ] Release notes prepared.

---

## 14. Change log for this living document

When changing release scope, append an entry here so decisions remain auditable.

| Date | Change | Reason |
| --- | --- | --- |
| 2026-08-16 | Initial next-release requirements created | Capture PR #25 release gates and planned book discovery work in one source of truth |
