# Backup and Restore

Back up application configuration separately from the media library and from secret-bearing VPN/control credentials.

## Storage classes

The media-server root uses three different classes of data:

```text
C:\MediaServer\config\    # application configuration
C:\MediaServer\secrets\   # credentials and API keys; never in normal ZIP backups
C:\MediaServer\data\      # downloads and media; not handled by this config backup
```

Plex is intentionally different on Windows: its live `/config` and `/transcode` paths use Docker named volumes (`plex_config` and `plex_transcode`) rather than `C:\MediaServer\config`. Plex's official Docker guidance warns against a Windows-host bind mount for its database because the underlying filesystem path may not provide the file-locking semantics Plex expects.

The full WireGuard profile at `config\gluetun\wireguard\wg0.conf` is treated as secret-bearing because it contains the private key even though it lives under `config` for Gluetun compatibility.

SABnzbd's `sabnzbd.ini` is also treated as secret-bearing because it can contain NNTP provider credentials and SAB API keys.

Bindery's complete `config\bindery` tree and Prowlarr's complete `config\prowlarr` tree are treated as secret-bearing. Their persisted SQLite/application state can contain download-client credentials, tracker credentials, indexer credentials, generated API/session material, and authentication state. The normal backup process therefore does not stage or archive either directory.

## Create a normal backup

Run:

```powershell
.\scripts\backup-config.ps1
```

The script stages a copy of eligible `config` content, omits Bindery's secret-bearing config tree, removes Seerr runtime log directories and other known secret-bearing files, scans supported text configuration formats for private-key/API/WebUI credential material, and creates a sanitized ZIP under:

```text
C:\MediaServer\backups
```

Example:

```text
C:\MediaServer\backups\media-server-config-20260815-190000.zip
```

A normal archive must not contain:

- `wg0.conf` or a WireGuard `PrivateKey` value;
- Gluetun control-server authentication files/API keys;
- the DPAPI qBittorrent credential file;
- qBittorrent WebUI/API password material detected by the backup safety checks;
- SABnzbd's `sabnzbd.ini` containing NNTP credentials/API keys;
- the `config\bindery` tree.

The archive also does not contain Plex's `plex_config` or `plex_transcode` Docker named volumes because they are outside `C:\MediaServer\config`.

If the safety scan finds secret-bearing content that the script cannot safely exclude, the backup fails instead of creating an archive.

## Plex named-volume backup boundary

Treat `plex_config` as a separate backup class. It can contain Plex account/server tokens and the live Plex database, so do not copy it into an ordinary plaintext ZIP.

`docker compose down` preserves named volumes. **Do not use `docker compose down -v` unless you intentionally want to delete Plex configuration/database state.**

If Plex disaster recovery is required, back up the named volume using a separately reviewed encrypted/protected process appropriate for Docker Desktop. The repository's normal `backup-config.ps1` intentionally does not automate a plaintext export of this volume.

`plex_transcode` is temporary working data and ordinarily does not need disaster-recovery backup.

## Bindery config backup boundary

Bindery persists under:

```text
C:\MediaServer\config\bindery
```

Do not copy this directory into the normal plaintext config ZIP. If Bindery disaster recovery becomes important, use a separately reviewed encrypted/protected backup process for the directory or for a supported Bindery backup artifact, and verify restore behavior independently before relying on it.

The final book library under `C:\MediaServer\data\media\books` is media data and is outside the config ZIP just like movie/TV media.

## Secret-inclusive backups

`-IncludeSecrets` deliberately refuses to create a plaintext ZIP:

```powershell
.\scripts\backup-config.ps1 -IncludeSecrets
```

This must fail. If disaster-recovery policy requires retaining `C:\MediaServer\secrets`, the WireGuard profile, SABnzbd provider credentials, Bindery configuration, or Plex configuration, copy them only into a separately verified encrypted/protected destination using your approved mechanism. Do not add an unencrypted exception to this script.

## Restore from a sanitized backup

Run:

```powershell
.\scripts\restore-config.ps1 "C:\MediaServer\backups\media-server-config-YYYYMMDD-HHMMSS.zip"
```

The restore script:

1. stops the Docker stack;
2. moves the existing config folder to a timestamped safety folder;
3. extracts the sanitized backup into `C:\MediaServer\config`;
4. leaves the stack stopped for review.

A sanitized restore intentionally does **not** restore VPN/private-control credentials, SABnzbd's credential-bearing INI, Bindery's secret-bearing config tree, or the Plex named-volume database. Before normal startup:

1. re-import or regenerate a dedicated WireGuard profile with `scripts/import-wireguard-config.ps1`;
2. recreate the qBittorrent protected credential with `scripts/save-qbittorrent-credential.ps1` when needed;
3. recreate any Gluetun least-privilege control API credentials used by privacy verification or optional port synchronization;
4. reconfigure SABnzbd locally, including NNTP provider credentials, folders, categories, and its API integrations;
5. reconfigure Bindery locally, including its admin/auth state, Newznab indexer(s), SABnzbd connection, and `books` category unless a separately protected Bindery backup was restored;
6. separately restore/reclaim Plex if its named volume was not retained.

Then start through the repository's normal startup path.

## Restore safety folder

If config already exists, the restore script moves it to a folder like:

```text
C:\MediaServer\config-before-restore-YYYYMMDD-HHMMSS
```

Keep that folder only until the restored applications are verified. It can itself contain secret-bearing historical configuration, including Bindery state, so protect and remove it appropriately rather than treating it as an ordinary backup.

## `.env`

The preferred full WireGuard import keeps the VPN private key out of `.env`. Treat `.env` as local configuration and keep it out of Git. If a legacy/provider configuration puts a secret in `.env`, store any recovery copy only in protected storage.

## How often to back up

Create a sanitized config backup after meaningful application configuration changes and before storage/host migrations or major upgrades. The backup does not replace separate media-library, Bindery protected-config, or Plex named-volume backup strategies.

## Validation

For a release/security change, expand a newly created archive into a temporary directory and confirm known secret filenames, the Bindery config tree, and secret values are absent. Also run:

```powershell
.\scripts\test-backup-security.ps1
```

Expected book-release evidence includes:

```text
[PASS] BINDERY_SECRET_CONFIG_EXCLUDED
```

and the required negative test:

```powershell
.\scripts\backup-config.ps1 -IncludeSecrets
```

The command must refuse the plaintext secret-inclusive archive.
