# qBittorrent Port Forward Sync

This is a future improvement.

## Current state

The stack keeps VPN port forwarding off by default with:

```env
VPN_PORT_FORWARDING=off
```

Some VPN plans can provide a forwarded port. qBittorrent can work without automatic sync, but performance may improve if qBittorrent's listening port matches the forwarded VPN port.

## Why this is not automated yet

This should be tested against the live setup because the exact forwarded-port output and qBittorrent Web API authentication depend on the running containers and your local qBittorrent password.

## Future implementation idea

A helper script or sidecar container could:

1. Read the forwarded port from Gluetun.
2. Log into qBittorrent Web API.
3. Set qBittorrent's listening port to the forwarded port.
4. Run on startup and periodically afterward.

## Acceptance checks for future work

- Does not commit qBittorrent credentials.
- Handles changed Proton forwarded ports.
- Fails safely if Gluetun is disconnected.
- Documents how to verify the active qBittorrent listen port.
