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

Status: **Implementation in draft PR #26; Windows validation pending**

Implementation branch:

```text
feat/book-discovery
```

Draft PR:

```text
#26 — Add isolated Bindery book discovery and Usenet acquisition
```

Selected application:

```text
Bindery v1.31.0
```

Current static state:

- [x] Bindery selected after current upstream maintenance/documentation review.
- [x] Bindery version pinned to `v1.31.0` in the release-candidate Compose file.
- [x] GitHub `security-static` workflow passes on the current PR #26 implementation head.
- [x] qBittorrent Compose configuration remains unchanged by PR #26.
- [ ] Resolve and pin the immutable multi-platform GHCR digest for the exact validated Bindery image before release promotion.
- [ ] Complete the Windows + Docker Desktop validation gate before PR #26 leaves draft/release-blocked state.

The next release should add a self-hosted book discovery/request workflow without weakening any inherited privacy or containment boundary.

### Required product behavior

- [ ] Provide a mobile-friendly book discovery/search UI and validate it live.
- [ ] Support title, author, and series discovery and validate it live.
- [ ] Allow a discovered book to be added to a wanted/acquisition queue and validate it live.
- [ ] Import completed books into a canonical final library and validate it live.
- [x] Use `/data/media/books` as the default final book-library path unless a reviewed migration changes it.
- [x] Keep `/data/media/movies` and `/data/media/tv` unchanged in the implementation diff.
- [x] Document the full flow from discovery to completed library import.
- [x] Keep acquisition/management separate from optional reading frontends.

### Book application selection

- [x] Select an actively maintained book-discovery/manager application: Bindery.
- [x] Confirm upstream Docker support.
- [ ] Confirm Windows + Docker Desktop behavior on the integration host.
- [x] Confirm upstream support for the required metadata/discovery workflow.
- [x] Confirm upstream SABnzbd/Newznab support.
- [x] Review authentication, API-key, telemetry, and secret-storage behavior for the planned deployment.
- [x] Review backup/restore requirements and classify the complete Bindery config tree as secret-bearing.
- [x] Pin a reviewed application version for the release candidate (`v1.31.0`).
- [ ] Pin the immutable multi-platform image digest before release promotion.

---

## 3. Initial acquisition scope

The first book implementation uses the already-isolated SABnzbd path. Torrent acquisition remains out of scope for this release candidate.

### Required

- [ ] Book acquisition works through SABnzbd in live Windows validation.
- [ ] Provider-facing Usenet traffic uses TLS during the live book test.
- [ ] Create and validate a dedicated SABnzbd category named `books`.
- [x] Configure Bindery and SABnzbd to share the canonical `/data/downloads` container path.
- [ ] Confirm Bindery imports successfully from the shared Docker-visible download path.
- [x] Avoid Remote Path Mapping by using the same `/data/downloads` path in both containers.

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

- [x] Add dedicated `book_usenet` acquisition/control network.
- [x] Configure only Bindery and SABnzbd on `book_usenet`.
- [x] Keep Bindery off `download_control`, `arr_control`, `plex_net`, and `jellyfin_net`.
- [x] Keep SABnzbd bounded to `usenet_control` and `book_usenet` in Compose.
- [x] Add containment checks for Bindery's exact network membership and SABnzbd's bounded network membership.
- [ ] Prove Bindery/SABnzbd resolution and isolation checks pass on Windows.
- [x] Keep Prowlarr off download-client/book-acquisition networks; configure Newznab directly in Bindery for this release.

Preferred initial topology:

```text
Phone / browser
      |
      v
Bindery
      |
      +--> metadata / direct Newznab indexer
      |
      +--> SABnzbd via book_usenet
              |
              v
        /data/downloads
              |
              v
          Bindery
              |
              v
      /data/media/books
```

The initial design remains independent of the qBittorrent/Gluetun namespace.

---

## 5. Storage and permissions

- [x] Add the host folder corresponding to `/data/media/books` in `scripts/create-folders.ps1`.
- [x] Give Bindery read/write access only to `/config`, `/data/media/books`, and `/data/downloads`.
- [x] SABnzbd retains read/write access to `/data/downloads`.
- [x] SABnzbd does not receive `/data/media/books`.
- [x] Plex movie/TV mounts remain read-only and unchanged.
- [x] Jellyfin movie/TV mounts remain read-only and unchanged.
- [x] Plex receives no book mount.
- [x] Add Docker-inspect containment coverage for Bindery's exact mount set.
- [ ] Prove the Bindery mounts/import behavior on the Windows integration host.

---

## 6. Ports and exposure

All new administration/discovery UIs must be private by default.

- [x] Bind Bindery to `${APP_BIND_IP}:8787`.
- [x] Inherit the repository default `APP_BIND_IP=127.0.0.1`.
- [x] Add no router port forwarding.
- [x] Add no Tailscale Funnel/public exposure.
- [x] Document optional deliberate tailnet-only Tailscale Serve access after local validation.
- [x] Document the local URL as `http://localhost:8787`.

---

## 7. Secrets and configuration

- [x] Do not commit provider credentials, API keys, session tokens, account tokens, passwords, or claim tokens.
- [x] Do not add secret values to `.env.example`.
- [x] Treat the complete Bindery `/config` tree as secret-bearing because it can contain SQLite/application/auth/download-client/indexer state.
- [x] Exclude the complete Bindery config tree rather than attempting unsafe field-level scrubbing.
- [x] Document Bindery post-restore reconfiguration.
- [x] Preserve existing qBittorrent, Gluetun, SABnzbd, and Plex secret boundaries in the implementation.
- [x] Keep Plex named-volume credentials/database state outside the normal plaintext ZIP backup.

---

## 8. Backup and restore

- [x] Update `scripts/backup-config.ps1` so `config\bindery` is never staged into the normal plaintext backup.
- [x] Keep a defensive post-staging check that removes Bindery config if future staging logic regresses.
- [x] Extend `scripts/test-backup-security.ps1` to reject a backup containing `config\bindery`.
- [x] Add `[PASS] BINDERY_SECRET_CONFIG_EXCLUDED` evidence on successful testing.
- [x] Update restore documentation for Bindery's excluded configuration and local reconfiguration requirements.
- [ ] Run `scripts/test-backup-security.ps1` successfully on Windows.
- [ ] Confirm a generated sanitized archive contains no Bindery config or new secrets.
- [ ] Validate restore behavior on Windows.

---

## 9. Containment tests

PR #26 extends `scripts/test-containment.ps1` with book-specific structural and DNS-isolation checks. Bindery is distroless/no-shell, so its own network and mount boundaries are verified with `docker inspect`; actual write/import ability is proven end-to-end.

Book-specific checks implemented:

- [x] `SAB_BOOK_LIBRARY_ABSENT`
- [x] `SAB_NETWORKS_BOUNDED`
- [x] `BINDERY_EXACT_NETWORK_ISOLATION`
- [x] `BINDERY_REQUIRED_MOUNTS_RW`
- [x] `SAB_CAN_RESOLVE_BINDERY`
- [x] `PROWLARR_CANNOT_RESOLVE_BINDERY`
- [x] `SEERR_CANNOT_RESOLVE_BINDERY`
- [x] `SEERR_PLEX_CANNOT_RESOLVE_BINDERY`
- [x] `PLEX_CANNOT_RESOLVE_BINDERY`
- [x] `JELLYFIN_CANNOT_RESOLVE_BINDERY`

Runtime requirement:

- [ ] All new book-specific containment checks pass on the Windows integration host.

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

- [ ] Bindery opens at `http://localhost:8787` and first-run admin setup succeeds.
- [ ] Book discovery/search returns expected metadata.
- [ ] A test book can be placed in the wanted queue.
- [ ] Bindery can test the SABnzbd client at `http://sabnzbd:8080`.
- [ ] A compatible Newznab book indexer can be tested in Bindery.
- [ ] An authorized test item can be sent to SABnzbd with category `books`.
- [ ] SABnzbd completes the test item using provider TLS.
- [ ] Bindery imports it into `/data/media/books`.
- [ ] Imported content is visible in Bindery's library.
- [ ] Cleanup behavior does not remove unrelated downloads or media.
- [ ] No book operation weakens or bypasses the qBittorrent privacy design.

---

## 11. Documentation

- [x] Update `README.md` architecture diagram.
- [x] Update the README service/URL table.
- [x] Add `docs/books.md` with the dedicated Bindery discovery/acquisition setup.
- [x] Document Bindery `v1.31.0` as the release-candidate version.
- [x] Document local URL/port `http://localhost:8787`.
- [x] Document `book_usenet` and the isolation rationale.
- [x] Document `/data/media/books`.
- [x] Document the shared `/data/downloads` import path.
- [x] Document the SABnzbd `books` category.
- [x] Document direct Newznab setup without credentials.
- [x] Document backup and restore behavior.
- [x] Document containment tests and expected PASS results.
- [x] Document optional tailnet-only mobile access after local validation.
- [x] State that the workflow is for content the user is authorized to access and store.

---

## 12. Dependency and upgrade policy

- [x] Use the established upstream Bindery GHCR image.
- [x] Avoid an unconstrained `latest` tag for release promotion.
- [x] Pin the release candidate to `v1.31.0`.
- [ ] Pin the reviewed immutable multi-platform digest for `v1.31.0`.
- [x] Review current upstream release/documentation for the selected release candidate.
- [x] Document that future upgrades require version/digest review and revalidation.
- [ ] Re-run privacy, containment, backup-security, and book E2E validation after the final image digest is pinned.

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
- [x] Bindery's immutable multi-platform image digest is not yet pinned. **Current release blocker.**
- [x] PR #26 has not yet completed its Windows integration validation. **Current release blocker.**

Any checked item in this section is a release blocker and must be resolved before shipping. Uncheck a blocker only after evidence demonstrates that the condition is no longer true.

---

## 14. Release completion checklist

- [x] PR #25 merged into `main` and established as the inherited baseline.
- [x] Book feature implemented on separate branch `feat/book-discovery` in draft PR #26.
- [x] Bindery selected and preliminary security/backup architecture reviewed.
- [x] Static repository security workflow passes on the current PR #26 implementation head.
- [ ] Immutable Bindery image digest resolved, reviewed, and pinned.
- [ ] Compose config validated on Windows.
- [ ] Privacy gate passed.
- [ ] All containment tests passed.
- [ ] Backup-security tests passed.
- [ ] Existing Plex/Jellyfin/Seerr/SABnzbd workflows regression-tested.
- [ ] End-to-end book discovery/acquisition/import validated.
- [x] Implementation documentation updated in PR #26.
- [x] Bindery secret-storage and plaintext-backup handling reviewed.
- [ ] Rollback path validated/documented for the final release candidate.
- [ ] Final PR review completed after live evidence is recorded.
- [ ] Release notes prepared.

---

## 15. Change log

Append a row whenever release scope, validation state, or a security requirement changes.

| Date | Change | Reason |
| --- | --- | --- |
| 2026-08-16 | Initial next-release requirements created | Capture the PR #25 baseline and planned book discovery work in one source of truth |
| 2026-08-16 | PR #25 marked merged and moved to inherited baseline | PR #25 merged into `main`; next release must preserve and regression-test its security properties |
| 2026-08-16 | Bindery v1.31.0 selected and draft PR #26 opened | Implement the book-discovery/SABnzbd workflow while preserving qBittorrent/Gluetun and media-server isolation |
| 2026-08-16 | Added explicit Bindery/SAB network, mount, and backup-security requirements | Keep book acquisition least-privilege and make Windows validation evidence release-blocking |
