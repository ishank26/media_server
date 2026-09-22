# Media server recovery lessons

This document records operational lessons from the September 2026 router-reset and playback incident. It intentionally excludes credentials, tokens, public IP addresses, and device identifiers.

## Router resets change more than the gateway

- The router assigned the Windows host a different DHCP address. Plex remained bound to the old `PLEX_BIND_IP`, so Docker could not publish TCP `32400` on the active LAN address.
- Windows treated the reset network as a new network and assigned it the **Public** firewall profile.
- Changing the profile back to **Private** exposed a second configuration mismatch: Docker Desktop's generated inbound rules were scoped only to Public, so Docker-published Plex ports became unreachable from the LAN.
- A DHCP reservation for the media-server host is still the preferred way to prevent address drift. After any router reset, verify both the reservation and `.env`.

## Plex had two competing server identities

- Native Windows Plex (`absolute_cinema`) and Docker Plex (`twin_peaks`) were running simultaneously.
- Native Plex listened broadly on port `32400`, advertised a second server, and could be restarted by Windows/Plex components after it was stopped.
- Docker Plex is authoritative for this repository. `start.ps1` now stops competing native Windows Plex media-server processes before starting Compose.
- The stale `absolute_cinema` account registration was removed. Account discovery should list only `twin_peaks` as an owned server.

## Indirect playback can look like a codec or performance problem

- The TV client was recorded as `local="0" relayed="1"`, proving it used Plex Relay instead of the LAN.
- Relay reduced the requested stream to roughly 1 Mbps and the client repeatedly buffered without advancing.
- The media file and initial transcoder output were not the primary failure. Always check `local`, `relayed`, the player address, and the target bitrate before tuning codecs or hardware transcoding.
- Plex now publishes GDM UDP ports `32410`, `32412`, `32413`, and `32414` on the explicit `PLEX_BIND_IP`. DLNA and public router forwarding remain disabled.

## A published connection URL does not prove the account sees the server online

- Plex account discovery continued to publish the correct LAN and Tailnet URLs while reporting `presence=false` for `twin_peaks`.
- Signed-in clients treated the server as unavailable and selected Relay even though direct probes to the advertised LAN and Tailnet URLs returned HTTP 200.
- Refreshing the existing server claim preserved the machine identity and libraries, restored account presence, and allowed clients to select direct routes again.
- HTTP 422 responses from Plex's public mapping update can remain when router port forwarding is intentionally disabled. Distinguish that expected public-reachability failure from the account server-presence flag.
- `test-plex-library-policy.ps1` now requires both the published Tailnet URL and an online account-presence state.

## Private-profile firewall rules must be explicit

- Run `scripts/configure-plex-lan-firewall.ps1` from an elevated PowerShell session after changing the network profile or reinstalling Docker Desktop.
- The script refuses wildcard bindings and non-Private interfaces.
- Its rules allow TCP `32400` and the four GDM UDP ports only on `PLEX_BIND_IP`, only for the Private profile, and only from `LocalSubnet`.
- Do not solve discovery failures by binding Plex to `0.0.0.0` or opening the port to every firewall profile.

## External streaming has two distinct paths

- Private remote access uses Tailscale. The configured Tailnet URL is published to the Plex account and the tested phone path was direct rather than DERP-relayed.
- Ordinary Internet clients without Tailscale cannot establish direct Plex access because router port forwarding is intentionally absent. They fall back to bandwidth-limited Plex Relay and may appear spotty.
- Enabling public TCP `32400` forwarding is a separate security decision and must not be introduced as an incidental troubleshooting change.

## Low storage amplified the incident

- The Windows system volume fell below 3 GiB free, activating the repository's download-admission guard and leaving little headroom for Docker and media processing.
- A 10.53 GiB duplicate movie artifact was validated as corrupt using end-of-file media reads, then permanently removed. The valid 51.43 GiB copy was retained.
- Free space returned above the 10 GiB safety threshold and qBittorrent admission recovered.
- Do not delete large completed downloads merely because they are old. First verify queue ownership, library import status, hard links, and media integrity.

## Startup robustness

- A listening TCP socket does not prove that the qBittorrent Web API is ready.
- qBittorrent could accept port `8080` and reset the first authentication request during initialization.
- The API helper now retries transport-level startup failures with fresh sessions while still failing immediately on definitive HTTP or authentication failures.

## Recovery checklist

1. Confirm the host LAN address matches `PLEX_BIND_IP`.
2. Confirm the Windows network profile is Private.
3. Run elevated: `./scripts/configure-plex-lan-firewall.ps1`.
4. Run `./scripts/start.ps1` and require the privacy gate to pass.
5. Confirm Docker Plex owns TCP `32400` and UDP `32410`, `32412`, `32413`, and `32414` on the concrete LAN address.
6. Confirm no native Windows Plex media-server process is running.
7. Run `./scripts/test-plex-library-policy.ps1`.
8. On a TV playback attempt, verify Plex Dashboard reports a local/direct connection rather than Indirect/Relay.
9. For remote playback, connect Tailscale first and verify the route is direct.
10. Keep at least 10 GiB free; investigate rather than bypassing the storage guard.

# Automated Plex connectivity recovery

The stack now treats Plex connectivity as a multi-layer health check, not merely a running container. `scripts/monitor-media-stack.ps1` detects stale `PLEX_BIND_IP`, a non-Private LAN profile, missing or incorrectly scoped firewall rules, a competing native Plex process, an unreachable LAN endpoint, an account resource whose `presence` is false, and low storage.

Run `powershell -ExecutionPolicy Bypass -File .\scripts\repair-plex-connectivity.ps1` for a read-only diagnosis. Add `-Repair` to stop a competing native Plex process, replace an unassigned bind address with the unambiguous default-route LAN address, recreate Plex, rebuild firewall rules when already elevated and on a Private network, refresh the existing server claim when the local endpoint is healthy but Plex marks that same machine offline, and reconcile Plex/Tailscale policy. Claim repair first creates a preferences backup, uses a short-lived claim helper, preserves the machine identifier and libraries, and removes the helper immediately. The repair deliberately refuses to make a Public network Private; that security decision remains an explicit elevated administrator action. Startup now runs the same validation and stops with the exact recovery command instead of reporting success while clients relay or see the server as offline.
