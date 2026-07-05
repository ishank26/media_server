# VPN Verification

This guide helps confirm that qBittorrent is using the Gluetun/Proton VPN network path.

## Before you start

Start the stack:

```powershell
.\scripts\start.ps1
```

Confirm Gluetun is healthy:

```powershell
.\scripts\logs.ps1 gluetun
```

Look for messages showing that the VPN tunnel is connected.

## Run the check

```powershell
.\scripts\check-vpn.ps1
```

The script prints two public IP checks:

1. Public IP through the Gluetun container network
2. Public IP from the Windows laptop directly

## Expected result

The two IP addresses should usually be different.

```text
VPN path public IP:     Proton VPN server IP
Normal laptop public IP: Your ISP public IP
```

If they are different and Gluetun logs show a healthy tunnel, containers using `network_mode: service:gluetun` should be using the VPN path.

## What this verifies

This verifies the network route used by containers attached to Gluetun.

In this repo, qBittorrent is configured like this:

```yaml
network_mode: service:gluetun
```

That means qBittorrent shares Gluetun's network stack.

## What this does not verify

This does not make any legal claim about downloads. Only use this stack for media you own, public-domain media, Creative Commons media, personal videos, or content you otherwise have rights to access and store.

## Troubleshooting

### Gluetun is not running

Start the stack:

```powershell
.\scripts\start.ps1
```

Then inspect logs:

```powershell
.\scripts\logs.ps1 gluetun
```

### qBittorrent opens but VPN check fails

Stop the stack:

```powershell
.\scripts\stop.ps1
```

Check `.env` values:

```env
VPN_SERVICE_PROVIDER=protonvpn
VPN_TYPE=wireguard
WIREGUARD_PRIVATE_KEY=your_key_here
VPN_PORT_FORWARDING=on
```

Restart:

```powershell
.\scripts\start.ps1
```

### Browser cannot open qBittorrent

Make sure `.env` has the right LAN subnet:

```env
LAN_SUBNET=192.168.1.0/24
```

If your laptop IP is `192.168.0.x`, use:

```env
LAN_SUBNET=192.168.0.0/24
```
