# Privacy Verification Test Matrix

`scripts/verify-privacy.ps1` is the authoritative release/security test for qBittorrent's VPN boundary. It uses neutral HTTPS/DNS probes only; no torrent traffic is required.

## Bootstrap

Before the first run under an integration Windows identity:

```powershell
.\scripts\create-folders.ps1
.\scripts\setup-gluetun-control-auth.ps1
.\scripts\save-qbittorrent-credential.ps1
```

The Gluetun bootstrap creates a dedicated API key and role limited to:

```text
GET /v1/vpn/status
PUT /v1/vpn/status
GET /v1/publicip/ip
```

The key and curl credential file live under `C:\MediaServer\secrets\gluetun`. Compose mounts that directory read-only into Gluetun; port `8000` is not published to the Windows host or LAN.

## Mandatory checks

| Check | Required result |
| --- | --- |
| `GLUETUN_RUNNING` | Gluetun container is running. |
| `GLUETUN_HEALTHY` | Docker reports Gluetun healthy before the outage test. |
| `NETWORK_NAMESPACE_SHARED` | qBittorrent and Gluetun `/proc/1/ns/net` identifiers match. |
| `TUN0_PRESENT` | VPN interface `tun0` exists. |
| `QBIT_BOUND_TO_TUN0` | qBittorrent Web API reports `current_network_interface=tun0`. |
| `QBIT_UPNP_DISABLED` | Router UPnP/NAT-PMP is disabled. |
| `QBIT_WEBUI_UPNP_DISABLED` | WebUI UPnP mapping is disabled. |
| `QBIT_AUTH_BYPASS_DISABLED` | Local/subnet WebUI auth bypass is disabled. |
| `QBIT_CSRF_ENABLED` | CSRF protection enabled. |
| `QBIT_CLICKJACKING_ENABLED` | Clickjacking protection enabled. |
| `QBIT_HOST_HEADER_VALIDATION_ENABLED` | Host-header validation enabled. |
| `IPV6_DISABLED` | Namespace IPv6-disable sysctls are `1` and a forced IPv6 public probe fails. |
| `ENCRYPTED_DNS_POLICY` | Effective Compose contains explicit DNS-over-TLS and no IPv6 upstream DNS. |
| `NO_LAN_EGRESS_EXCEPTION` | Effective Compose has no `FIREWALL_OUTBOUND_SUBNETS`. |
| `VPN_IP_RESOLVES` | A neutral HTTPS service returns a valid public IP from the Gluetun namespace. |
| `VPN_IP_DIFFERS_FROM_HOST` | VPN public IP differs from the Windows host public IP. Raw addresses are not printed or included in JSON. |
| `KILLSWITCH_BLOCKS_TCP` | With only VPN operation stopped, public HTTPS fails while Gluetun remains alive. |
| `KILLSWITCH_BLOCKS_DNS` | A DNS probe that is first proven functional while the VPN is healthy stops resolving when the VPN is stopped; a direct public-resolver path is also required to fail during the outage when that path was reachable during healthy preflight. |
| `VPN_RECOVERY_SUCCEEDS` | VPN returns to running/healthy and public access returns through an IP different from the host. |

## Run

Human-readable output:

```powershell
.\scripts\verify-privacy.ps1
```

Machine-readable output:

```powershell
.\scripts\verify-privacy.ps1 -Json
```

The JSON object contains `passed`, `timestamp_utc`, and one result per mandatory check. It intentionally does not include the raw host or VPN public IP.

Exit code is `0` only when every mandatory check passes. An endpoint outage, missing credential, unsupported qBittorrent preference, missing probe capability, or unverified state is a failure rather than a pass.

## Kill-switch sequence

The harness pre-pulls its small curl probe image **before** disrupting the VPN. It then:

1. verifies the authenticated Gluetun control API reports `running`;
2. verifies `nslookup` exists and ordinary namespace DNS resolution succeeds while the VPN is healthy, so a missing tool or already-broken resolver cannot become a false PASS;
3. records whether a direct query to `1.1.1.1` is reachable during healthy preflight;
4. issues an authenticated `PUT /v1/vpn/status` with `stopped`;
5. waits for the stopped state and explicitly confirms the Gluetun container is still running;
6. asserts public HTTPS is blocked;
7. asserts ordinary namespace DNS resolution is blocked and, if direct public-resolver access worked during preflight, asserts that direct path is blocked too;
8. restores VPN status in a `finally` path;
9. waits for running + Docker healthy;
10. requires external connectivity to return through a public IP different from the host.

If a test assertion or helper call fails after the VPN has been stopped, restoration is still attempted. A restoration failure is prominent and causes overall failure.

## Required negative tests for PR evidence

For SEC-003 acceptance, record sanitized output for at least:

1. a compliant full run;
2. qBittorrent interface deliberately changed away from `tun0` → `QBIT_BOUND_TO_TUN0` must fail;
3. the built-in VPN-stop sequence → both kill-switch checks must pass while the Gluetun container remains running;
4. a forced assertion/helper failure during the outage phase → cleanup must restore VPN or report restoration failure.

Do not call an unrun live test PASS.
