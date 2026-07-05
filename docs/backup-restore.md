# Backup and Restore

Back up app configuration separately from the media library.

## What to back up

The important app settings live here:

```text
C:\MediaServer\config
```

This includes settings for:

- Gluetun
- qBittorrent
- Jellyfin
- Radarr
- Sonarr
- Prowlarr

Your `.env` file is also important, but it contains sensitive values. Store it somewhere safe and do not commit it to GitHub.

## Create a backup

Run:

```powershell
.\scripts\backup-config.ps1
```

The script creates a zip file under:

```text
C:\MediaServer\backups
```

Example:

```text
C:\MediaServer\backups\media-server-config-20260705-190000.zip
```

## Restore from a backup

Run:

```powershell
.\scripts\restore-config.ps1 "C:\MediaServer\backups\media-server-config-YYYYMMDD-HHMMSS.zip"
```

The restore script:

1. Stops the Docker stack.
2. Moves the existing config folder to a timestamped safety folder.
3. Extracts the backup into `C:\MediaServer\config`.
4. Leaves the stack stopped so you can review before starting.

Start again with:

```powershell
.\scripts\start.ps1
```

## Restore safety folder

If config already exists, the restore script moves it to a folder like:

```text
C:\MediaServer\config-before-restore-YYYYMMDD-HHMMSS
```

Keep that folder until you confirm the restored apps work.

## Back up `.env`

Because `.env` contains VPN secrets, do not put it in GitHub.

Recommended options:

- Password manager secure note
- Encrypted cloud storage
- Offline USB backup

At minimum, save these values securely:

```env
MEDIA_SERVER_ROOT=...
LAN_SUBNET=...
WIREGUARD_PRIVATE_KEY=...
```

## How often to back up

Back up config after:

- First successful setup
- Adding indexers
- Connecting Radarr/Sonarr/Prowlarr
- Major Jellyfin library changes
- Before moving to an external drive
- Before moving to a mini PC

## Media backup note

This guide backs up app configuration only. It does not back up your media library under:

```text
C:\MediaServer\data
```

For long-term protection, use a second drive or another backup strategy for the media library.
