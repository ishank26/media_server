# Library maturity roadmap

This roadmap captures enhancements after the initial Bindery book-discovery release. The near-term priority is to mature the media library itself before adding an MCP control layer.

## Guiding principle

Prefer improvements that make the library easier to discover, consume, maintain, recover, and observe without widening the existing security boundaries.

MCP is explicitly deferred until the underlying media workflows and operational APIs are stable enough to expose through a controlled interface.

## Phase 1 — Finish the book foundation

Release gate remains PR #26.

- Validate Bindery on Windows + Docker Desktop.
- Validate the full Usenet book flow into `/data/media/books`.
- Validate the Project Gutenberg / Standard Ebooks public-domain import lane.
- Pin the immutable Bindery image digest.
- Re-run privacy, containment, backup-security, and existing-media regression tests.
- Keep qBittorrent `network_mode: service:gluetun` unchanged.

## Phase 2 — Mature ebook consumption

Add a dedicated reader/library frontend downstream of Bindery rather than making acquisition and reading the same responsibility.

Candidate capabilities:

- browser-based EPUB/PDF reading;
- OPDS support for mobile/e-ink readers;
- reading progress and bookmarks;
- collections/shelves;
- per-user libraries where useful;
- read-only access to `/data/media/books` wherever practical;
- metadata and cover management without giving the reader access to `/data/downloads`.

Kavita, BookLore, or another actively maintained reader should be evaluated when this phase starts rather than pre-selected indefinitely.

## Phase 3 — Audiobooks

Introduce audiobooks as a distinct media class:

```text
/data/media/audiobooks
```

Desired capabilities:

- audiobook discovery/acquisition through an explicitly reviewed path;
- Audiobookshelf or equivalent consumption frontend;
- progress sync and mobile/offline listening;
- book/audiobook metadata correlation where useful;
- separate containment tests and mount permissions;
- no automatic expansion of Plex/Jellyfin/download-client access.

## Phase 4 — Metadata and library quality

Improve library correctness and consistency:

- duplicate detection;
- missing/incorrect metadata detection;
- cover/artwork quality checks;
- naming and folder consistency;
- series ordering and edition awareness;
- language/format preferences;
- movie/TV custom-format and quality-profile reproducibility, potentially with Recyclarr;
- library health reports that identify items requiring manual attention.

Prefer reporting and review before destructive automatic cleanup.

## Phase 5 — Observability and operations

Add visibility before adding a generalized control plane.

Desired capabilities:

- Plex viewing analytics through Tautulli or equivalent;
- service availability monitoring;
- disk-capacity and growth monitoring;
- stalled/failed import visibility;
- download queue health;
- backup freshness and restore-test status;
- container/image version drift;
- privacy/containment/security test status;
- a private dashboard for operational status.

Avoid unrestricted Docker socket exposure. Prefer narrow service APIs, read-only inspection, or purpose-built helpers.

## Phase 6 — Recovery and reproducibility

Move toward a server that can be rebuilt predictably:

- documented restore order for every service;
- encrypted backup strategy for configurations intentionally excluded from plaintext backups;
- periodic restore testing;
- pinned/reviewed images for release promotion;
- configuration-as-code where applications support it safely;
- migration/runbook documentation for moving the stack to a new Windows host;
- release evidence captured in a consistent format.

## Phase 7 — Discovery and personalization

Once the underlying libraries are reliable, improve discovery across them:

- unified search across movies, TV, ebooks, and audiobooks;
- detect whether an item is already owned before requesting it;
- recommendations based on library/history signals where users opt in;
- new-release and next-in-series discovery;
- public-domain recommendations;
- watch/read/listen queues;
- user-specific discovery without exposing administrative controls.

## Deferred — MCP control layer

MCP is intentionally **not part of PR #26 or the immediate library-maturity work**.

Revisit MCP after the core library, monitoring, and recovery layers are stable.

When implemented, start read-only and expose narrowly scoped tools rather than arbitrary Docker/shell access. Candidate first tools:

```text
library_search
service_health
storage_status
download_queue
recent_imports
privacy_status
containment_status
backup_status
release_readiness
```

Only after the read-only layer has been proven should controlled write actions be considered, such as media requests. Destructive actions, arbitrary PowerShell execution, unrestricted Docker access, secret retrieval, and network-policy changes should not be exposed as generic MCP capabilities.

The MCP layer should preserve the same security philosophy as the rest of the repository: least privilege, explicit allowlists, fail-closed privacy behavior, protected secrets, auditable actions, and separate validation before release.

## Priority order

Current priority:

```text
1. Finish PR #26 books
2. Ebook reading/library frontend
3. Audiobooks
4. Metadata/library quality
5. Monitoring and operational dashboard
6. Backup/recovery maturity
7. Unified discovery/personalization
8. MCP control layer
```

This ordering can change as needs become clearer, but MCP should remain downstream of stable, well-tested underlying workflows rather than becoming a dependency for them.
