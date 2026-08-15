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

## Credentials

Host-run automation accepts a PowerShell `PSCredential`. Do not place the qBittorrent password in `.env`, Compose, Git, or command-line text.

Create the credential interactively:

```powershell
$QbitCredential = Get-Credential -UserName admin -Message "qBittorrent Web UI credential"
```

Then run the scripts using the in-memory credential object:

```powershell
.\scripts\harden-qbittorrent.ps1 -Credential $QbitCredential
.\scripts\test-qbittorrent-policy.ps1 -Credential $QbitCredential
```

A later secrets-hardening work item adds protected local credential-file loading; the password must still remain outside `.env` and Git.

## Enforcement workflow

`harden-qbittorrent.ps1`:

1. Requires the qBittorrent container to be running.
2. Requires `tun0` to exist in qBittorrent's shared network namespace.
3. Authenticates to the Web API without printing the credential.
4. Reads current preferences and verifies every required key is supported.
5. Changes only security-owned preferences that are drifted.
6. Reads preferences again and fails if any required value is still non-compliant.
7. Performs no mutation when the client is already compliant.

`test-qbittorrent-policy.ps1` is read-only and reports one PASS/FAIL line for each required preference.

## Required negative test

After obtaining a test credential and confirming the client is compliant, deliberately change qBittorrent's network interface away from `tun0` in the Web UI. Then run:

```powershell
.\scripts\test-qbittorrent-policy.ps1 -Credential $QbitCredential
```

The test must exit non-zero and report `current_network_interface` as FAIL. Restore policy with:

```powershell
.\scripts\harden-qbittorrent.ps1 -Credential $QbitCredential
.\scripts\test-qbittorrent-policy.ps1 -Credential $QbitCredential
```

The second command must then pass.

## Security note

Do not pin `current_interface_address` to a dynamic VPN address. The security requirement is an explicit interface binding to the VPN interface, while Gluetun remains responsible for the namespace firewall and tunnel lifecycle.
