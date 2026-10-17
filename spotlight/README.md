# Lumen

A native Spotlight-style launcher for this Linux/Xfce desktop. Rust owns file
policy, incremental indexing, SQLite FTS5, embeddings and hybrid ranking. A small
GTK 3 shell provides the desktop interface without a browser or listening server.
The existing owner-only local **EmbeddingGemma 2** service supplies 768-dimensional
vectors; no API key, cloud call, model download or new model worker is needed.

## Plan and implemented architecture

1. Index installed desktop applications, visible files in the owner's home,
   `/usr/share`, `/usr/local/bin`, `/usr/local/share`, `/opt` and `/etc`.
2. Read supported user text/source files in bounded overlapping passages. Index
   other files by name/path; system paths are metadata only. Keep application
   descriptions and keywords for natural-language app discovery.
3. Commit each scan transactionally to a private SQLite database. Reuse unchanged
   records; replace changed passages and prune deleted/revoked entries. Resume
   embeddings in batches of four, prioritizing applications and text contents.
4. Show filename and FTS results first, then combine cosine similarity with exact
   name boosts. Query/document prefixes follow Google's EmbeddingGemma 2 catalog.
5. Present a keyboard-first, single-instance GTK launcher with file/app filters,
   contextual preview, reveal/copy actions, and visible degraded/indexing states.
6. Refresh under a low-priority, memory-limited user timer every five minutes.
   Gemma's existing RAM/VRAM/thermal gates and idle unload remain authoritative.

## Install and use

Requires the Rust stable toolchain, Debian `python3-gi`/GTK 3, an Xfce session,
systemd user manager, and the already installed local Gemma endpoint at
`127.0.0.1:18768`. This checkout includes a Cargo.lock for reproducible resolution.

```sh
cd /home/ishank/work/media_server/spotlight
~/.cargo/bin/cargo test --locked
/usr/bin/python3 scripts/install.py
```

Open **Lumen** from Applications, run `~/.local/bin/lumen`, or press **Super+Space**.
The installer preserves an existing conflicting shortcut and retains previous
Lumen files privately before replacement.

| Key | Action |
| --- | --- |
| Type | Search file names, text passages and applications |
| ↑ / ↓ | Select a result |
| Enter | Open file / launch application |
| Ctrl+Enter | Reveal enclosing folder |
| Ctrl+Shift+C | Copy selected path |
| Ctrl+1 / 2 / 3 | Everything / Applications / Files |
| Ctrl+R | Request a background refresh |
| Escape | Hide launcher |

```sh
~/.local/bin/lumen-search status
~/.local/bin/lumen-search search 'web browser'
~/.local/bin/lumen-search search --keyword -- 'report'
journalctl --user -u lumen-index.service -n 5 --no-pager
```

## Scope and privacy

“System search” covers readable user files and installed system metadata under
these roots, within a 250,000-file cap. It does not grant root access. Hidden
folders, other users, runtime databases, common credential names, private assistant
stores, the server handoff, virtual filesystems, backup/mount directories and
symlinks are excluded. Traversal stays on each root's filesystem. Content reads
use Linux `openat2` to refuse symlinks in every component and hard-linked files.
Likely credential-bearing text is not stored or embedded. These rules reduce
accidental ingestion; they are not a general secret detector.

Text extraction supports TXT, Markdown, RST, common source files, TOML, CSV and
TSV, up to 2 MiB/file and eight overlapping passages (~13,100 characters). PDFs,
Office files, images, audio and video are currently searchable by filename/path;
OCR, transcription and binary document extraction are future work. Semantic
coverage grows as pending batches complete. Indexing bounds and exclusions are
editable in `~/.config/lumen-search/config.json`; hard exclusions always apply.

State lives only in `~/.local/share/lumen-search` (0700, database/sidecars 0600).
It contains searchable text and vectors and should be treated as private.
No search history is stored. Results are checked against current scope and
readability. Application launch uses GIO desktop semantics, never a shell command
constructed from a query. App metadata never becomes a command in Rust.
The local endpoint has a fixed URL, proxies and redirects disabled, and exact
checkpoint/pooling/prefix identity binding. Missing resources or an unavailable
endpoint leave working keyword search and resumable pending embeddings.

## Verification and operational limits

`cargo test --locked` covers privacy policy, symlink/hardlink refusal, Unicode
passages, malformed vectors, query escaping, incremental refresh, deleted content
and immediate exclusion revocation. See `VERIFICATION.md` for actual host evidence.
User timer enablement is not reboot acceptance; test the shortcut after login and
reboot separately. GTK uses the existing Debian desktop libraries. The backend
can be replaced by any frontend speaking its JSON CLI contract.

Stop background indexing with:

```sh
systemctl --user disable --now lumen-index.timer
systemctl --user stop lumen-index.service
```

Remove the shortcut only if its current value still equals `~/.local/bin/lumen`:
`xfconf-query -c xfce4-keyboard-shortcuts -p '/commands/custom/<Super>space' -r`.
Installed code/desktop/unit files are under the dedicated `lumen-search` names;
retain the private index and install backups until any uninstall is reviewed.

Sources: [EmbeddingGemma overview](https://ai.google.dev/gemma/docs/embeddinggemma),
[official prompt catalog](https://huggingface.co/google/embeddinggemma-2/blob/main/config_sentence_transformers.json).
