# VPN Verification

This guide covers the fail-closed network baseline for qBittorrent behind Gluetun.

## Security boundary

qBittorrent uses:

```yaml
network_mode: service:gluetun
```

It therefore shares Gluetun's network namespace and has no independent Docker egress path. The Gluetun namespace explicitly disables IPv6, uses DNS-over-TLS upstream resolution with IPv6 DNS disabled, and does not receive a broad `FIREWALL_OUTBOUND_SUBNETS` exception.

Gluetun's firewall is the runtime kill switch. Docker health is used only to gate qBittorrent cold start.

## Baseline validation

Render the effective Compose configuration:

```powershell
docker compose config
```

Confirm there is no `FIREWALL_OUTBOUND_SUBNETS` entry and that Gluetun has the IPv6-disable sysctls and explicit DNS settings.

Start the stack:

```powershell
.\scripts\start.ps1
```

Confirm Docker reports Gluetun healthy:

```powershell
docker inspect -f '{{.State.Health.Status}}' gluetun
```

Confirm the tunnel exists:

```powershell
docker exec gluetun ip link show tun0
```

Confirm qBittorrent and Gluetun share the same network namespace:

```powershell
docker exec gluetun readlink /proc/1/ns/net
docker exec qbittorrent readlink /proc/1/ns/net
```

The namespace identifiers must match.

Confirm public IPv6 is unavailable from the shared namespace. A failure is expected:

```powershell
docker exec gluetun sh -c 'wget -6 -qO- --timeout=5 https://api64.ipify.org'
```

If the image/tool does not support that probe, use an equivalent neutral IPv6-only HTTPS probe and record the expected failure.

## Current route check

Run:

```powershell
.\scripts\check-vpn.ps1
```

The compatibility script compares the public IP from the Gluetun network path against the Windows host public IP. A healthy VPN path should resolve to a different public IP.

This comparison is useful but is not the authoritative kill-switch proof. The security hardening backlog adds a dedicated `verify-privacy.ps1` harness that intentionally stops only VPN operation while keeping Gluetun and its firewall alive, then proves public TCP/DNS are blocked and recovery returns through the VPN.

## Application connectivity

Radarr and Sonarr should reach qBittorrent through Docker networking:

```text
http://gluetun:8080
```

Do not restore a physical-LAN Gluetun egress exception if application connectivity fails. Diagnose Docker network membership and service addressing instead.

## Troubleshooting

### Gluetun is unhealthy

Inspect logs:

```powershell
.\scripts\logs.ps1 gluetun
```

Check the imported WireGuard profile at:

```text
C:\MediaServer\config\gluetun\wireguard\wg0.conf
```

and verify the profile is valid for the configured VPN provider.

### qBittorrent does not start

qBittorrent is gated on Gluetun `service_healthy`. Inspect Gluetun health and logs first. Do not weaken the dependency to make qBittorrent start before the VPN is ready.

### Browser cannot open qBittorrent

The Web UI is published through Gluetun and should normally be loopback-only:

```text
http://127.0.0.1:8080
```

Confirm `QBITTORRENT_BIND_IP=127.0.0.1` and the expected WebUI port in `.env`, then inspect both container logs.

## Safety

Verification uses neutral HTTPS/DNS probes. No torrent traffic is required for security testing.
