# Security-Critical Container Versions

Promoted Gluetun and qBittorrent images are immutable repository inputs. A routine `docker compose pull` must not silently change either security-critical runtime.

## Approved image set

| Component | Readable release/tag | Immutable image reference | Upstream evidence | Approved | Validation state |
| --- | --- | --- | --- | --- | --- |
| Gluetun | `v3.41.3` | `ghcr.io/qdm12/gluetun:v3.41.3@sha256:fa19cc76b2af13d57a8d3dc3066f2ada061b1c761b8aecf989b3877c0486e027` | Gluetun release `v3.41.3`, revision `3d1e20c`; official GHCR package lists the stable tags and multi-platform digest. `v3.41.3` fixes the port-forwarding deadlock in `v3.41.2`. | 2026-08-15 | Static pin approved; live privacy promotion pending SEC-003 integration evidence |
| qBittorrent | LinuxServer `5.2.3_v2.0.14-ls471` | `ghcr.io/linuxserver/qbittorrent:5.2.3_v2.0.14-ls471@sha256:6816d2b144b1eb97665f886e41e18a14d026ba78c9d0953fc68a1211ea819433` | LinuxServer GitHub Container Registry package lists the tag and multi-platform digest | 2026-08-15 | Static pin approved; live policy/privacy promotion pending SEC-003 integration evidence |

The digest after `@sha256:` is the multi-platform image-index digest, so the repository selects immutable platform manifests while retaining a readable upstream tag.

## Upgrade workflow

Pinning is an upgrade gate, not a freeze. For every Gluetun or qBittorrent image change:

1. Read current upstream release/security notes and identify the exact stable tag to evaluate.
2. Resolve the exact registry digest from the registry that will appear in `docker-compose.yml`.
3. Change the readable tag and digest together in one pull request.
4. Update this file with the new release/tag, digest, source evidence, and approval date.
5. Run `scripts/test-image-pinning.ps1` and `docker compose config`.
6. Start through `scripts/start.ps1`; do not bypass the normal privacy gate for promotion.
7. Run qBittorrent policy enforcement/test and the complete `scripts/verify-privacy.ps1` failure/recovery suite on the Windows + Docker Desktop integration host.
8. Record sanitized PASS/FAIL evidence and the test date in the upgrade PR. An unrun live check is not PASS.
9. Merge only when repository review requirements and all applicable privacy checks are green.

## Rollback

If an upgrade changes VPN/firewall/client behavior or any mandatory privacy check fails, restore the previous known-good references from Git history and rerun the full privacy suite before declaring the rollback promoted.

Do not replace either security-critical reference with `:latest`, a floating major/minor tag, or a tag without an immutable digest.

## Scope

This security gate currently requires immutable references for Gluetun and qBittorrent because they directly implement the VPN/firewall/download privacy boundary. Other application images can be brought under the same controlled-upgrade policy in a later supply-chain expansion without weakening this minimum gate.

## Image-pinning debt

Bindery is pinned at `ghcr.io/vavallee/bindery:v1.46.0@sha256:5129bfd5e86641d9f836b7872d6d6dd3fb871c07f3cc3d035d4612a549243b36`
(amd64, resolved from the v1.46.0 tag on 2026-10-27). The move off the v1.31.0
release candidate was required because v1.31 exposes no auto-grab or missing-book
search setting over its API, so wanted books were never swept automatically. The
upgrade was taken with a full config-volume backup
(`~/.local/state/bindery-backup-20261027-004629`, SQLite integrity `ok`, schema 75,
41 books / 3 indexers / 1 download client) and is accepted only after the library,
indexers and client survived the schema migration and a grab still imports.

The current floating `:latest` debt is SABnzbd, Jellyfin, Radarr, Sonarr, and Prowlarr. Homepage and Uptime Kuma use version tags without immutable digests. Those services are not part of the VPN privacy boundary, but each should be converted to a reviewed tag-plus-digest in a dedicated upgrade PR; do not silently treat `docker compose pull` as validation.
