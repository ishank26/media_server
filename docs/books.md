# Book discovery and acquisition with Bindery

This release candidate adds Bindery as a separate book discovery and acquisition workflow. It is intentionally independent of the qBittorrent/Gluetun torrent namespace and uses SABnzbd over the dedicated `book_usenet` Docker network.

Use this workflow only for books/content you are authorized to access and store.

## Architecture

```text
Phone / browser
      |
      v
Bindery :8787
  |   \
  |    +--> metadata + directly configured Newznab indexer(s)
  |
  +--> SABnzbd :8080 (book_usenet only)
          |
          +--> Usenet provider over TLS
          |
          v
   /data/downloads
          |
          v
       Bindery
          |
          v
 /data/media/books

Public-domain discovery lane
  Project Gutenberg / Standard Ebooks
          |
          v
 authorized EPUB/download
          |
          v
 /data/media/books
```

Important boundaries:

- qBittorrent remains `network_mode: service:gluetun` and is not used by the initial book workflow;
- Bindery joins only `book_usenet`;
- SABnzbd joins `usenet_control` and `book_usenet` but receives no final book-library mount;
- Bindery does not join `download_control`, `arr_control`, `plex_net`, or `jellyfin_net`;
- Prowlarr remains off the download-client networks;
- the Bindery UI is loopback-bound by default through `APP_BIND_IP=127.0.0.1`.

## Release-candidate image

The Compose file currently pins Bindery to:

```text
ghcr.io/vavallee/bindery:v1.31.0
```

Do not change this to `latest`. Before release promotion, resolve and review the immutable multi-platform digest for the exact validated image and add the digest to Compose.

Bindery's container is distroless and does not include a normal interactive shell. The repository therefore validates its Docker network and mount topology through `docker inspect` rather than relying on `docker exec bindery sh ...`.

## Storage

Bindery uses the repository's canonical shared paths rather than its upstream default mount names:

```text
Bindery config:     /config
Book library:       /data/media/books
Shared downloads:   /data/downloads
```

On the Windows host these map below `MEDIA_SERVER_ROOT`, for example:

```text
C:\MediaServer\config\bindery
C:\MediaServer\data\media\books
C:\MediaServer\data\downloads
```

Using `/data/downloads` in both Bindery and SABnzbd avoids a Remote Path Mapping for this deployment.

## Start the release candidate

From the repository root on the Windows integration host:

```powershell
git switch feat/book-discovery
git pull
.\scripts\create-folders.ps1
docker compose config --quiet
.\scripts\start.ps1
```

Normal startup must still finish with:

```text
PRIVACY GATE PASSED
```

That privacy gate remains authoritative for qBittorrent even though the initial book path is Usenet-only.

Open Bindery locally at:

```text
http://localhost:8787
```

Complete first-run setup and create the local administrator account.

## SABnzbd category

Create a SABnzbd category named:

```text
books
```

Keep the category path blank unless a later reviewed design requires a subfolder. The shared completed-download tree remains under `/data/downloads`, and Bindery performs the final import into `/data/media/books`.

## Configure SABnzbd in Bindery

In Bindery, add a SABnzbd download client with:

```text
Host:       sabnzbd
Port:       8080
Use SSL:    No
API key:    <your SABnzbd API key>
Category:   books
```

Use Bindery's connection test before saving.

The `http://sabnzbd:8080` connection is inside the private Docker network. The provider-facing NNTP connection is separate and must continue to use TLS as documented in `docs/usenet.md`.

Do not put the SABnzbd API key in Git, `.env.example`, issues, screenshots, or chat logs.

## Configure a book indexer

For the initial isolated design, configure a compatible Newznab indexer directly in Bindery.

Do not add Bindery to `arr_control` or add Prowlarr to `book_usenet` merely to reuse the existing Prowlarr container. Keeping the book manager and download client on their dedicated network preserves the least-privilege topology.

Store any indexer credentials only through Bindery's local configuration UI.

## Public-domain and authorized free-book lane

The same release also supports a separate, explicitly legal discovery lane for books that a source offers for authorized download. Initial sources are:

- Project Gutenberg for public-domain works;
- Standard Ebooks for carefully produced public-domain editions.

This lane does **not** add another Docker download service or network. Discovery/download remains user-initiated through the source's official site unless a future reviewed integration uses an official API/feed with clear redistribution/download rights.

For an authorized EPUB or other supported file obtained from one of these sources:

1. verify the source page identifies the work/edition as available for legal download in your jurisdiction;
2. download the desired edition from the source's official download page;
3. place/import the file into `/data/media/books` using the normal Bindery library/import workflow;
4. keep source/provenance metadata where practical so the origin of the edition can be identified later.

Do not add scrapers, mirrors, bypasses, or integrations for shadow libraries or sources that do not clearly authorize distribution. LibGen-style acquisition is outside this release scope.

Public-domain discovery must not introduce:

- qBittorrent connectivity;
- Gluetun connectivity;
- additional SABnzbd permissions;
- public exposure of Bindery;
- credentials committed to the repository.

## Initial acquisition policy

The automated acquisition path for the first book release is intentionally **Usenet-only**.

Do not configure:

- qBittorrent as a Bindery download client;
- a Torznab/torrent acquisition path;
- a direct Bindery connection to Gluetun;
- an alternate direct qBittorrent route.

Torrent support can be evaluated later, but it must preserve the existing qBittorrent/Gluetun fail-closed architecture and receive its own privacy/containment review.

The public-domain lane above is a separate authorized/manual import path and does not change this automated-acquisition rule.

## End-to-end validation

Use a legal/authorized test item and validate this complete flow:

1. Search for a book by title or author in Bindery.
2. Add it to the wanted queue.
3. Confirm the configured Newznab source returns an eligible result.
4. Send the item to SABnzbd using the `books` category.
5. Confirm the provider-facing SABnzbd connection is using TLS.
6. Confirm the completed job appears under `/data/downloads`.
7. Confirm Bindery imports the book into `/data/media/books`.
8. Confirm the book appears as imported/downloaded in Bindery.
9. Confirm unrelated downloads and existing movie/TV media are unchanged.

Also validate the public-domain lane with one public-domain title from Project Gutenberg or Standard Ebooks: download an offered edition from the official source, import it into `/data/media/books`, confirm Bindery recognizes the library item, and confirm no download-network permissions changed.

## Containment validation

Run:

```powershell
.\scripts\test-containment.ps1
```

Book-specific evidence includes:

```text
[PASS] SAB_BOOK_LIBRARY_ABSENT
[PASS] SAB_NETWORKS_BOUNDED
[PASS] BINDERY_EXACT_NETWORK_ISOLATION
[PASS] BINDERY_REQUIRED_MOUNTS_RW
[PASS] SAB_CAN_RESOLVE_BINDERY
[PASS] PROWLARR_CANNOT_RESOLVE_BINDERY
[PASS] SEERR_CANNOT_RESOLVE_BINDERY
[PASS] SEERR_PLEX_CANNOT_RESOLVE_BINDERY
[PASS] PLEX_CANNOT_RESOLVE_BINDERY
[PASS] JELLYFIN_CANNOT_RESOLVE_BINDERY
```

The Bindery image does not provide a shell, so actual write/import capability is proven by the end-to-end import test rather than a synthetic `touch` command inside the Bindery container.

## Backup security

Bindery stores its SQLite database and application secrets under `/config`. This can include download-client/indexer credentials, generated API material, authentication/session state, and other private configuration.

For that reason `scripts/backup-config.ps1` excludes the entire `config\bindery` tree from normal plaintext ZIP backups. It is never copied into the staging directory.

Validate with:

```powershell
.\scripts\test-backup-security.ps1
```

Expected evidence includes:

```text
[PASS] BINDERY_SECRET_CONFIG_EXCLUDED
```

After a sanitized restore, Bindery must be configured again locally unless its config was restored from a separately reviewed encrypted/protected backup.

## Mobile access

Do not expose Bindery publicly. Keep the initial release loopback-only until local validation is complete.

If private phone access is desired after validation, publish it deliberately through tailnet-only Tailscale Serve, for example:

```powershell
tailscale serve --bg localhost:8787
```

Review the existing Serve configuration first so adding Bindery does not accidentally replace another route. Do not use Tailscale Funnel or router port forwarding for the Bindery admin/discovery UI.

## Deferred follow-ups

Not required for this initial book release:

- torrent acquisition;
- automated scraping/downloading from public-domain websites (manual official-source import is included now);
- a dedicated ebook reading frontend such as Kavita;
- audiobook storage and Audiobookshelf;
- OPDS/mobile-reader rollout;
- automated encrypted backup of Bindery's secret-bearing config.

Treat each as a separate reviewed enhancement rather than widening this release's security scope.
