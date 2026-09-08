# External Drive Migration

Use this when you move from the laptop's internal drive to an external drive such as `E:`.

## Recommended target layout

```text
E:\MediaServer
├── config
└── data
    ├── downloads
    │   ├── complete
    │   └── incomplete
    └── media
        ├── movies
        └── tv
```

## Important Windows note

Windows drive letters can change. Before running Docker, confirm that your external drive is still mounted as the drive letter in `.env`.

If Windows changes the drive letter, either:

1. Update `.env`, or
2. Use Disk Management to assign a stable drive letter.

## Migration steps

### 1. Stop the stack

```powershell
.\scripts\stop.ps1
```

### 2. Create the target folder

```powershell
New-Item -ItemType Directory -Force -Path E:\MediaServer | Out-Null
```

### 3. Copy current files

Use `robocopy` so Windows can resume and preserve the folder structure.

```powershell
robocopy C:\MediaServer E:\MediaServer /E
```

`robocopy` may return non-zero exit codes for normal copy conditions. Review the summary rather than assuming every non-zero code is fatal.

### 4. Update `.env`

Change:

```env
MEDIA_SERVER_ROOT=C:/MediaServer
```

To:

```env
MEDIA_SERVER_ROOT=E:/MediaServer
```

Use forward slashes in the `.env` path.

### 5. Start the stack

```powershell
.\scripts\start.ps1
```

### 6. Verify apps

Open:

```text
qBittorrent: http://localhost:8080
Jellyfin:     http://localhost:8096
Radarr:       http://localhost:7878
Sonarr:       http://localhost:8989
Prowlarr:     http://localhost:19696
```

Confirm that Radarr, Sonarr, and Jellyfin still use the same container paths:

```text
/data/media/movies
/data/media/tv
/data/downloads/complete
/data/downloads/incomplete
```

Because the container paths did not change, the apps should not need to be rebuilt.

## Rollback

If something fails:

1. Stop the stack.
2. Change `.env` back to:

```env
MEDIA_SERVER_ROOT=C:/MediaServer
```

3. Start the stack again.

```powershell
.\scripts\start.ps1
```

## After migration

Do not delete the old `C:\MediaServer` folder until you confirm:

- qBittorrent opens
- Jellyfin sees libraries
- Radarr root folder is valid
- Sonarr root folder is valid
- Prowlarr can connect to Radarr/Sonarr
- VPN verification succeeds
