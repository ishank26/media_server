# qBittorrent Security Policy

qBittorrent shares Gluetun's network namespace, but it also enforces its own client-side privacy policy as defense in depth. Docker/Gluetun is the primary routing boundary; these qBittorrent settings prevent common application-level drift from weakening that boundary.

## Security-owned preferences

The repository owns these Web API preferences:

| Preference | Required value | Purpose |
| --- | --- | --- |
| `current_network_interface` | `tun0` | Bind qBittorrent to the VPN interface instead of Any Interface. |
| `upnp` | `false` | Disable router UPnP/NAT-PMP mappings. |
| `random_port` | `false` | Keep the listening port deterministic for controlled forwarding. |
| `web_ui_upnp` | `false` | Do not map the Web UI through UPnP. |
| `bypass_local_auth` | `false` | Require Web UI authentication even for loopback-origin requests. |
| `bypass_auth_subnet_whitelist_enabled` | `false` | Do not bypass authentication for trusted subnets. |
| `web_ui_csrf_protection_enabled` | `true` | Require CSRF protection. |
| `web_ui_clickjacking_protection_enabled` | `true` | Enable clickjacking protection. |
| `web_ui_host_header_validation_enabled` | `true` | Validate Host headers. |

If a future qBittorrent version removes or renames a required preference, the scripts fail closed. Update the repository only after identifying the supported equivalent; never fall back to `Any Interface` merely to make the test pass.

## Download-path policy

The same startup enforcement keeps future qBittorrent jobs inside the shared container paths that Sonarr and Radarr can import from:

| Preference | Required value |
| --- | --- |
| `save_path` | `/data/downloads/complete` |
| `temp_path_enabled` | `true` |
| `temp_path` | `/data/downloads/incomplete` |

These are default paths for new jobs; they do not relocate existing torrent data. They prevent qBittorrent from silently writing to an unmounted image-local `/downloads` directory, which breaks persistence and completed-download imports.

## Protected credential storage

Do not place the qBittorrent password in `.env`, Compose, Git, logs, or command-line text.

Provision the local secret directories, then save a DPAPI-protected `PSCredential`:

```powershell
.\scripts\create-folders.ps1
.\scripts\save-qbittorrent-credential.ps1
```

The default file is:

```text
C:\MediaServer\secrets\qbittorrent\credential.xml
```

`Export-Clixml` protects the credential for the Windows user/computer context that created it, and the bootstrap script restricts the file ACL to that identity and SYSTEM when `icacls.exe` is available.

The hardening and policy-test scripts load this protected file by default, so normal use does not put a password in the PowerShell command line:

```powershell
.\scripts\harden-qbittorrent.ps1
.\scripts\test-qbittorrent-policy.ps1
```

For temporary integration testing, callers may instead pass an in-memory `PSCredential` object:

```powershell
$QbitCredential = Get-Credential -UserName admin -Message "qBittorrent Web UI credential"
.\scripts\harden-qbittorrent.ps1 -Credential $QbitCredential
```

Do not copy the protected credential file between Windows identities and assume it remains usable; regenerate it under the intended execution identity.

## Enforcement workflow

`harden-qbittorrent.ps1`:

1. resolves a protected/in-memory credential without printing it;
2. requires the qBittorrent container to be running;
3. requires `tun0` to exist in qBittorrent's shared network namespace;
4. authenticates to the Web API;
5. reads current preferences and verifies every required key is supported;
6. changes only drifted security-owned or canonical download-path preferences;
7. reads preferences again and fails if any required value is still non-compliant;
8. performs no mutation when the client is already compliant.

`test-qbittorrent-policy.ps1` is read-only and reports one PASS/FAIL line for each required preference.

## Required negative test

After confirming the client is compliant, deliberately change qBittorrent's network interface away from `tun0` in the Web UI. Then run:

```powershell
.\scripts\test-qbittorrent-policy.ps1
```

The test must exit non-zero and report `current_network_interface` as FAIL. Restore policy with:

```powershell
.\scripts\harden-qbittorrent.ps1
.\scripts\test-qbittorrent-policy.ps1
```

The second command must pass.

## Security note

Do not pin `current_interface_address` to a dynamic VPN address. The security requirement is an explicit interface binding to the VPN interface, while Gluetun remains responsible for the namespace firewall and tunnel lifecycle.
