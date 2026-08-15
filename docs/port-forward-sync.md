# qBittorrent Port Forward Synchronization

Port forwarding is an optional performance feature. It is **disabled by default** and is not required for the fail-closed privacy boundary.

```env
VPN_PORT_FORWARDING=off
```

When disabled, the synchronization command exits successfully without contacting Gluetun or mutating qBittorrent.

## Security design

When port forwarding is explicitly enabled for a capable Proton/Gluetun integration profile:

```text
Gluetun internal control API
GET /v1/portforward
        |
        v
host PowerShell port-sync helper
        |
        v
qBittorrent Web API
listen_port=<current forwarded port>
```

The design preserves these controls:

- qBittorrent remains `network_mode: service:gluetun` and bound to `tun0`.
- `upnp=false`, `web_ui_upnp=false`, and `random_port=false` remain owned by the qBittorrent security policy.
- Gluetun control port `8000` is never published to the host or LAN.
- Port sync uses a **separate API key** from privacy verification.
- The port-sync Gluetun role is limited to `GET /v1/portforward` only.
- The qBittorrent password remains in the DPAPI-protected host credential file; it is not copied into a helper container or command line.
- The helper refuses to change `listen_port` if any security-owned qBittorrent preference is drifted.

Current Gluetun's supported control endpoint returns JSON such as:

```json
{"port":5914}
```

The repository deliberately uses that API instead of the older forwarded-port status-file mechanism.

## Enable on a capable profile

Import a test/profile with port forwarding enabled:

```powershell
.\scripts\import-wireguard-config.ps1 -Source "C:\Path\To\wireguard.conf" -EnablePortForwarding
```

This sets:

```env
VPN_PORT_FORWARDING=on
VPN_PORT_FORWARDING_PROVIDER=protonvpn
```

The normal `start.ps1` path then:

1. creates/refreshes the separate least-privilege port-sync role without rotating existing keys;
2. starts and privacy-gates the stack;
3. performs one authenticated port reconciliation after the privacy harness has completed its VPN stop/recovery test;
4. starts a bounded 60-second host reconciliation loop so a changed forwarded port after later VPN reconnections converges into qBittorrent.

Normal startup still prints `PRIVACY GATE PASSED` only after privacy verification succeeds and, when forwarding is enabled, the initial port reconciliation and loop startup also succeed.

Unsafe diagnostic mode does not start the optional port synchronization loop.

## Manual commands

Provision or rotate the separate port-sync credential:

```powershell
.\scripts\setup-port-sync-auth.ps1
.\scripts\setup-port-sync-auth.ps1 -RotatePortSyncKey
```

After rotating a Gluetun control credential, recreate/restart Gluetun so it reloads `control-auth.toml`.

Run one reconciliation:

```powershell
.\scripts\sync-qbittorrent-port.ps1
```

Start/stop the bounded background reconciler:

```powershell
.\scripts\start-port-sync.ps1
.\scripts\stop-port-sync.ps1
```

The background loop writes low-noise status/failure messages to:

```text
C:\MediaServer\config\port-sync\port-sync.log
```

The PID file is stored beside it. No API key or qBittorrent password is written to the log.

## Failure behavior

A failed lookup, invalid/missing forwarded port, Gluetun outage, qBittorrent authentication error, unsupported preference, or qBittorrent security-policy drift causes that reconciliation attempt to fail. The helper never enables UPnP, random ports, auth bypass, or a non-VPN interface as a fallback.

The periodic loop records a warning and retries later; it does not weaken security settings. During normal gated startup, an explicitly enabled port-forward feature must complete its initial reconciliation and loop launch before the stack is declared ready.

## Validation

With forwarding **disabled**:

```powershell
.\scripts\sync-qbittorrent-port.ps1
.\scripts\verify-privacy.ps1
```

The first command must report no mutation and the full privacy suite must remain green.

With a forwarding-capable test profile:

1. record the current Gluetun `GET /v1/portforward` value without exposing credentials;
2. run `sync-qbittorrent-port.ps1`;
3. read qBittorrent preferences and confirm `listen_port` equals the forwarded port;
4. run `test-qbittorrent-policy.ps1` before and after to prove UPnP/random-port/security controls remain compliant;
5. reconnect the VPN or otherwise induce a legitimate provider port change, then confirm the bounded reconciler converges qBittorrent to the new value;
6. rerun the full `verify-privacy.ps1` suite.

If the available VPN plan/profile does not provide a forwarded port, leave this feature disabled. That environment limitation does not block the core privacy/security sign-off.
