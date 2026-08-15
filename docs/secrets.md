# Local Secrets and Credential Boundaries

Security-sensitive credentials live outside the Git repository under the configured media-server root.

## Default layout

```text
C:\MediaServer\secrets\
  qbittorrent\
    credential.xml          # DPAPI-protected PSCredential for host scripts
  gluetun\
    privacy-test-api-key    # reserved for privacy harness control role
    port-sync-api-key       # separate key for optional port-forward read role
    control-auth.toml       # Gluetun route/role authorization config
```

The exact filenames can evolve, but the security boundary does not: credentials are separated by purpose, protected by local ACLs, excluded from Git and ordinary config backups, and never supplied through normal command-line text.

## Provisioning

Run:

```powershell
.\scripts\create-folders.ps1
```

The script creates the secret root and, when `icacls.exe` is available, removes inherited permissions and grants access to the current Windows identity and SYSTEM.

Create the qBittorrent credential with:

```powershell
.\scripts\save-qbittorrent-credential.ps1
```

Gluetun control-server keys are created by the security feature that owns the route. The privacy harness and optional port-forward sync must use distinct keys/roles; do not reuse a broad administrator credential.

## WireGuard material

Treat the complete imported WireGuard profile as a secret even though Gluetun expects it under:

```text
C:\MediaServer\config\gluetun\wireguard\wg0.conf
```

The normal backup script excludes this file. Do not paste it, its private key, or Gluetun/qBittorrent credentials into GitHub issues, pull requests, logs, screenshots, or chat transcripts.

## Backups

`backup-config.ps1` never includes the external `secrets` directory and removes known secret-bearing files from the staged configuration before creating an archive. A secret-inclusive plaintext archive is refused.

If disaster recovery requires secret retention, use a separately verified encrypted/protected destination. Keep that process outside the normal portable config ZIP.

## Execution identity

DPAPI-protected CLIXML is tied to the Windows user/computer context that created it. Run automation under the intended long-lived execution identity and recreate the credential after account or machine migration.
