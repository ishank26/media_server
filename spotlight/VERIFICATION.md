# Lumen verification — 2026-10-17

## Source and independent review

- Rust stable 1.99.1 installed in the owner account using the official rustup
  binary and its published SHA256; shell profile unchanged.
- `cargo test --locked`: 8 passed. `cargo clippy --locked --all-targets -- -D warnings` passed.
- `/usr/bin/python3 -m unittest discover -s tests -v`: 3 passed.
- GTK CSS parsed and Python sources compiled. Native rendered images inspected.
- Independent GPT-6.1 Sol / Medium review found and closed app override eviction,
  asynchronous lane ordering, exact-name candidate starvation and installer
  cleanup issues. Follow-up review accepted installer quiescence, exact unit
  state checks, shortcut preservation and serialized rollback.

## Live owner-account installation

- Installed backend, GTK shell, desktop entry and Super+Space shortcut under the
  owner's home. Existing Alt+Space window menu retained.
- Dedicated SQLite state directory 0700; database, WAL and SHM all 0600.
- User index timer enabled/active. First scan: 113,276 files, 70 applications,
  114,738 passages, first 1,024 embeddings. Initial service exit 0/success;
  peak cgroup memory approximately 256 MiB. Remaining embeddings resume in batches.
- Existing owner-only loopback EmbeddingGemma 2 worker reused without configuration
  edits. Model identity includes exact checkpoint, BF16 mean pooling, L2, 768
  dimensions and consistent search/document prefixes; no external inference.
- Synthetic file fixture: natural-language tree-care query selected orchard.txt
  first as a semantic match, hybrid mode, 97 ms. Temporary source fixture removed;
  synthetic private test index retained outside Git.
- Preview application query: hybrid results, 153 ms, using actual local vectors.
- Live GTK smoke passed real search, immediate filter narrowing, keyboard
  selection, valid GIO app metadata, stale-action prevention and singleton
  hide/reopen; final native screenshot inspected.
- Actual GIO application dispatch passed using a harmless synthetic .desktop
  entry that touched a disposable receipt. No unrelated application launched.

## Limits and resume

Embedding coverage is partial, visibly reported in the launcher. Files outside
supported text formats (including PDF/Office/image/audio/video) have filename/path
search only. Search is user-scoped within documented readable roots and privacy
exclusions, not unrestricted access to every filesystem. No OCR/transcription.

This is a tested current-session user install, not reboot acceptance. After next
login/reboot, check Super+Space and `systemctl --user status lumen-index.timer`.
Use `~/.local/bin/lumen-search status` for current coverage. Request refresh with
Ctrl+R. A constrained/unavailable local model keeps keyword search usable.

Runtime state, install backups, screenshots and synthetic indexes are private
under ~/.local/share/lumen-search and ~/.local/state/lumen-search*. No handoff,
Hermes or knowledge-ingestion scope was changed. Protected X6, Toshiba, existing
host services, credentials and assistant stores were untouched.
