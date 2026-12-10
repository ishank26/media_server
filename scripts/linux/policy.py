"""Security contracts shared by the Debian controller and offline tests."""
import json
import re
from pathlib import Path
from typing import cast

RUNTIME_ROOT = Path('/srv/media-server')
PROJECT = 'media-server'
NETWORKS = {
    'gluetun': {'download_control'},
    'qbittorrent': set(),
    'sabnzbd': {'usenet_control', 'book_usenet'},
    'bindery': {'book_usenet', 'download_control', 'book_indexer'},
    'jellyfin': {'jellyfin_net'}, 'plex': {'plex_net'},
    'radarr': {'download_control', 'arr_control', 'usenet_control'},
    'sonarr': {'download_control', 'arr_control', 'usenet_control'},
    'prowlarr': {'arr_control', 'book_indexer'},
    'seerr': {'arr_control', 'jellyfin_net'},
    'seerr-plex': {'arr_control', 'plex_net'},
    'homepage': {'monitoring_net', 'download_control', 'arr_control',
                 'usenet_control', 'book_usenet', 'jellyfin_net', 'plex_net'},
    'uptime-kuma': {'monitoring_net', 'download_control', 'arr_control',
                    'usenet_control', 'book_usenet', 'jellyfin_net', 'plex_net'},
}
# target: (relative source beneath /srv/media-server, read-only)
MOUNTS = {
    'gluetun': {'/gluetun': ('config/gluetun', False),
                '/run/media-server-secrets/gluetun': ('secrets/gluetun', True)},
    'qbittorrent': {'/config': ('config/qbittorrent', False),
                   '/data/downloads': ('data/downloads', False)},
    'sabnzbd': {'/config': ('config/sabnzbd', False),
               '/data/downloads': ('data/downloads', False)},
    'bindery': {'/config': ('config/bindery', False),
               '/data/media/books': ('data/media/books', False),
               '/data/media/audiobooks': ('data/media/audiobooks', False),
               '/data/downloads': ('data/downloads', False)},
    'jellyfin': {'/config': ('config/jellyfin', False),
                '/data/media/movies': ('data/media/movies', True),
                '/data/media/tv': ('data/media/tv', True)},
    'plex': {'/config': ('config/plex', False),
             '/data/media/movies': ('data/media/movies', True),
             '/data/media/tv': ('data/media/tv', True)},
    'radarr': {'/config': ('config/radarr', False),
               '/data/downloads': ('data/downloads', False),
               '/data/media/movies': ('data/media/movies', False)},
    'sonarr': {'/config': ('config/sonarr', False),
               '/data/downloads': ('data/downloads', False),
               '/data/media/tv': ('data/media/tv', False)},
    'prowlarr': {'/config': ('config/prowlarr', False)},
    'seerr': {'/app/config': ('config/seerr', False)},
    'seerr-plex': {'/app/config': ('config/seerr-plex', False)},
    'homepage': {'/app/config': ('config/homepage', False),
                 '/run/media-server-secrets/homepage': ('secrets/homepage', True),
                 '/media-data': ('data', True)},
    'uptime-kuma': {'/app/data': ('config/uptime-kuma', False)},
}
PORTS = {'gluetun': (8080, 8080), 'sabnzbd': (8081, 8080),
         'bindery': (8787, 8787), 'jellyfin': (8096, 8096),
         'plex': (32400, 32400), 'radarr': (7878, 7878),
         'sonarr': (8989, 8989), 'prowlarr': (19696, 9696),
         'seerr': (5055, 5055), 'seerr-plex': (5056, 5055),
         'homepage': (3000, 3000), 'uptime-kuma': (3001, 3001)}
QBIT_POLICY = {
    'current_network_interface': 'tun0', 'upnp': False, 'random_port': False,
    'web_ui_upnp': False, 'bypass_local_auth': False,
    'bypass_auth_subnet_whitelist_enabled': False,
    'web_ui_csrf_protection_enabled': True,
    'web_ui_clickjacking_protection_enabled': True,
    'web_ui_host_header_validation_enabled': True,
    'save_path': '/data/downloads/complete', 'temp_path_enabled': True,
    'temp_path': '/data/downloads/incomplete',
}
PRIVACY_CHECKS = (
    'GLUETUN_RUNNING', 'GLUETUN_HEALTHY', 'NETWORK_NAMESPACE_SHARED',
    'TUN0_PRESENT', 'QBIT_SECURITY_POLICY', 'IPV6_DISABLED',
    'ENCRYPTED_DNS_POLICY', 'NO_LAN_EGRESS_EXCEPTION', 'VPN_IP_RESOLVES',
    'VPN_IP_DIFFERS_FROM_HOST', 'TCP_HEALTHY_PREFLIGHT', 'DNS_HEALTHY_PREFLIGHT',
    'KILLSWITCH_BLOCKS_TCP', 'KILLSWITCH_BLOCKS_DNS', 'VPN_RECOVERY_SUCCEEDS',
)
GUARD_TAG = 'media-server-low-storage-guard'
MEMORY_MIB = {'gluetun': 256, 'qbittorrent': 768, 'sabnzbd': 768,
              'bindery': 512, 'jellyfin': 1536, 'plex': 1024, 'radarr': 512,
              'sonarr': 512, 'prowlarr': 384, 'seerr': 384, 'seerr-plex': 384,
              'homepage': 256, 'uptime-kuma': 256}
CPU_MAX = {name: (3 if name in {'jellyfin', 'plex'} else 2 if name in {'qbittorrent', 'sabnzbd'} else 1)
           for name in NETWORKS}
# Pinned Gluetun v3.41.3 Dockerfile/settings defaults; unknown/legacy overrides
# require review. Never accept Docker nameserver retention or plaintext upstream.
DNS_VALUES = {'DNS_SERVER': 'on', 'DNS_UPSTREAM_RESOLVER_TYPE': 'dot',
              'DNS_UPSTREAM_RESOLVERS': 'cloudflare', 'DNS_CACHING': 'on',
              'DNS_UPSTREAM_IPV6': 'off', 'DNS_ADDRESS': '127.0.0.1',
              'DNS_KEEP_NAMESERVER': 'off', 'DNS_BLOCK_IPS': '',
              'DNS_BLOCK_IP_PREFIXES': '', 'DNS_UNBLOCK_HOSTNAMES': '',
              'DNS_REBINDING_PROTECTION_EXEMPT_HOSTNAMES': '', 'DNS_UPDATE_PERIOD': '24h'}


def validate_dns_environment(env):
    require(env.get('DNS_UPSTREAM_RESOLVER_TYPE') == 'dot'
            and env.get('DNS_UPSTREAM_IPV6') == 'off', 'Encrypted DNS baseline changed')
    for key, value in env.items():
        if key.startswith(('DNS_', 'DOT_')) or key == 'DOT':
            require(key in DNS_VALUES and value == DNS_VALUES[key],
                    'Unsafe/unknown DNS override; pinned encrypted resolver policy required')


class GateError(RuntimeError):
    """Messages must never contain credentials, response bodies, or raw IPs."""


def live_capabilities(values):
    """Docker inspect can spell the same NET_ADMIN capability with CAP_."""
    require(values is None or isinstance(values,list) and all(isinstance(v,str) for v in values),
            'Malformed live capabilities')
    return {'NET_ADMIN' if v == 'CAP_NET_ADMIN' else v for v in values or []}


def require(condition, message):
    if not condition:
        raise GateError(message)


def strict_false(value):
    """True only for the boolean False.

    The no-auto-create contract must reject JSON null and 0 as well, so a plain
    falsy test is too weak. This keeps `is False` semantics without comparing to
    a literal, which static analysis flags as an identity-vs-literal mistake.
    """
    return isinstance(value, bool) and not value


def policy_drift(actual, expected=QBIT_POLICY):
    require(isinstance(actual, dict), 'qBittorrent preferences unavailable')
    require(all(k in actual for k in expected),
            'Required qBittorrent preference unsupported; upgrade is blocked')
    return {k: v for k, v in expected.items()
            if type(actual[k]) is not type(v) or actual[k] != v}


def storage_transition(torrents, recovery=False):
    require(isinstance(torrents, list), 'qBittorrent torrent state unavailable')
    selected = []
    for torrent in torrents:
        require(isinstance(torrent, dict) and isinstance(torrent.get('progress'), (int, float))
                and isinstance(torrent.get('state'), str)
                and isinstance(torrent.get('tags'), str)
                and isinstance(torrent.get('hash'), str), 'Invalid qBittorrent torrent state')
        if torrent['progress'] >= 1:
            continue
        if recovery:
            allowed = GUARD_TAG in {t.strip() for t in torrent['tags'].split(',')}
        else:
            allowed = torrent['state'] not in {'pausedDL', 'stoppedDL', 'error', 'missingFiles'}
        if allowed:
            selected.append(torrent['hash'])
    return selected, ('start', 'removeTags') if recovery else ('addTags', 'stop')


def linux_mount_overlay():
    path = Path(__file__).resolve().parents[2] / 'compose.linux.yaml'
    try:
        source = '\n'.join(line for line in path.read_text().splitlines()
                           if not line.lstrip().startswith('#'))
        return json.loads(source)
    except (OSError, ValueError):
        raise GateError('Linux overlay source unavailable or invalid') from None


def validate_mount_overlay(overlay):
    """Attest explicit no-auto-create source before interpreting omitted false JSON."""
    require(isinstance(overlay, dict) and set(overlay.get('services', {})) == set(MOUNTS),
            'Linux overlay mount inventory changed')
    for name, expected in MOUNTS.items():
        mounts = overlay['services'][name].get('volumes', [])
        extra = 1 if name == 'plex' else 0
        require(isinstance(mounts, list) and len(mounts) == len(expected) + extra,
                f'{name}: Linux overlay mount count changed')
        seen = set()
        for mount in mounts:
            require(isinstance(mount, dict), f'{name}: malformed Linux overlay mount')
            target = mount['target']
            if name == 'plex' and target == '/transcode':
                # Strict on purpose: null or 0 must NOT satisfy the no-auto-create
                # contract, which is why strict_false() is used rather than `not`.
                require(set(mount) == {'type', 'target', 'read_only', 'tmpfs'}
                        and mount['type'] == 'tmpfs' and strict_false(mount['read_only'])
                        and mount['tmpfs'] == {'size': 536870912, 'mode': 1023},
                        'Plex transcode cache must be a 512 MiB tmpfs')
                require(target not in seen, f'{name}: duplicate mount target')
                seen.add(target)
                continue
            require(set(mount) == {'type', 'source', 'target', 'read_only', 'bind'},
                    f'{name}: Linux overlay requires explicit long bind syntax')
            require(target in expected and target not in seen, f'{name}: Linux overlay mount target changed')
            seen.add(target)
            src, ro = expected[target]
            binding = mount['bind']
            require(mount['type'] == 'bind' and mount['source'] == '${MEDIA_SERVER_ROOT}/' + src
                    and mount['read_only'] is ro and isinstance(binding, dict)
                    and set(binding) == {'create_host_path'} and strict_false(binding['create_host_path']),
                    f'{name}: Linux overlay mount safety changed')


def transcode_tmpfs(uid, gid, mode='0700'):
    uid, gid = str(uid), str(gid)
    require(re.fullmatch(r'[1-9][0-9]{0,9}', uid) and int(uid) < 2 ** 31
            and re.fullmatch(r'[1-9][0-9]{0,9}', gid) and int(gid) < 2 ** 31
            and mode == '0700', 'Jellyfin transcode cache must have a non-root service owner')
    return f'rw,noexec,nosuid,nodev,size=536870912,mode={mode},uid={uid},gid={gid}'


def validate_compose(model, root=RUNTIME_ROOT, intel=None, intel_services=()):
    """Validate Docker's effective JSON, never a grep over unrendered YAML."""
    validate_mount_overlay(linux_mount_overlay())
    require(set(model.get('services', {})) == set(NETWORKS), 'Service inventory changed')
    require(set(model.get('networks', {})) == set().union(*NETWORKS.values()),
            'Network inventory changed')
    services = model['services']
    intel_services = set(intel_services)
    require(intel_services <= {'jellyfin', 'plex'} and (intel is not None) == bool(intel_services),
            'Intel service grants do not match a verified device identity')
    for name, service in services.items():
        require(service.get('restart') == 'no', f'{name}: automatic restart bypasses gate')
        require(not service.get('privileged') and not service.get('pid')
                and not service.get('ipc') and not service.get('extra_hosts')
                and not service.get('volumes_from') and not service.get('configs')
                and not service.get('secrets') and not service.get('build')
                and not service.get('gpus') and not service.get('device_cgroup_rules')
                and not service.get('deploy') and service.get('runtime') in (None, 'runc'),
                f'{name}: unreviewed authority')
        require(set(service.get('cap_add', [])) == ({'NET_ADMIN'} if name == 'gluetun' else set()),
                f'{name}: unexpected capabilities')
        devices = service.get('devices', [])
        if name == 'gluetun':
            require(len(devices) == 1 and devices[0].get('source') == '/dev/net/tun'
                    and devices[0].get('target') == '/dev/net/tun', 'Gluetun TUN device changed')
        elif name in intel_services:
            require(isinstance(intel, dict), f'{name}: Intel identity missing for an Intel service')
            identity = cast(dict, intel)
            require(devices == [{'source': identity['source'],
                                'target': identity.get('path') or '/dev/dri/renderD128',
                                'permissions': 'rw'}]
                    and service.get('group_add') == [str(identity['gid'])],
                    f'{name}: Intel device/group boundary changed')
        else:
            require(not devices, f'{name}: device access needs a separate reviewed overlay')
        require(not service.get('group_add') or name in intel_services,
                f'{name}: unexpected supplementary group')
        if name == 'jellyfin':
            env = service.get('environment', {})
            expected_tmpfs = '/transcode:' + transcode_tmpfs(env.get('PUID'), env.get('PGID'))
            require(service.get('tmpfs') == [expected_tmpfs], 'Jellyfin bounded transcode cache changed')
        elif name == 'plex':
            require(not service.get('tmpfs'), 'Plex transcode cache must use its explicit tmpfs mount')
        else:
            require(not service.get('tmpfs'), f'{name}: unexpected tmpfs')
        if name == 'qbittorrent':
            require(service.get('environment', {}).get('UMASK') == '077', 'qBittorrent private umask required')
            require(service.get('network_mode') == 'service:gluetun'
                    and not service.get('networks') and not service.get('ports'),
                    'qBittorrent must share only the Gluetun namespace')
            require(service.get('depends_on', {}).get('gluetun', {}).get('condition')
                    == 'service_healthy', 'qBittorrent healthy dependency missing')
        else:
            require(not service.get('network_mode')
                    and set(service.get('networks', {})) == NETWORKS[name],
                    f'{name}: network segmentation changed')
        if name in {'plex', 'jellyfin'}:
            require(not service.get('depends_on'),
                    f'{name}: streamer startup must not pull in other services')
        for net in model['networks'].values():
            require(not net.get('external') and net.get('driver', 'bridge') == 'bridge'
                    and not net.get('driver_opts') and not net.get('ipam'),
                    'Unreviewed network implementation')
        mounts = service.get('volumes', [])
        require(isinstance(mounts, list), f'{name}: mount model invalid')
        transcode_mounts = [m for m in mounts if m.get('target') == '/transcode']
        if name == 'plex':
            require(len(transcode_mounts) == 1 and transcode_mounts[0] == {
                    'type': 'tmpfs', 'target': '/transcode',
                    'tmpfs': {'size': str(536870912), 'mode': 1023}},
                    'Plex bounded transcode cache changed')
        else:
            require(not transcode_mounts, f'{name}: unexpected transcode volume')
        mounts = [m for m in mounts if m.get('target') != '/transcode']
        require(len(mounts) == len(MOUNTS[name]), f'{name}: mount count changed')
        for mount in mounts:
            target = mount.get('target')
            require(target in MOUNTS[name], f'{name}: unexpected mount')
            src, ro = MOUNTS[name][target]
            binding = mount.get('bind')
            # Compose 2.38.2/compose-go 2.7.1 serializes this bool with omitempty,
            # but maps the original false to Engine CreateMountpoint=false.
            # Accept omission only inside its present bind object, after the
            # independent source attestation above. True/null/string/number and
            # unknown options never qualify as a false value.
            require(mount.get('type') == 'bind' and mount.get('source') == str(root / src)
                    and mount.get('read_only', False) is ro and isinstance(binding, dict)
                    and set(binding) <= {'create_host_path'}
                    and strict_false(binding.get('create_host_path', False)),
                    f'{name}: mount boundary changed')
        ports = service.get('ports', [])
        require(len(ports) == (1 if name in PORTS else 0), f'{name}: host port count changed')
        if ports:
            published, target = PORTS[name]
            p = ports[0]
            require(p.get('host_ip') == '127.0.0.1' and str(p.get('published')) == str(published)
                    and p.get('target') == target and p.get('protocol', 'tcp') == 'tcp',
                    f'{name}: private host publication changed')
        image = service.get('image', '')
        if name in {'gluetun', 'qbittorrent', 'plex', 'seerr', 'seerr-plex'}:
            require(re.search(r'@sha256:[a-f0-9]{64}$', image) is not None,
                    f'{name}: immutable image digest required')
        require(service.get('logging', {}).get('driver') == 'local'
                and service['logging'].get('options') == {'max-size': '10m', 'max-file': '3'},
                f'{name}: unbounded logs')
        memory = str(service.get('mem_limit', '0'))
        swap = str(service.get('memswap_limit', '0'))
        require(memory.isdigit() and int(memory) == MEMORY_MIB[name] * 1024 ** 2
                and swap == memory and service.get('pids_limit') == 512
                and 0 < float(service.get('cpus', 0)) <= CPU_MAX[name],
                f'{name}: resource bounds missing')
    env = services['gluetun'].get('environment', {})
    validate_dns_environment(env)
    require(not any(k.startswith('FIREWALL_OUTBOUND') for k in env)
            and env.get('FIREWALL', 'on') == 'on'
            and env.get('FIREWALL_ENABLED_DISABLING_IT_SHOOTS_YOU_IN_YOUR_FOOT', 'on') == 'on',
            'VPN firewall weakened')
    require(env.get('WIREGUARD_PRIVATE_KEY') in ('', None)
            and env.get('VPN_SERVICE_PROVIDER') == 'custom'
            and env.get('VPN_TYPE') == 'wireguard'
            and env.get('VPN_PORT_FORWARDING') == 'off'
            and 'HTTP_CONTROL_SERVER_AUTH_DEFAULT_ROLE' not in env,
            'Unreviewed VPN or control-auth mode')
    require(env.get('HTTP_CONTROL_SERVER_AUTH_CONFIG_FILEPATH')
            == '/run/media-server-secrets/gluetun/control-auth.toml', 'Control-auth file changed')
    sysctls = services['gluetun'].get('sysctls', {})
    require(str(sysctls.get('net.ipv6.conf.all.disable_ipv6')) == '1'
            and str(sysctls.get('net.ipv6.conf.default.disable_ipv6')) == '1',
            'IPv6 baseline changed')
