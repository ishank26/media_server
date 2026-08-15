# VPN Verification

The authoritative security check for qBittorrent's network/privacy boundary is:

```powershell
.\scripts\verify-privacy.ps1
```

`scripts/check-vpn.ps1` remains only as a compatibility wrapper and invokes the same harness.

## One-time security bootstrap

Under the Windows identity that will operate the stack:

```powershell
.\scripts\create-folders.ps1
.\scripts\setup-gluetun-control-auth.ps1
.\scripts\save-qbittorrent-credential.ps1
```

The Gluetun control credential is stored outside Git and mounted read-only. Its role is limited to VPN-status read/write and public-IP read routes used by privacy verification. Compose deliberately does not publish control-server port `8000`.

## Security boundary

qBittorrent uses:

```yaml
network_mode: service:gluetun
```

It therefore shares Gluetun's network namespace and has no independent Docker egress path. The namespace explicitly disables IPv6, uses DNS-over-TLS upstream resolution with IPv6 DNS disabled, and has no broad `FIREWALL_OUTBOUND_SUBNETS` exception.

Gluetun's firewall is the runtime kill switch. Docker health gates qBittorrent cold start but is not itself the runtime privacy control.

## Authoritative run

Start the current test stack, then run:

```powershell
.\scripts\verify-privacy.ps1
```

Expected terminal condition:

```text
ALL PRIVACY TESTS PASSED
```

For automation/evidence:

```powershell
.\scripts\verify-privacy.ps1 -Json
```

The harness checks running/health state, shared namespace, `tun0`, qBittorrent security preferences, IPv6 disablement, encrypted-DNS configuration, absence of LAN egress, VPN-vs-host public IP separation, live kill-switch TCP/DNS blocking, and VPN recovery. Raw public IPs are not emitted in the structured evidence.

## Kill-switch proof

The harness does not stop the Gluetun container. It uses Gluetun's authenticated internal control API to stop only VPN operation while leaving the namespace and firewall alive. Public HTTPS and a direct public-DNS probe must then fail. A `finally` cleanup restores VPN operation and the harness requires healthy connectivity to return through a public IP different from the Windows host.

This is stronger evidence than merely stopping a container or comparing two healthy-path IP addresses.

## Application connectivity

Radarr and Sonarr should reach qBittorrent through Docker networking:

```text
http://gluetun:8080
```

Do not restore a physical-LAN Gluetun egress exception if application connectivity fails. Diagnose Docker network membership and service addressing instead.

## Troubleshooting

### Control API reports unauthorized

Recreate the least-privilege local auth material and restart Gluetun so it reloads the TOML configuration:

```powershell
.\scripts\setup-gluetun-control-auth.ps1 -RotatePrivacyKey
docker compose up -d --force-recreate gluetun qbittorrent
```

Do not publish port `8000` or disable authentication as a troubleshooting shortcut.

### qBittorrent policy cannot be verified

Create/update its protected local credential:

```powershell
.\scripts\save-qbittorrent-credential.ps1
.\scripts\harden-qbittorrent.ps1
```

Then rerun the privacy harness.

### Gluetun is unhealthy

Inspect:

```powershell
.\scripts\logs.ps1 gluetun
```

Check the imported WireGuard profile and provider configuration. An unhealthy or unverifiable VPN state is a privacy-test failure; do not weaken the tests to proceed.

## Evidence and safety

Use the sanitized human transcript or `-Json` result in security PR evidence. Do not retain raw public IPs, keys, passwords, or WireGuard private material. The test uses neutral HTTPS/DNS probes and requires no torrent traffic.

Full check-by-check requirements are in [privacy-test-matrix.md](privacy-test-matrix.md).
