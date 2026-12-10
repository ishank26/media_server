#!/usr/bin/env python3
"""Debian orchestration. Root/Docker access belongs only to trusted administration.

No shell evaluation, remote Docker context, privacy bypass, or plaintext full backup.
All external output is captured; failures use sanitized messages.
"""
import argparse
import base64
import configparser
import contextlib
from datetime import datetime, timezone
import fcntl
import getpass
import hashlib
import http.cookiejar
import io
import ipaddress
import json
import os
import pwd
from pathlib import Path, PurePosixPath
import re
import secrets
import shutil
import signal
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from policy import (GateError, GUARD_TAG, MOUNTS, NETWORKS, PORTS, PRIVACY_CHECKS,
                    PROJECT, QBIT_POLICY, RUNTIME_ROOT, MEMORY_MIB, CPU_MAX, policy_drift, require,
                    storage_transition, validate_compose, validate_dns_environment, live_capabilities)
from apps import applications, sab_offline_preflight, arr_bootstrap
import intel as intel_gpu

REPO = Path(__file__).resolve().parents[2]
DEFAULT_ENV = RUNTIME_ROOT / 'stack.env'
DOCKER = ['docker', '--host', 'unix:///var/run/docker.sock']
PRIMARY_ACCOUNT = 'ishank'
STREAMER_SERVICES = ('plex', 'jellyfin')
DOWNLOAD_SERVICES = ('gluetun', 'qbittorrent')
ARR_SERVICES = ('radarr', 'sonarr', 'prowlarr')
STARTUP_WORK_SERVICES = ('radarr', 'sonarr', 'prowlarr', 'seerr', 'seerr-plex', 'sabnzbd', 'bindery')
STARTUP_RETAINED_SERVICES = ('gluetun', 'plex', 'jellyfin', 'homepage', 'uptime-kuma')
# Owner-retired services (Omarchy restore, 2026-11-21: Jellyfin-only, no Plex). Optional
# setting, empty by default; only these may be named, and they must stay stopped.
OPTIONAL_ENV = {'DISABLED_SERVICES': ''}
DISABLEABLE_SERVICES = frozenset({'plex', 'seerr-plex'})


def disabled_services(env):
    return frozenset(name for name in (env or {}).get('DISABLED_SERVICES', '').split(',') if name)


def enabled_services(stack, names):
    off = disabled_services(getattr(stack, 'env', None))
    return tuple(name for name in names if name not in off)


def primary_identity():
    try:
        account = pwd.getpwnam(PRIMARY_ACCOUNT)
        return account.pw_uid, account.pw_gid
    except KeyError:
        # Offline CI/dev hosts may not have the deployment account. Deployment
        # init as root is separately refused; its intended human identity is explicit.
        return os.getuid(), os.getgid()


def now():
    return datetime.now(timezone.utc).isoformat()


def no_symlinks(path):
    path = Path(path)
    require(path.is_absolute(), 'Absolute path required')
    for part in [path, *path.parents]:
        require(not part.is_symlink(), 'Symlink path is forbidden')


def protected(path, directory=False):
    no_symlinks(path)
    info = Path(path).stat()
    require(stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode),
            'Protected path has wrong file type')
    trusted = {0, os.geteuid(), primary_identity()[0]}
    require(info.st_uid in trusted and not info.st_mode & 0o077,
            'Protected path must be owned by the execution identity/root with mode 0700/0600')
    if RUNTIME_ROOT in Path(path).parents:
        ancestors = [RUNTIME_ROOT]
        if RUNTIME_ROOT / 'secrets' in Path(path).parents:
            ancestors += [p for p in Path(path).parents
                          if RUNTIME_ROOT / 'secrets' == p or RUNTIME_ROOT / 'secrets' in p.parents]
        for parent in ancestors:
            parent_info = parent.stat()
            require(parent_info.st_uid in trusted and not parent_info.st_mode & 0o077,
                    'Runtime/secret ancestor has unsafe ownership or permissions')


def atomic_write(path, content, mode=0o600):
    path = Path(path)
    no_symlinks(path)
    fd, tmp = tempfile.mkstemp(prefix='.media-server-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as out:
            os.fchmod(out.fileno(), mode)
            if os.geteuid() == 0:
                if path.exists():
                    owner = path.stat()
                    require(owner.st_uid in {0, primary_identity()[0]}, 'Unsafe existing file owner')
                    os.fchown(out.fileno(), owner.st_uid, owner.st_gid)
                elif RUNTIME_ROOT / 'config' in path.parents or RUNTIME_ROOT / 'secrets/homepage' in path.parents:
                    os.fchown(out.fileno(), *primary_identity())
            out.write(content.encode() if isinstance(content, str) else content)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def load_env(path):
    protected(path)
    values = {}
    allowed = set(OPTIONAL_ENV)
    for line in (REPO / '.env.linux.example').read_text().splitlines():
        if line and not line.startswith('#'):
            allowed.add(line.split('=', 1)[0])
    for line in Path(path).read_text().splitlines():
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        require(re.fullmatch(r'[A-Z][A-Z0-9_]*=[^\x00-\x1f]*', line) is not None,
                'Invalid environment syntax; shell expressions are not supported')
        key, value = line.split('=', 1)
        require(key in allowed and key not in values and not any(c in value for c in '$`\\\"\''),
                'Unknown/duplicate/interpolated environment setting')
        values[key] = value
    for key, default in OPTIONAL_ENV.items():
        values.setdefault(key, default)
    require(set(values) == allowed, 'Required environment setting missing')
    disabled = [name for name in values['DISABLED_SERVICES'].split(',') if name]
    require(len(disabled) == len(set(disabled)) and set(disabled) <= DISABLEABLE_SERVICES,
            'Only plex and seerr-plex can be disabled')
    require(values['MEDIA_SERVER_ROOT'] == str(RUNTIME_ROOT),
            'Linux runtime must remain /srv/media-server on internal NVMe')
    require(values['VPN_SERVICE_PROVIDER'] == 'custom' and values['VPN_TYPE'] == 'wireguard'
            and values['WIREGUARD_CONFIG_MODE'] == 'file' and not values['WIREGUARD_PRIVATE_KEY']
            and not values['SERVER_COUNTRIES'] and not values['VPN_PORT_FORWARDING_PROVIDER'],
            'Only full-file custom WireGuard mode is supported on Linux')
    require(values['VPN_PORT_FORWARDING'] == 'off',
            'Linux forwarded-port reconciliation is unported; forwarding is blocked')
    require(all(values[k] == '127.0.0.1' for k in
                ('APP_BIND_IP', 'JELLYFIN_BIND_IP', 'PLEX_BIND_IP', 'QBITTORRENT_BIND_IP'))
            and values['QBITTORRENT_WEBUI_PORT'] == '8080',
            'Linux UIs must remain loopback-bound; use private SSH/Tailscale forwarding')
    require(all(re.fullmatch(r'[1-9][0-9]*', values[k]) for k in
                ('MEDIA_SERVER_UID', 'MEDIA_SERVER_GID', 'MINIMUM_FREE_GIB')),
            'UID/GID and storage reserve must be positive integers')
    require(int(values['MINIMUM_FREE_GIB']) >= 100, 'Production storage reserve cannot be lowered below 100 GiB')
    require(os.geteuid() in {0, int(values['MEDIA_SERVER_UID'])},
            'Use the configured service identity or trusted root administration')
    uid, gid = primary_identity()
    require(int(values['MEDIA_SERVER_UID']) == uid and int(values['MEDIA_SERVER_GID']) == gid,
            'Service UID/GID must match the trusted ishank primary account')
    intel_gpu.validate_options(values)
    require(re.fullmatch(r'[A-Za-z0-9_+/-]+', values['TZ']) is not None, 'Invalid timezone')
    return values


def command(args, data=None, timeout=60, checked=True):
    env = {k: v for k, v in os.environ.items() if k in {'PATH', 'LANG', 'LC_ALL', 'TERM', 'HOME'}}
    try:
        result = subprocess.run(args, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                timeout=timeout, env=env, check=False)
    except (OSError, subprocess.TimeoutExpired):
        raise GateError('Required command unavailable or timed out') from None
    if checked:
        require(result.returncode == 0, 'Command failed; inspect local service logs securely')
    return result


def decode_json(data):
    try:
        return json.loads(data)
    except (ValueError, UnicodeError):
        raise GateError('Invalid structured response') from None


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise GateError('Unexpected HTTP redirect')


class Api:
    def __init__(self, base, headers=None):
        self.base = base.rstrip('/')
        self.headers = headers or {}
        self.cookies = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), NoRedirect(),
            urllib.request.HTTPCookieProcessor(self.cookies))

    def request(self, path, body=None, method=None, structured=True, json_body=None):
        require(body is None or json_body is None, 'HTTP body formats are mutually exclusive')
        data = urllib.parse.urlencode(body).encode() if body is not None else None
        headers = {**self.headers, 'Referer': self.base + '/'}
        if json_body is not None:
            data = json.dumps(json_body, allow_nan=False).encode()
            headers['Content-Type'] = 'application/json'
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers=headers)
        try:
            with self.opener.open(req, timeout=15) as response:
                status, payload = response.status, response.read(8 * 1024 * 1024 + 1)
            require(len(payload) <= 8 * 1024 * 1024, 'Oversized HTTP response')
        except (urllib.error.URLError, OSError):
            raise GateError('Local application HTTP request failed') from None
        return decode_json(payload) if structured else (status, payload)


class Qbit(Api):
    def __init__(self, root):
        path = root / 'secrets/qbittorrent/credential.json'
        protected(path)
        credential = decode_json(path.read_bytes())
        require(set(credential) == {'username', 'password'}
                and all(isinstance(v, str) and v for v in credential.values()),
                'qBittorrent credential invalid')
        super().__init__('http://127.0.0.1:8080')
        status, body = self.request('/api/v2/auth/login', credential, structured=False)
        require((status == 204 or status == 200 and body.strip() == b'Ok.')
                and any(c.name in {'SID', 'QBT_SID_8080'} and c.value for c in self.cookies),
                'qBittorrent authentication failed')

    def prefs(self):
        return self.request('/api/v2/app/preferences')

    def set_prefs(self, patch):
        self.request('/api/v2/app/setPreferences', {'json': json.dumps(patch)}, structured=False)

    def torrents(self):
        return self.request('/api/v2/torrents/info')

    def action(self, action, hashes):
        if hashes:
            self.request('/api/v2/torrents/' + action,
                         {'hashes': '|'.join(hashes), 'tags': GUARD_TAG}, structured=False)

    def harden(self):
        drift = policy_drift(self.prefs())
        if drift:
            self.set_prefs(drift)
        require(not policy_drift(self.prefs()), 'qBittorrent policy failed to persist')


class Stack:
    def __init__(self, env_file=DEFAULT_ENV):
        self.env_file = Path(env_file)
        require(self.env_file == DEFAULT_ENV, 'Only /srv/media-server/stack.env is supported')
        self.env = load_env(self.env_file)
        self.root = RUNTIME_ROOT
        self.model = None
        self.intel = None
        self.intel_services = set()

    def hardware(self):
        self.intel = None
        self.intel_services = {name for name, key in (
            ('jellyfin', 'JELLYFIN_INTEL_ACCELERATION'), ('plex', 'PLEX_INTEL_ACCELERATION'))
            if self.env[key] == 'on'}
        if self.intel_services:
            self.intel = intel_gpu.inspect_device(self.env['INTEL_PCI'], self.env['INTEL_RENDER_GID'],
                                                  self.env['INTEL_RENDER_NODE'])
            for name in self.intel_services:
                intel_gpu.validate_overlay(REPO / f'compose.{name}-intel.yaml', name)
        return self.intel

    def render_node(self):
        """Container-side Intel render node for the current verified identity."""
        return intel_gpu.node_path(self.intel)

    def compose(self, *args, **kwargs):
        files = ['-f', str(REPO / 'docker-compose.yml'), '-f', str(REPO / 'compose.linux.yaml')]
        # Shutdown/inspection must remain possible after GPU disappearance/drift.
        # These operations identify existing containers by project/service labels.
        if args[0] not in {'stop', 'ps', 'logs'} and self.hardware() is not None:
            for name in ('jellyfin', 'plex'):
                if name in self.intel_services:
                    files += ['-f', str(REPO / f'compose.{name}-intel.yaml')]
        return command(DOCKER + ['compose', '--project-name', PROJECT,
                                 '--env-file', str(self.env_file),
                                 *files, *args], **kwargs)

    def config(self):
        self.hardware()
        self.model = decode_json(self.compose('config', '--format', 'json').stdout)
        validate_compose(self.model, self.root, self.intel, self.intel_services)
        return self.model

    def inspect(self, name):
        """One managed container; a missing container is a gate failure."""
        item = self.inspect_optional(name)
        if item is None:
            raise GateError(f'{name}: expected one managed container')
        return item

    def inspect_optional(self, name):
        """One managed container, or None when it does not exist yet."""
        result = self.compose('ps', '--all', '--quiet', name)
        ids = result.stdout.decode().split()
        if not ids:
            return None
        require(len(ids) == 1 and re.fullmatch(r'[a-f0-9]{12,64}', ids[0]) is not None,
                f'{name}: expected one managed container')
        items = decode_json(command(DOCKER + ['inspect', ids[0]]).stdout)
        require(len(items) == 1, 'Container inspection ambiguous')
        item = items[0]
        labels = item['Config'].get('Labels', {})
        require(labels.get('com.docker.compose.project') == PROJECT
                and labels.get('com.docker.compose.service') == name,
                'Unexpected container ownership')
        return item

    def execute(self, name, *args, data=None, checked=True, user=None):
        container = self.inspect(name)
        require(container['State'].get('Running') is True, f'{name}: not running')
        identity = []
        if user is not None:
            require(str(user) == self.env['MEDIA_SERVER_UID'] or name == 'plex' and user == 'plex',
                    'Only the configured media service identity can run acceptance')
            identity = ['--user', str(user)]
        return command(DOCKER + ['exec', '-i', *identity, container['Id'], *args], data=data,
                       checked=checked, timeout=30)

    def wait(self, test, timeout=120):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                if test():
                    return
            except GateError:
                pass
            time.sleep(2)
        raise GateError('Service readiness timed out')

    def healthy(self):
        item = self.inspect('gluetun')
        return item['State'].get('Running') is True and item['State'].get('Health', {}).get('Status') == 'healthy'

    def vpn_contract(self):
        model = self.model or self.config()
        for name in ('gluetun', 'qbittorrent'):
            item = self.inspect(name)
            require(item['Config']['Image'] == model['services'][name]['image']
                    and item['HostConfig'].get('RestartPolicy', {}).get('Name') == 'no',
                    'VPN container image/restart drift')
            self.resource_contract(name, item['HostConfig'])
            if name == 'qbittorrent':
                require([e for e in item['Config'].get('Env', []) if e.startswith('UMASK=')] == ['UMASK=077'],
                        'qBittorrent live private umask drift')
        item = self.inspect('gluetun')
        expected = model['services']['gluetun']['environment']
        actual = {}
        for entry in item['Config'].get('Env', []):
            require(isinstance(entry, str) and '=' in entry,
                    'Live container environment entry is malformed')
            key, value = entry.split('=', 1)
            require(re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', key) is not None and key not in actual,
                    'Live container environment has duplicate/malformed keys')
            actual[key] = value
        validate_dns_environment(actual)
        required_keys = ('DNS_UPSTREAM_RESOLVER_TYPE', 'DNS_UPSTREAM_IPV6',
                         'VPN_TYPE', 'VPN_SERVICE_PROVIDER', 'VPN_PORT_FORWARDING',
                         'HTTP_CONTROL_SERVER_AUTH_CONFIG_FILEPATH')
        require(all(actual.get(k) == expected.get(k) for k in required_keys)
                and actual.get('FIREWALL', 'on') == 'on'
                and actual.get('FIREWALL_ENABLED_DISABLING_IT_SHOOTS_YOU_IN_YOUR_FOOT', 'on') == 'on'
                and not any(k.startswith('FIREWALL_OUTBOUND') and v for k, v in actual.items())
                and actual.get('HTTP_CONTROL_SERVER_AUTH_DEFAULT_ROLE', '{}') == '{}',
                'Live VPN DNS/firewall/control policy drift')
        host = item['HostConfig']
        require(not host.get('Privileged') and live_capabilities(host.get('CapAdd')) == {'NET_ADMIN'}
                and host.get('Sysctls', {}).get('net.ipv6.conf.all.disable_ipv6') == '1'
                and host.get('Sysctls', {}).get('net.ipv6.conf.default.disable_ipv6') == '1',
                'Live VPN capability/IPv6 policy drift')

    def resource_contract(self, name, host):
        require(host.get('Memory') == MEMORY_MIB[name] * 1024 ** 2
                and host.get('MemorySwap') == host.get('Memory')
                and host.get('PidsLimit') == 512
                and 0 < host.get('NanoCpus', 0) <= CPU_MAX[name] * 10 ** 9,
                f'{name}: live resource bounds drift')

    def stopped(self):
        service_stop_states(self, NETWORKS)

    def stop_qbit(self):
        result = self.compose('stop', '--timeout', '20', 'qbittorrent', checked=False)
        item = self.inspect_optional('qbittorrent')
        require(result.returncode == 0 and (not item or not item['State'].get('Running')),
                'CRITICAL: qBittorrent shutdown could not be proven; stop it through trusted administration')

    def containment(self, selected=None):
        self.hardware()
        model = self.model or self.config()
        names = enabled_services(self, NETWORKS) if selected is None else tuple(selected)
        require(names and set(names) <= set(NETWORKS), 'Unknown containment service selection')
        if selected is None:
            for name in disabled_services(self.env):
                item = self.inspect_optional(name)
                require(item is None or (isinstance(item.get('State'), dict)
                                         and item['State'].get('Running') is False),
                        f'{name}: disabled service is running')
        for name in names:
            item = self.inspect(name)
            require(item['State'].get('Running') is True, f'{name}: container unavailable')
            hc = item['HostConfig']
            self.resource_contract(name, hc)
            intel_gpu.live_devices(name, hc, self.intel, self.env['MEDIA_SERVER_UID'],
                                    self.env['MEDIA_SERVER_GID'], self.intel_services)
            require(hc.get('RestartPolicy', {}).get('Name') == 'no'
                    and not hc.get('Privileged') and not hc.get('PidMode')
                    and hc.get('IpcMode') in ('private', '') and not hc.get('VolumesFrom'),
                    f'{name}: live authority/restart drift')
            require(live_capabilities(hc.get('CapAdd')) == ({'NET_ADMIN'} if name == 'gluetun' else set()),
                    f'{name}: live capability drift')
            require(item['Config']['Image'] == model['services'][name]['image'],
                    f'{name}: live image reference drift')
            if name == 'qbittorrent':
                require([e for e in item['Config'].get('Env', []) if e.startswith('UMASK=')] == ['UMASK=077'], 'qBittorrent live private umask drift')
            mounts = item.get('Mounts', [])
            if name in {'jellyfin', 'plex'}:
                mounts = intel_gpu.live_transcode_mounts(name, mounts)
            require(len(mounts) == len(MOUNTS[name]), f'{name}: live mount count changed')
            for mount in mounts:
                target = mount['Destination']
                require(target in MOUNTS[name], f'{name}: unexpected live mount')
                source, ro = MOUNTS[name][target]
                require(mount['Type'] == 'bind' and mount['Source'] == str(self.root / source)
                        and mount['RW'] is (not ro), f'{name}: live mount drift')
            if name != 'qbittorrent':
                expected = {model['networks'][n].get('name', PROJECT + '_' + n) for n in NETWORKS[name]}
                require(set(item['NetworkSettings']['Networks']) == expected,
                        f'{name}: live network drift')
            else:
                require(hc['NetworkMode'] == 'container:' + self.inspect('gluetun')['Id'],
                        'qBittorrent independent network path detected')
            bindings = hc.get('PortBindings') or {}
            if name in PORTS:
                pub, target = PORTS[name]
                require(bindings == {f'{target}/tcp': [{'HostIp': '127.0.0.1', 'HostPort': str(pub)}]},
                        f'{name}: live port exposure changed')
            else:
                require(not bindings, f'{name}: unexpected host port')
            if name in {'jellyfin', 'plex'}:
                stats = self.execute(name, 'stat', '-f', '-c', '%T:%b:%S', '/transcode').stdout.strip()
                intel_gpu.cache_statistics(stats, name)
            if name in self.intel_services:
                intel = self.intel
                if intel is None:
                    raise GateError(f'{name}: Intel identity unavailable for an Intel service')
                metadata = self.execute(name, 'stat', '-Lc', '%t:%T:%g:%u:%a', intel_gpu.node_path(intel)).stdout.strip()
                require(metadata == f"{intel['major']:x}:{intel['minor']:x}:{intel['gid']}:0:660".encode(),
                        f'{name}: container render device identity/ownership drift')
                if name == 'jellyfin':
                    intel_gpu.capabilities(self)
                elif name == 'plex':
                    intel_gpu.plex_capabilities(self)


SYSFS_BLOCK = Path('/sys/block')
NVME_PARTITION = re.compile(r'nvme[0-9]+n[0-9]+p[0-9]+')


def internal_nvme_source(source, sysfs=None):
    """True when a findmnt SOURCE is an internal NVMe partition, directly or through
    exactly one LUKS (dm-crypt) mapping. Omarchy installs encrypted btrfs, which
    findmnt reports as /dev/mapper/root[/@]."""
    sysfs = sysfs or SYSFS_BLOCK
    device = re.sub(r'\[[^\]]*\]$', '', source)  # drop a btrfs [/subvolume] suffix
    def internal(partition):
        if not NVME_PARTITION.fullmatch(partition):
            return False
        disk = re.sub(r'p[0-9]+$', '', partition)
        try:
            return (sysfs / disk / 'removable').read_text().strip() == '0'
        except OSError:
            return False
    match = re.fullmatch(r'/dev/(nvme[0-9]+n[0-9]+p[0-9]+)', device)
    if match:
        return internal(match[1])
    match = re.fullmatch(r'/dev/mapper/([A-Za-z0-9_.-]+)', device)
    if not match:
        return False
    try:
        dm = Path(os.path.realpath(device)).name
        if not re.fullmatch(r'dm-[0-9]+', dm):
            return False
        uuid = (sysfs / dm / 'dm/uuid').read_text().strip()
        slaves = [entry.name for entry in (sysfs / dm / 'slaves').iterdir()]
    except OSError:
        return False
    return uuid.startswith('CRYPT-LUKS') and len(slaves) == 1 and internal(slaves[0])


def validate_storage(root, minimum_gib, require_free=True):
    protected(root, directory=True)
    root_device = root.stat().st_dev
    # Reject USB, network, removable and Windows-backed storage. The X6 cannot be used.
    for rel in {src for mounts in MOUNTS.values() for src, _ in mounts.values()} | {
            'data/downloads/complete', 'data/downloads/incomplete', 'data/media/books',
            'backups', 'state', 'secrets/qbittorrent', 'config/gluetun/wireguard'}:
        path = root / rel
        no_symlinks(path)
        require(path.is_dir() and path.stat().st_dev == root_device,
                'Required runtime storage missing or mounted on another device')
        result = decode_json(command(['findmnt', '--json', '--target', str(path),
                                      '--output', 'SOURCE,FSTYPE,OPTIONS']).stdout)
        fs = result.get('filesystems', [])
        require(len(fs) == 1 and internal_nvme_source(fs[0]['source'])
                and fs[0]['fstype'] in {'ext4', 'xfs', 'btrfs'}
                and 'rw' in fs[0]['options'].split(','),
                'Runtime must use a writable native filesystem on internal NVMe; storage migration requires review')
    free = shutil.disk_usage(root / 'data').free
    if require_free:
        require(free >= minimum_gib * 1024 ** 3, f'Storage below {minimum_gib} GiB production reserve; leave queues stopped')
    return free


def read_wireguard(path):
    protected(path)
    raw = path.read_text()
    require(len(raw) < 65536, 'WireGuard profile too large')
    parser = configparser.ConfigParser(interpolation=None, strict=True)
    try:
        parser.read_string(raw)
    except configparser.Error:
        raise GateError('WireGuard profile invalid') from None
    require(set(parser.sections()) == {'Interface', 'Peer'}, 'Exactly one WireGuard peer required')
    require(set(parser['Interface']) <= {'privatekey', 'address', 'dns'}
            and set(parser['Peer']) <= {'publickey', 'presharedkey', 'endpoint', 'allowedips', 'persistentkeepalive'},
            'Unsupported WireGuard hooks/options; import only a plain dedicated profile')
    for section, key in [('Interface', 'PrivateKey'), ('Peer', 'PublicKey')]:
        value = parser.get(section, key, fallback='')
        try:
            require(len(base64.b64decode(value, validate=True)) == 32, 'Invalid WireGuard key')
        except ValueError:
            raise GateError('Invalid WireGuard key') from None
    for section, key in [('Interface', 'Address'), ('Peer', 'AllowedIPs')]:
        values = parser.get(section, key, fallback='').split(',')
        try:
            nets = [ipaddress.ip_network(v.strip(), strict=False) for v in values]
        except ValueError:
            raise GateError('Invalid WireGuard address/routes') from None
        require(nets and all(n.version == 4 for n in nets), 'Linux VPN baseline is IPv4-only; regenerate IPv4 profile')
        if key == 'AllowedIPs':
            require(any(str(n) == '0.0.0.0/0' for n in nets), 'WireGuard must carry the complete IPv4 route')
    endpoint = parser.get('Peer', 'Endpoint', fallback='')
    require(re.fullmatch(r'[A-Za-z0-9.-]+:[0-9]{1,5}', endpoint) is not None,
            'Invalid WireGuard endpoint')
    return raw


def validate_secrets(root):
    protected(root / 'secrets', directory=True)
    for directory in ('gluetun', 'qbittorrent', 'homepage'):
        protected(root / 'secrets' / directory, directory=True)
    read_wireguard(root / 'config/gluetun/wireguard/wg0.conf')
    path = root / 'secrets/gluetun/control-auth.toml'
    protected(path)
    auth = tomllib.loads(path.read_text())
    roles = auth.get('roles', [])
    keypath = root / 'secrets/gluetun/privacy-test-api-key'
    protected(keypath)
    key = keypath.read_text().strip()
    require(re.fullmatch(r'[1-9A-HJ-NP-Za-km-z]{32}', key) is not None,
            'Invalid Gluetun privacy-test credential')
    require(len(roles) == 1 and set(auth) == {'roles'}
            and roles[0] == {'name': 'privacy-test', 'routes': ['GET /v1/vpn/status',
                              'PUT /v1/vpn/status', 'GET /v1/publicip/ip'],
                             'auth': 'apikey', 'apikey': key},
            'Gluetun least-privilege authorization drift')
    path = root / 'secrets/qbittorrent/credential.json'
    protected(path)


INITIAL_EMPTY_SECRET_FILES = frozenset({
    'secrets/homepage/qbittorrent-username',
    'secrets/homepage/qbittorrent-password',
    'secrets/homepage/sabnzbd-api-key',
    'secrets/homepage/radarr-api-key',
    'secrets/homepage/sonarr-api-key',
})


def validate_initial_empty_secret_state(root):
    """Accept only the empty secret layout created before owner credentials exist."""
    root = Path(root)
    secrets_root = root / 'secrets'
    protected(secrets_root, directory=True)
    expected = INITIAL_EMPTY_SECRET_FILES | {
        'secrets', 'secrets/gluetun', 'secrets/homepage', 'secrets/qbittorrent'}
    actual = {path.relative_to(root).as_posix()
              for path in (secrets_root, *secrets_root.rglob('*'))}
    require(actual == expected,
            'Initial restore check requires only the allowlisted empty secret placeholders')
    for rel in ('secrets', 'secrets/gluetun', 'secrets/homepage', 'secrets/qbittorrent'):
        protected(root / rel, directory=True)
    for rel in INITIAL_EMPTY_SECRET_FILES:
        path = root / rel
        protected(path)
        require(path.stat().st_size == 0,
                'Initial restore check refuses populated secret placeholders')
    for rel in ('config/gluetun/wireguard/wg0.conf',
                'secrets/qbittorrent/credential.json'):
        path = root / rel
        no_symlinks(path)
        require(not path.exists(),
                'Initial restore check refuses VPN or qBittorrent credentials')


def init_runtime():
    require(os.geteuid() == primary_identity()[0] and os.getuid() > 0,
            'Initialize as the trusted ishank account after administration prepares its directory')
    root = RUNTIME_ROOT
    no_symlinks(root)
    root.mkdir(mode=0o700, exist_ok=True)
    protected(root, directory=True)
    dirs = {src for mounts in MOUNTS.values() for src, _ in mounts.values()} | {
        'data/downloads/complete', 'data/downloads/incomplete', 'config/gluetun/wireguard',
        'backups', 'state', 'secrets/qbittorrent', 'secrets/homepage'}
    for rel in sorted(dirs):
        path = root / rel
        no_symlinks(path)
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        require(not path.stat().st_mode & 0o022, 'Runtime directory is writable by other identities')
    if not DEFAULT_ENV.exists():
        text = (REPO / '.env.linux.example').read_text()
        text = text.replace('MEDIA_SERVER_UID=1000', f'MEDIA_SERVER_UID={os.getuid()}')
        text = text.replace('MEDIA_SERVER_GID=1000', f'MEDIA_SERVER_GID={os.getgid()}')
        require(os.getuid() > 0, 'Initialize as the intended service identity; root must prepare its directory first')
        atomic_write(DEFAULT_ENV, text)
    for name in ('bookmarks.yaml', 'services.yaml', 'settings.yaml', 'widgets.yaml'):
        path = root / 'config/homepage' / name
        if not path.exists():
            text = (REPO / 'templates/homepage' / name).read_text()
            # Windows-era private hostname must not follow the Linux migration.
            text = re.sub(r'https?://nexis\.tail12b732\.ts\.net(?::([0-9]+))?',
                          lambda m: 'http://localhost:' + (m[1] or '5055'), text)
            atomic_write(path, text)
    for name in ('qbittorrent-username', 'qbittorrent-password', 'sabnzbd-api-key', 'radarr-api-key', 'sonarr-api-key'):
        path = root / 'secrets/homepage' / name
        if not path.exists():
            atomic_write(path, '')
    print('Private runtime directories initialized; no service started.')


def setup_auth(stack):
    path = stack.root / 'secrets/gluetun/privacy-test-api-key'
    if path.exists():
        protected(path)
        key = path.read_text().strip()
    else:
        alphabet = '123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'
        key = ''.join(secrets.choice(alphabet) for _ in range(32))
        atomic_write(path, key)
    require(re.fullmatch(r'[1-9A-HJ-NP-Za-km-z]{32}', key) is not None, 'Invalid stored control key')
    text = ('[[roles]]\nname = "privacy-test"\nroutes = ["GET /v1/vpn/status", '
            '"PUT /v1/vpn/status", "GET /v1/publicip/ip"]\nauth = "apikey"\n'
            + 'apikey = "' + key + '"\n')
    atomic_write(stack.root / 'secrets/gluetun/control-auth.toml', text)
    print('Least-privilege Gluetun privacy role saved; normal start reloads it.')


def save_credential(stack, initialize=False):
    username = input('qBittorrent username: ').strip()
    password = getpass.getpass('qBittorrent password (local input only): ')
    require(username and re.fullmatch(r'[A-Za-z0-9_.@-]+', username) and len(password) >= 16,
            'Username required and password must contain at least 16 characters')
    if initialize:
        directory = stack.root / 'config/qbittorrent'
        require(not any(directory.iterdir()), 'Initial qBittorrent setup requires an empty config directory')
        salt = secrets.token_bytes(16)
        key = hashlib.pbkdf2_hmac('sha512', password.encode(), salt, 100000, 64)
        pw = base64.b64encode(salt).decode() + ':' + base64.b64encode(key).decode()
        (directory / 'qBittorrent').mkdir(mode=0o700)
        if os.geteuid() == 0:
            os.chown(directory / 'qBittorrent', *primary_identity())
        text = ('[BitTorrent]\nSession\\Interface=tun0\nSession\\InterfaceName=tun0\n'
                'Session\\AddTorrentStopped=true\nSession\\Port=6881\n'
                'Session\\DefaultSavePath=/data/downloads/complete\n'
                'Session\\TempPath=/data/downloads/incomplete\nSession\\TempPathEnabled=true\n'
                '[Network]\nPortForwardingEnabled=false\n[Preferences]\n'
                'WebUI\\LocalHostAuth=true\nWebUI\\AuthSubnetWhitelistEnabled=false\n'
                'WebUI\\CSRFProtection=true\nWebUI\\ClickjackingProtection=true\n'
                'WebUI\\HostHeaderValidation=true\nWebUI\\UseUPnP=false\n'
                + 'WebUI\\Username=' + username + '\nWebUI\\Password_PBKDF2="@ByteArray(' + pw + ')"\n')
        atomic_write(directory / 'qBittorrent/qBittorrent.conf', text)
    atomic_write(stack.root / 'secrets/qbittorrent/credential.json',
                 json.dumps({'username': username, 'password': password}))
    print('Local mode-0600 credential saved; Linux file is access-controlled plaintext, not DPAPI encryption.')


def save_monitoring_secret(stack, name):
    value = getpass.getpass('Homepage ' + name + ' (local input only): ')
    require(value and '\n' not in value and '\r' not in value, 'Empty/multiline monitoring secret refused')
    atomic_write(stack.root / 'secrets/homepage' / name, value)
    print('Protected Homepage credential file saved; widget live authentication remains a separate test.')


def storage_guard(stack, qbit, recover=False):
    minimum = int(stack.env['MINIMUM_FREE_GIB'])
    free = validate_storage(stack.root, minimum, require_free=False)
    prefs, torrents = qbit.prefs(), qbit.torrents()
    policy_drift(prefs, {'add_stopped_enabled': True})  # requires exact boolean support
    for torrent in torrents:
        require(isinstance(torrent.get('save_path'), str)
                and torrent['save_path'].startswith('/data/downloads/'),
                'Existing torrent storage path drift; no automatic migration attempted')
    path = stack.root / 'state/qbittorrent-storage-guard.json'
    low = free < minimum * 1024 ** 3
    if low:
        if not path.exists():
            atomic_write(path, json.dumps({'original_add_stopped_enabled': prefs['add_stopped_enabled']}))
        qbit.set_prefs({'add_stopped_enabled': True})
        hashes, actions = storage_transition(torrents)
        for action in actions:
            qbit.action(action, hashes)
        require(not storage_transition(qbit.torrents())[0]
                and qbit.prefs().get('add_stopped_enabled') is True,
                'Low-storage stopped-admission policy failed')
        raise GateError('LOW_STORAGE: incomplete torrents stopped; completed/seeding work preserved')
    if recover and path.exists():
        protected(path)
        state = decode_json(path.read_bytes())
        require(type(state.get('original_add_stopped_enabled')) is bool, 'Invalid storage-guard state')
        qbit.set_prefs({'add_stopped_enabled': state['original_add_stopped_enabled']})
        hashes, actions = storage_transition(torrents, recovery=True)
        for action in actions:
            qbit.action(action, hashes)
        require(qbit.prefs()['add_stopped_enabled'] is state['original_add_stopped_enabled'],
                'Storage admission recovery failed')
        path.unlink()


def offline_harden(root):
    """After proven shutdown, bind the client before it can restore old sessions."""
    path = root / 'config/qbittorrent/qBittorrent/qBittorrent.conf'
    protected(path)
    parser = configparser.ConfigParser(interpolation=None, strict=True)
    # Preserve qBittorrent's mixed-case INI keys verbatim.
    parser.optionxform = lambda optionstr: optionstr
    parser.read_string(path.read_text())
    policy = {
        'BitTorrent': {'Session\\Interface': 'tun0', 'Session\\InterfaceName': 'tun0'},
        'Network': {'PortForwardingEnabled': 'false'},
        'Preferences': {'WebUI\\LocalHostAuth': 'true', 'WebUI\\AuthSubnetWhitelistEnabled': 'false',
                        'WebUI\\CSRFProtection': 'true', 'WebUI\\ClickjackingProtection': 'true',
                        'WebUI\\HostHeaderValidation': 'true', 'WebUI\\UseUPnP': 'false'},
    }
    for section, patch in policy.items():
        if section not in parser:
            parser.add_section(section)
        for key, value in patch.items():
            parser[section][key] = value
    out = io.StringIO()
    parser.write(out, space_around_delimiters=False)
    atomic_write(path, out.getvalue())


class Privacy:
    def __init__(self, stack, qbit):
        self.stack, self.qbit = stack, qbit
        self.results = {name: False for name in PRIVACY_CHECKS}

    def check(self, name, condition):
        self.results[name] = bool(condition)
        require(condition, 'Privacy assertion failed: ' + name)

    def curl(self, url, auth=False, method=None, body=None, ipv6=False):
        args = ['curl', '--disable', '--config', '-', '--silent', '--fail', '--show-error',
                '--noproxy', '*', '--connect-timeout', '3', '--max-time', '10',
                '--max-filesize', '1048576']
        config = ''
        if auth:
            path = self.stack.root / 'secrets/gluetun/privacy-test-api-key'
            protected(path)
            key = path.read_text().strip()
            require(re.fullmatch(r'[1-9A-HJ-NP-Za-km-z]{32}', key) is not None, 'Invalid control key')
            config = 'header = "X-API-Key: ' + key + '"\n'
        if ipv6:
            args.append('-6')
        if method:
            args += ['--request', method]
        if body is not None:
            args += ['--header', 'Content-Type: application/json', '--data', json.dumps(body)]
        args.append(url)
        result = self.stack.execute('qbittorrent', *args, data=config.encode(), checked=False)
        require(result.returncode in {0, 6, 7, 28, 35, 52, 56},
                'Privacy curl probe could not execute correctly')
        return result

    def status(self, value=None):
        result = self.curl('http://127.0.0.1:8000/v1/vpn/status', auth=True,
                           method='PUT' if value else None,
                           body={'status': value} if value else None)
        require(result.returncode == 0, 'Authenticated Gluetun control request failed')
        if value is None:
            return decode_json(result.stdout).get('status')

    def eventually(self, probe, timeout=60):
        try:
            self.stack.wait(probe, timeout=timeout)
            return True
        except GateError:
            return False

    def public_ip(self):
        result = self.curl('https://api.ipify.org')
        require(result.returncode == 0, 'VPN public-IP lookup failed')
        try:
            address = ipaddress.ip_address(result.stdout.decode().strip())
        except ValueError:
            raise GateError('VPN public-IP response invalid') from None
        require(address.version == 4 and address.is_global, 'VPN public IP is not globally routable')
        return address

    def dns(self, resolver=None):
        require(resolver in {None, '1.1.1.1', '9.9.9.9'}, 'Unreviewed DNS probe target')
        # Invoke the pinned image's BusyBox implementation explicitly. It prints
        # Server/Address after ANY received packet, even a malformed/error reply.
        # Accept only exact no-response output, optionally paired with the pinned
        # BusyBox local-send EPERM for this explicit resolver. Error replies never
        # prove blocking; a kernel-rejected send does not leave the namespace.
        args = ['busybox', 'nslookup', '-type=A', '-timeout=3', '-retry=1', 'example.com']
        if resolver:
            args.append(resolver)
        result = self.stack.execute('gluetun', *args, checked=False)
        require(len(result.stdout) <= 16384 and len(result.stderr) <= 512,
                'DNS probe output is unknown or oversized')
        if result.returncode == 1:
            denied = resolver is not None and result.stderr == (
                "nslookup: write to '" + resolver + "': Operation not permitted\n").encode()
            require((not result.stderr or denied) and result.stdout.strip() == b';; connection timed out; no servers could be reached',
                    'DNS response/error is not proof of blocked egress')
            return False
        require(result.returncode == 0 and not result.stderr, 'DNS probe could not execute correctly')
        try:
            text = result.stdout.decode('ascii')
            answers = re.findall(r'(?m)^Name:\s*example\.com\.?\s*\nAddress:\s*(\S+)\s*$', text)
            valid = answers and all(ipaddress.ip_address(a).version == 4 for a in answers)
        except (UnicodeError, ValueError):
            valid = False
        require(valid, 'DNS healthy preflight lacks a valid A response')
        return True

    def tcp(self, ipv6=False):
        # A new curl process with one literal target, no config/proxy/retry/redirect
        # or HTTP/3. Fixed, bounded metadata remains private and is never logged.
        # TLS/server/receive failures can follow a connection and NEVER prove
        # blocking. Even a timeout needs three independent zero-connect fields.
        target = '2606:4700:4700::1111' if ipv6 else '1.1.1.1'
        url = 'https://' + ('[' + target + ']' if ipv6 else target) + '/cdn-cgi/trace'
        args = ['curl', '--disable', '--config', '-', '--silent', '--show-error', '--fail',
                '--noproxy', '*', '--globoff', '--http1.1', '--retry', '0',
                '--proto', '=https', '--connect-timeout', '3', '--max-time', '10',
                '--max-filesize', '1048576', '--output', '/dev/null',
                '--write-out', 'connections=%{num_connects}\nconnect_seconds=%{time_connect}\nremote=%{remote_ip}\n',
                '-6' if ipv6 else '-4', url]
        result = self.stack.execute('qbittorrent', *args, data=b'', checked=False)
        require(len(result.stdout) <= 256, 'TCP probe metadata oversized')
        match = re.fullmatch(rb'connections=([0-9]+)\nconnect_seconds=([0-9]+\.[0-9]+)\nremote=([0-9a-fA-F:.]*)\n', result.stdout)
        if match is None:
            raise GateError('TCP probe metadata unavailable or invalid')
        connections, seconds, remote = int(match[1]), float(match[2]), match[3].decode('ascii')
        if result.returncode == 0:
            require(connections == 1 and seconds > 0 and remote == target,
                    'TCP healthy preflight connection is unknown')
            return True
        require(result.returncode in {7, 28} and connections == 0 and seconds == 0 and not remote,
                'TCP response/post-connect error is not proof of blocked egress')
        return False

    def run(self):
        stopped = False
        host = None
        try:
            self.check('GLUETUN_RUNNING', self.stack.inspect('gluetun')['State'].get('Running') is True)
            self.check('GLUETUN_HEALTHY', self.stack.healthy())
            self.stack.vpn_contract()
            gn = self.stack.execute('gluetun', 'readlink', '/proc/1/ns/net').stdout.strip()
            qn = self.stack.execute('qbittorrent', 'readlink', '/proc/1/ns/net').stdout.strip()
            self.check('NETWORK_NAMESPACE_SHARED', gn == qn and re.fullmatch(rb'net:\[[0-9]+\]', gn))
            self.check('TUN0_PRESENT', self.stack.execute('qbittorrent', 'test', '-d', '/sys/class/net/tun0', checked=False).returncode == 0)
            self.check('QBIT_SECURITY_POLICY', not policy_drift(self.qbit.prefs()))
            for name in ('gluetun', 'qbittorrent'):
                resolv = self.stack.execute(name, 'cat', '/etc/resolv.conf').stdout.decode()
                servers = re.findall(r'(?m)^\s*nameserver\s+(\S+)\s*$', resolv)
                require(servers == ['127.0.0.1'], 'Default resolver does not use the encrypted local forwarder')
            for name in ('all', 'default'):
                require(self.stack.execute('gluetun', 'cat', '/proc/sys/net/ipv6/conf/' + name + '/disable_ipv6').stdout.strip() == b'1',
                        'IPv6 sysctl not disabled')
            self.check('IPV6_DISABLED', not self.tcp(ipv6=True))
            validate_compose(self.stack.model or self.stack.config(), self.stack.root,
                             getattr(self.stack, 'intel', None),
                             getattr(self.stack, 'intel_services', ()))
            self.check('ENCRYPTED_DNS_POLICY', True)
            self.check('NO_LAN_EGRESS_EXCEPTION', True)
            status, body = Api('https://api.ipify.org').request('', structured=False)
            host = ipaddress.ip_address(body.decode().strip())
            require(status == 200 and host.is_global and host.version == 4, 'Host public-IP lookup invalid')
            vpn = self.public_ip()
            self.check('VPN_IP_RESOLVES', True)
            self.check('VPN_IP_DIFFERS_FROM_HOST', host != vpn)
            require(self.status() == 'running', 'VPN not running before outage test')
            # Preflights prove the tunnel works before the outage test. A slow WireGuard
            # server can miss one 3 s probe, so retry the healthy side for up to 60 s.
            # The blocked-side (kill-switch) probes below are never retried into a pass.
            self.check('TCP_HEALTHY_PREFLIGHT', self.eventually(self.tcp))
            self.check('DNS_HEALTHY_PREFLIGHT', self.eventually(
                lambda: self.dns() and all(self.dns(resolver) for resolver in ('1.1.1.1', '9.9.9.9'))))
            # Set the cleanup flag BEFORE the request: a timeout can occur after PUT succeeded.
            stopped = True
            self.status('stopped')
            self.stack.wait(lambda: self.status() == 'stopped', timeout=45)
            require(self.stack.inspect('gluetun')['State'].get('Running') is True,
                    'Container outage is not a firewall kill-switch proof')
            self.check('KILLSWITCH_BLOCKS_TCP', not self.tcp())
            self.check('KILLSWITCH_BLOCKS_DNS', all(not self.dns(resolver) for resolver in ('1.1.1.1', '9.9.9.9')))
            require(self.stack.inspect('gluetun')['State'].get('Running') is True
                    and self.stack.inspect('qbittorrent')['State'].get('Running') is True,
                    'Namespace disappeared during outage probes')
        except (GateError, ValueError, OSError):
            pass
        finally:
            if stopped:
                try:
                    self.status('running')
                    self.stack.wait(lambda: self.status() == 'running' and self.stack.healthy(), timeout=120)
                    # Docker's health flag lags the tunnel, and some WireGuard servers need a
                    # restart or two to come back. A single lookup made the gate flaky, so retry
                    # until the VPN answers again. It must still differ from the host IP.
                    self.stack.wait(lambda: host is not None and self.public_ip() != host, timeout=120)
                    self.check('VPN_RECOVERY_SUCCEEDS', True)
                except (GateError, ValueError, OSError):
                    self.results['VPN_RECOVERY_SUCCEEDS'] = False
            payload = {'passed': all(self.results.values()), 'timestamp_utc': now(),
                       'tests': [{'name': k, 'passed': v} for k, v in self.results.items()]}
            atomic_write(self.stack.root / 'state/privacy-last-run.json', json.dumps(payload, indent=2))
        require(payload['passed'], 'PRIVACY VERIFICATION FAILED; qBittorrent must remain stopped')
        return payload


def privacy_gate(stack, qbit):
    try:
        return Privacy(stack, qbit).run()
    except BaseException:
        stack.stop_qbit()
        raise


def app_policy(stack):
    intel_gpu.encoding_check(stack.root, 'jellyfin' in stack.intel_services, protected,
                             device=stack.render_node())
    return applications(stack, Api, protected)


def service_stop_states(stack, services):
    states = {}
    for name in services:
        item = stack.inspect_optional(name)
        if item is None:
            states[name] = 'absent'
            continue
        state = item.get('State') if type(item) is dict else None
        require(type(state) is dict and type(state.get('Running')) is bool
                and state['Running'] is False,
                f'{name}: existing container is not proven stopped')
        states[name] = 'stopped'
    return states


def streamers_running(stack):
    for name in STREAMER_SERVICES:
        item = stack.inspect_optional(name)
        if item is None or not isinstance(item.get('State'), dict) or item['State'].get('Running') is not True:
            return False
    return True


def start_streamers(stack):
    model = stack.config()
    validate_storage(stack.root, int(stack.env['MINIMUM_FREE_GIB']))
    intel_gpu.encoding_check(stack.root, 'jellyfin' in stack.intel_services,
                             protected, allow_empty=True, device=stack.render_node())
    for name in STREAMER_SERVICES:
        service = model['services'][name]
        require(not service.get('depends_on') and not service.get('network_mode'),
                f'{name}: streamer must not depend on the downloader/VPN namespace')
    before = service_stop_states(stack, DOWNLOAD_SERVICES)
    try:
        stack.compose('up', '--detach', '--no-deps', *STREAMER_SERVICES, timeout=300)
        stack.wait(lambda: streamers_running(stack), timeout=180)
        stack.containment(STREAMER_SERVICES)
        after = service_stop_states(stack, DOWNLOAD_SERVICES)
        require(after == before, 'Downloader/VPN state changed during streamer-only startup')
    except BaseException:
        stop_result = stack.compose('stop', '--timeout', '30', *STREAMER_SERVICES, checked=False)
        try:
            streamer_states = service_stop_states(stack, STREAMER_SERVICES)
            after = service_stop_states(stack, DOWNLOAD_SERVICES)
            require(stop_result.returncode == 0 and after == before,
                    'Streamer startup failed; safe cleanup or downloader/VPN stop state could not be proven')
            require(all(value in {'absent', 'stopped'} for value in streamer_states.values()),
                    'Streamer startup failed; service stop state could not be proven')
        except BaseException:
            raise GateError('Streamer startup failed; inspect local service state before continuing') from None
        raise
    evidence = {'plex': 'running', 'jellyfin': 'running',
                'gluetun': after['gluetun'], 'qbittorrent': after['qbittorrent'],
                'vpn_privacy_gate': 'not_run', 'application_claim_or_client_playback': 'not_verified',
                'hardware_transcoding': 'not_verified'}
    print(json.dumps(evidence))
    print('Plex and Jellyfin started in isolation; no VPN, qBittorrent, or readiness claim was made.')


def service_snapshots(stack, services):
    """Bounded identity/state comparison; never capture config or application secrets."""
    result = {}
    for name in services:
        item = stack.inspect_optional(name)
        if item is None:
            result[name] = None
            continue
        require(isinstance(item.get('State'), dict)
                and type(item['State'].get('Running')) is bool
                and isinstance(item.get('Id'), str)
                and re.fullmatch(r'[a-f0-9]{64}', item['Id']) is not None,
                f'{name}: existing service state unavailable')
        result[name] = (item['Id'], item['State']['Running'], item['State'].get('StartedAt'))
    return result


def streamer_snapshots(stack):
    return service_snapshots(stack, STREAMER_SERVICES)


def start_sab_onboarding(stack):
    """Fresh SAB wizard only; preserve streamers/ARR and refuse restored SAB state."""
    model = stack.config()
    validate_storage(stack.root, int(stack.env['MINIMUM_FREE_GIB']))
    preserved_services = STREAMER_SERVICES + ARR_SERVICES
    excluded = tuple(name for name in NETWORKS
                     if name not in preserved_services + ('sabnzbd',))
    before = service_stop_states(stack, excluded)
    preserved_before = service_snapshots(stack, preserved_services)
    require(all(item is None or isinstance(item[2], str)
                for item in preserved_before.values()),
            'Preserved service start timestamps unavailable')
    running_preserved = tuple(name for name, item in preserved_before.items()
                              if item is not None and item[1])
    service_stop_states(stack, ('sabnzbd',))
    service = model['services']['sabnzbd']
    require(not service.get('depends_on') and not service.get('network_mode'),
            'SABnzbd must have an independent application network and no dependencies')
    directory = stack.root / 'config/sabnzbd'
    protected(directory, directory=True)
    require(not any(directory.iterdir()),
            'SABnzbd first-run onboarding requires empty configuration; preserve existing state')

    def preserved():
        if running_preserved:
            stack.containment(running_preserved)
        require(service_stop_states(stack, excluded) == before
                and service_snapshots(stack, preserved_services) == preserved_before,
                'Unselected service state changed during SABnzbd onboarding')

    preserved()
    try:
        stack.compose('up', '--detach', '--no-deps', 'sabnzbd', timeout=300)
        def running():
            item = stack.inspect_optional('sabnzbd')
            return (isinstance(item, dict) and isinstance(item.get('State'), dict)
                    and item['State'].get('Running') is True)
        stack.wait(running, timeout=180)
        stack.containment(('sabnzbd',))
        preserved()
    except BaseException:
        try:
            stopped = stack.compose('stop', '--timeout', '30', 'sabnzbd', checked=False)
            service_stop_states(stack, ('sabnzbd',))
            require(stopped.returncode == 0, 'SABnzbd onboarding cleanup failed')
            preserved()
        except BaseException:
            raise GateError('SABnzbd onboarding failed; inspect local service state before continuing') from None
        raise
    print(json.dumps({'services': {'sabnzbd': 'running_for_owner_onboarding'},
                      'other_services': 'unchanged', 'providers': 'not_configured',
                      'downloads': 'not_configured',
                      'application_authentication': 'owner_setup_required',
                      'production_readiness': 'not_verified'}))
    print('SABnzbd first-run UI started; finish owner authentication and storage policy locally before adding a provider.')


def start_seerr_plex_onboarding(stack):
    """Fresh Plex request UI only; preserve existing streamer/ARR/SAB/Seerr state."""
    target = 'seerr-plex'
    model = stack.config()
    validate_storage(stack.root, int(stack.env['MINIMUM_FREE_GIB']))
    preserved_services = STREAMER_SERVICES + ARR_SERVICES + ('sabnzbd', 'seerr')
    excluded = tuple(name for name in NETWORKS
                     if name not in preserved_services + (target,))
    before = service_stop_states(stack, excluded)
    preserved_before = service_snapshots(stack, preserved_services)
    require(all(item is None or isinstance(item[2], str)
                for item in preserved_before.values()),
            'Preserved service start timestamps unavailable')
    running_preserved = tuple(name for name, item in preserved_before.items()
                              if item is not None and item[1])
    service_stop_states(stack, (target,))
    service = model['services'][target]
    require(not service.get('depends_on') and not service.get('network_mode'),
            'Seerr-Plex must have independent application networks and no dependencies')
    directory = stack.root / 'config' / target
    protected(directory, directory=True)
    require(not any(directory.iterdir()),
            'Seerr-Plex first-run onboarding requires empty configuration; preserve existing state')

    def preserved():
        if running_preserved:
            stack.containment(running_preserved)
        require(service_stop_states(stack, excluded) == before
                and service_snapshots(stack, preserved_services) == preserved_before,
                'Unselected service state changed during Seerr-Plex onboarding')

    preserved()
    try:
        stack.compose('up', '--detach', '--no-deps', target, timeout=300)

        def running():
            item = stack.inspect_optional(target)
            return (isinstance(item, dict) and isinstance(item.get('State'), dict)
                    and item['State'].get('Running') is True)

        stack.wait(running, timeout=180)
        stack.containment((target,))
        preserved()
    except BaseException:
        try:
            stopped = stack.compose('stop', '--timeout', '30', target, checked=False)
            service_stop_states(stack, (target,))
            require(stopped.returncode == 0, 'Seerr-Plex onboarding cleanup failed')
            preserved()
        except BaseException:
            raise GateError('Seerr-Plex onboarding failed; inspect local service state before continuing') from None
        raise
    print(json.dumps({'services': {target: 'running_for_owner_onboarding'},
                      'other_services': 'unchanged',
                      'plex_connection': 'owner_setup_required',
                      'arr_connections': 'not_configured',
                      'request_approval_policy': 'owner_setup_required',
                      'downloads': 'not_requested',
                      'application_authentication': 'owner_setup_required',
                      'production_readiness': 'not_verified'}))
    print('Seerr-Plex first-run UI started; finish owner sign-in and connections locally; downloads and readiness remain unverified.')


def arr_running(stack):
    for name in ARR_SERVICES:
        item = stack.inspect_optional(name)
        if item is None or not isinstance(item.get('State'), dict) or item['State'].get('Running') is not True:
            return False
    return True


def start_arr_onboarding(stack):
    """First-run UIs only. Empty state prevents restored jobs/providers from starting."""
    model = stack.config()
    validate_storage(stack.root, int(stack.env['MINIMUM_FREE_GIB']))
    excluded = tuple(name for name in NETWORKS if name not in ARR_SERVICES + STREAMER_SERVICES)
    before = service_stop_states(stack, excluded)
    streamers_before = streamer_snapshots(stack)
    service_stop_states(stack, ARR_SERVICES)
    for name in ARR_SERVICES:
        service = model['services'][name]
        require(not service.get('network_mode'), f'{name}: independent application network required')
        directory = stack.root / 'config' / name
        protected(directory, directory=True)
        require(not any(directory.iterdir()),
                f'{name}: first-run onboarding requires empty configuration; preserve existing state')
    try:
        stack.compose('up', '--detach', '--no-deps', *ARR_SERVICES, timeout=300)
        stack.wait(lambda: arr_running(stack), timeout=180)
        stack.containment(ARR_SERVICES)
        require(service_stop_states(stack, excluded) == before
                and streamer_snapshots(stack) == streamers_before,
                'Unselected service state changed during ARR onboarding')
    except BaseException:
        stopped = stack.compose('stop', '--timeout', '30', *ARR_SERVICES, checked=False)
        try:
            service_stop_states(stack, ARR_SERVICES)
            require(stopped.returncode == 0 and service_stop_states(stack, excluded) == before
                    and streamer_snapshots(stack) == streamers_before,
                    'ARR onboarding cleanup or preserved service state could not be proven')
        except BaseException:
            raise GateError('ARR onboarding failed; inspect local service state before continuing') from None
        raise
    print(json.dumps({'services': {name: 'running_for_owner_onboarding' for name in ARR_SERVICES},
                      'other_services': 'unchanged', 'downloads': 'not_configured',
                      'application_authentication': 'owner_setup_required',
                      'production_readiness': 'not_verified'}))
    print('ARR first-run UIs started; finish owner authentication locally before configuration.')


def configure_arr(stack):
    stack.config()
    validate_storage(stack.root, int(stack.env['MINIMUM_FREE_GIB']))
    excluded = tuple(name for name in NETWORKS if name not in ARR_SERVICES + STREAMER_SERVICES)
    before = service_stop_states(stack, excluded)
    streamers_before = streamer_snapshots(stack)
    def preserved():
        try:
            stack.containment(ARR_SERVICES)
            require(service_stop_states(stack, excluded) == before
                    and streamer_snapshots(stack) == streamers_before,
                    'Unselected service state changed during ARR configuration')
        except BaseException:
            stack.compose('stop', '--timeout', '30', *ARR_SERVICES, checked=False)
            service_stop_states(stack, ARR_SERVICES)
            raise GateError('ARR containment/preserved-state check failed; ARR stopped, inspect locally') from None

    preserved()
    try:
        for name in ARR_SERVICES:
            directory = stack.root / 'config' / name
            protected(directory, directory=True)
            path = directory / 'config.xml'
            no_symlinks(path)
            descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
            try:
                info = os.fstat(descriptor)
                require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                        and info.st_uid in {0, primary_identity()[0]}
                        and stat.S_IMODE(info.st_mode) in {0o600, 0o644},
                        f'{name}: unsafe generated configuration file')
                os.fchmod(descriptor, 0o600)
            finally:
                os.close(descriptor)
        evidence = arr_bootstrap(stack, Api, protected, atomic_write)
    except BaseException:
        # The API bootstrap admits only empty queues/libraries and no providers
        # or clients. Preserve its safe UI state for a local authentication retry.
        preserved()
        raise
    preserved()
    print(json.dumps(evidence))
    print('ARR core configuration saved and read back; providers, downloads and readiness remain pending.')


def _stop_failed_start_service(stack, name):
    """Attempt stop and strict proof independently; never mask other cleanup."""
    failed = False
    try:
        result = stack.compose('stop', '--timeout', '30', name, checked=False)
        require(result.returncode == 0, 'Startup cleanup stop failed')
    except BaseException:
        failed = True
    try:
        service_stop_states(stack, (name,))
    except BaseException:
        failed = True
    return not failed


def cleanup_failed_application_start(stack):
    """Quiesce work; retain other services only with fresh containment proof."""
    failed = False
    try:
        stack.stop_qbit()
    except BaseException:
        failed = True
    # stop_qbit's inherited truthiness check is not sufficient for unknown state.
    try:
        service_stop_states(stack, ('qbittorrent',))
    except BaseException:
        failed = True
    for name in STARTUP_WORK_SERVICES:
        if not _stop_failed_start_service(stack, name):
            failed = True
    for name in STARTUP_RETAINED_SERVICES:
        try:
            item = stack.inspect_optional(name)
            if item is None:
                service_stop_states(stack, (name,))
                continue
            state = item.get('State')
            if not isinstance(state, dict) or type(state.get('Running')) is not bool:
                raise GateError('Startup retained service state unknown')
            if state['Running'] is False:
                service_stop_states(stack, (name,))
            else:
                stack.containment((name,))
        except BaseException:
            # Uncontained or unknown retained services cannot be preserved.
            if not _stop_failed_start_service(stack, name):
                failed = True
    if failed:
        raise GateError('CRITICAL: startup cleanup failed or service shutdown could not be proven; inspect locally through trusted administration') from None


def start(stack):
    applications_attempted = False
    try:
        stack.config()
        validate_storage(stack.root, int(stack.env['MINIMUM_FREE_GIB']))
        validate_secrets(stack.root)
        sab_offline_preflight(stack.root, int(stack.env['MINIMUM_FREE_GIB']), protected)
        intel_gpu.encoding_check(stack.root, 'jellyfin' in stack.intel_services,
                                 protected, allow_empty=True, device=stack.render_node())
        protected(stack.root / 'config/qbittorrent/qBittorrent/qBittorrent.conf')
        stack.stop_qbit()
        offline_harden(stack.root)
        # Reload credentials in Gluetun; qBittorrent is recreated against the new namespace.
        stack.compose('up', '--detach', '--force-recreate', 'gluetun')
        stack.wait(stack.healthy, timeout=240)
        stack.compose('up', '--detach', '--force-recreate', 'qbittorrent')
        stack.wait(lambda: Qbit(stack.root).prefs() is not None, timeout=90)
        qbit = Qbit(stack.root)
        qbit.harden()
        storage_guard(stack, qbit)
        payload = privacy_gate(stack, qbit)
        # Mark before the request: a timeout can follow partial application startup.
        applications_attempted = True
        stack.compose('up', '--detach', *[n for n in enabled_services(stack, NETWORKS)
                                          if n not in {'gluetun', 'qbittorrent'}])
        stack.containment()
        application_evidence = app_policy(stack)
        storage_guard(stack, qbit, recover=True)
        print(json.dumps(payload))
        print(json.dumps(application_evidence))
        print('PRIVACY GATE PASSED; local application policies verified; production acceptance remains separate')
    except BaseException:
        if applications_attempted:
            cleanup_failed_application_start(stack)
        else:
            stack.stop_qbit()
        raise


def archive_members(root):
    """Only configuration, secrets and non-secret stack settings; never media/cache."""
    paths = [root / 'stack.env']
    for directory in ('config', 'secrets'):
        base = root / directory
        for path in [base, *base.rglob('*')]:
            no_symlinks(path)
            mode = path.lstat().st_mode
            # The qBittorrent IPC socket is ephemeral even on a stopped stack.
            if path.name == 'ipc-socket' and stat.S_ISSOCK(mode):
                continue
            require(stat.S_ISREG(mode) or stat.S_ISDIR(mode),
                    'Backup encountered unsupported special file; nothing archived')
            paths.append(path)
    return paths


def backup(stack, recipient):
    require(re.fullmatch(r'age1[0-9a-z]{58}', recipient) is not None,
            'Use a native age recipient; keep its private identity in separate protected recovery storage')
    stack.config()
    stack.stopped()
    validate_storage(stack.root, int(stack.env['MINIMUM_FREE_GIB']), require_free=False)
    target = stack.root / 'backups' / ('config-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S') + '-' + secrets.token_hex(4) + '.tar.age')
    paths = archive_members(stack.root)
    required_bytes = sum(p.stat().st_size for p in paths if p.is_file())
    require(required_bytes * 2 + 1024 ** 3 < shutil.disk_usage(stack.root).free,
            'Insufficient capacity for private backup staging and encrypted output')
    # Plaintext only in a mode-0700 runtime staging dir on internal NVMe, removed on exit.
    with tempfile.TemporaryDirectory(prefix='.backup-', dir=stack.root / 'state') as tmp:
        raw = Path(tmp) / 'config.tar'
        with tarfile.open(raw, 'w') as tar:
            for path in paths:
                tar.add(path, arcname=str(path.relative_to(stack.root)), recursive=False)
        os.chmod(raw, 0o600)
        out = Path(tmp) / 'config.tar.age'
        command(['age', '--recipient', recipient, '--output', str(out), str(raw)], timeout=300)
        require(out.is_file() and out.stat().st_size > 0, 'Encrypted backup output missing')
        os.chmod(out, 0o600)
        stack.stopped()
        os.replace(out, target)
    with target.open('rb') as source:
        digest = hashlib.file_digest(source, 'sha256').hexdigest()
    atomic_write(target.with_suffix(target.suffix + '.sha256'), digest + '\n')
    print(str(target))
    print('Encrypted stopped-stack configuration backup created; restore remains unproven until restore-check passes.')


def validate_archive(tar, max_bytes):
    members = tar.getmembers()
    require(0 < len(members) <= 200000, 'Archive member count invalid')
    names, total = set(), 0
    for member in members:
        path = PurePosixPath(member.name)
        require(not path.is_absolute() and '..' not in path.parts
                and member.name not in names and member.name == str(path)
                and (member.isdir() or member.isfile()),
                'Archive has unsafe links, devices, duplicates or traversal')
        require(path.parts and (path.parts[0] in {'config', 'secrets'}
                or member.name == 'stack.env'), 'Archive scope includes forbidden data')
        names.add(member.name)
        total += member.size
    require(total <= max_bytes, 'Archive exceeds bounded restore capacity')
    require({'config', 'secrets', 'stack.env'} <= names, 'Archive missing required recovery classes')
    return members


def decrypt_archive(stack, archive, identity, tmp, initial_empty_secrets=False):
    archive, identity = Path(archive).resolve(), Path(identity).absolute()
    protected(archive)
    protected(identity)
    digest_path = archive.with_suffix(archive.suffix + '.sha256')
    protected(digest_path)
    with archive.open('rb') as source:
        digest = hashlib.file_digest(source, 'sha256').hexdigest()
    require(digest_path.read_text().strip() == digest, 'Encrypted backup checksum mismatch')
    raw = Path(tmp) / 'restore.tar'
    # File limit bounds decrypted bytes even for malicious/untrusted compressed inputs.
    free = shutil.disk_usage(stack.root).free
    limit = min(32 * 1024 ** 3, max(0, free - 1024 ** 3) // 2)
    require(limit > 0, 'Insufficient temporary restore capacity')
    import resource
    def limit_output():
        resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))
    try:
        result = subprocess.run(['age', '--decrypt', '--identity', str(identity),
                                 '--output', str(raw), str(archive)], stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, timeout=300, preexec_fn=limit_output)
    except (OSError, subprocess.TimeoutExpired):
        raise GateError('age decrypt unavailable or timed out') from None
    require(result.returncode == 0, 'Backup decryption/authentication failed')
    os.chmod(raw, 0o600)
    with tarfile.open(raw, 'r:') as tar:
        members = validate_archive(tar, limit)
        destination = Path(tmp) / 'recovered'
        destination.mkdir(mode=0o700)
        # Python's data filter is a second boundary; validated archives contain no links.
        tar.extractall(destination, members=members, filter='data')
    for path in [destination, *destination.rglob('*')]:
        path.chmod(0o700 if path.is_dir() else 0o600)
        if os.geteuid() == 0 and (path == destination / 'config' or destination / 'config' in path.parents
                                  or path == destination / 'secrets/homepage'
                                  or destination / 'secrets/homepage' in path.parents):
            os.chown(path, *primary_identity())
    load_env(destination / 'stack.env')
    if initial_empty_secrets:
        validate_initial_empty_secret_state(destination)
    else:
        validate_secrets(destination)
    return destination


def restore(stack, archive, identity, check_only=True, initial_empty_secrets=False):
    require(not initial_empty_secrets or check_only,
            'Initial empty-secret validation is available only in read-only restore-check mode')
    stack.config()
    stack.stopped()
    validate_storage(stack.root, int(stack.env['MINIMUM_FREE_GIB']), require_free=False)
    with tempfile.TemporaryDirectory(prefix='.restore-', dir=stack.root / 'state') as tmp:
        destination = decrypt_archive(stack, archive, identity, tmp,
                                      initial_empty_secrets=initial_empty_secrets)
        if check_only:
            if initial_empty_secrets:
                print('INITIAL RESTORE CHECK PASSED: encrypted archive authenticated, bounded and extracted privately; only the exact empty initial-secret layout was found. Services remain stopped; application database restore is unverified.')
            else:
                print('RESTORE CHECK PASSED: encrypted archive authenticated, bounded and extracted privately; services remain stopped.')
            return
        saved = stack.root / ('before-restore-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S') + '-' + secrets.token_hex(4))
        saved.mkdir(mode=0o700)
        moved, installed = [], []
        try:
            for name in ('config', 'secrets', 'stack.env'):
                (stack.root / name).rename(saved / name)
                moved.append(name)
                (destination / name).rename(stack.root / name)
                installed.append(name)
        except BaseException:
            # Retain both copies if rollback encounters a second fault; never delete history.
            for name in reversed(installed):
                (stack.root / name).rename(destination / name)
            for name in reversed(moved):
                (saved / name).rename(stack.root / name)
            raise
        print('Configuration restored; protected prior state retained at ' + str(saved))
        print('Services remain stopped. Review settings and use normal start; no readiness has been asserted.')


@contextlib.contextmanager
def operation_lock(root):
    path = root / 'state/operation.lock'
    no_symlinks(path)
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        require(not os.fstat(fd).st_mode & 0o077, 'Operation lock permissions invalid')
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise GateError('Another stack operation is running') from None
        yield
    finally:
        os.close(fd)


def cli(argv=None):
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='operation', required=True)
    for name in ('init', 'validate-config', 'storage', 'setup-control-auth', 'streamers', 'arr-onboard', 'arr-configure', 'sab-onboard', 'seerr-plex-onboard', 'start', 'stop',
                 'harden', 'privacy', 'readiness', 'storage-guard', 'jellyfin-configure', 'jellyfin-intel-test'):
        sub.add_parser(name)
    inventory = sub.add_parser('inspect-intel')
    inventory.add_argument('--pci', default='0000:00:02.0')
    logs = sub.add_parser('logs')
    logs.add_argument('service', choices=tuple(NETWORKS))
    cred = sub.add_parser('save-credential')
    cred.add_argument('--initialize-qbittorrent', action='store_true')
    monitoring = sub.add_parser('save-monitoring-secret')
    monitoring.add_argument('name', choices=('qbittorrent-username', 'qbittorrent-password',
                                           'sabnzbd-api-key', 'radarr-api-key', 'sonarr-api-key'))
    wg = sub.add_parser('import-wireguard')
    wg.add_argument('source')
    backup_parser = sub.add_parser('backup')
    backup_parser.add_argument('--recipient', required=True)
    for name in ('restore-check', 'restore-check-initial', 'restore'):
        restore_parser = sub.add_parser(name)
        restore_parser.add_argument('archive')
        restore_parser.add_argument('--identity', required=True)
    args = parser.parse_args(argv)
    if args.operation == 'inspect-intel':
        print(json.dumps({'host_render_identity': intel_gpu.inspect_device(args.pci),
                          'container_transcoding': 'not_verified', 'configuration_changed': False}))
        return 0
    if args.operation == 'init':
        init_runtime()
        return 0
    stack = Stack()
    with operation_lock(stack.root):
        if args.operation == 'validate-config':
            stack.config()
            print('Effective Compose security structure validated; live privacy/readiness has not been tested.')
        elif args.operation == 'storage':
            validate_storage(stack.root, int(stack.env['MINIMUM_FREE_GIB']))
            print(f'Internal NVMe storage and {stack.env["MINIMUM_FREE_GIB"]} GiB reserve verified.')
        elif args.operation == 'jellyfin-configure':
            intel_gpu.configure(stack, protected, atomic_write)
            print('Jellyfin offline encoding/cache policy saved; service remains stopped, live transcoding unverified.')
        elif args.operation == 'jellyfin-intel-test':
            print(json.dumps(intel_gpu.acceptance(stack, protected)))
        elif args.operation == 'setup-control-auth':
            setup_auth(stack)
        elif args.operation == 'save-credential':
            save_credential(stack, args.initialize_qbittorrent)
        elif args.operation == 'save-monitoring-secret':
            save_monitoring_secret(stack, args.name)
        elif args.operation == 'import-wireguard':
            raw = read_wireguard(Path(args.source).absolute())
            dest = stack.root / 'config/gluetun/wireguard/wg0.conf'
            require(not dest.exists(), 'WireGuard profile exists; preserve it and review rotation explicitly')
            atomic_write(dest, raw)
            print('Dedicated IPv4 WireGuard profile imported privately; no services started.')
        elif args.operation == 'streamers':
            start_streamers(stack)
        elif args.operation == 'arr-onboard':
            start_arr_onboarding(stack)
        elif args.operation == 'arr-configure':
            configure_arr(stack)
        elif args.operation == 'sab-onboard':
            start_sab_onboarding(stack)
        elif args.operation == 'seerr-plex-onboard':
            start_seerr_plex_onboarding(stack)
        elif args.operation == 'start':
            start(stack)
        elif args.operation == 'stop':
            stack.compose('stop', '--timeout', '30')
            stack.stopped()
            print('Managed services stopped; configuration and all volumes retained.')
        elif args.operation == 'logs':
            print('Local diagnostic logs may contain temporary passwords; do not publish their output.', file=sys.stderr)
            result = stack.compose('logs', '--tail', '100', args.service)
            sys.stdout.buffer.write(result.stdout)
        elif args.operation in {'harden', 'privacy', 'readiness', 'storage-guard'}:
            try:
                stack.config()
                validate_secrets(stack.root)
                qbit = Qbit(stack.root)
                if args.operation == 'harden':
                    qbit.harden()
                    print('qBittorrent policy enforced and read back; live privacy remains unverified.')
                elif args.operation == 'storage-guard':
                    # Recovery only belongs after a fresh full privacy/application gate.
                    storage_guard(stack, qbit)
                    print('Storage admission checked; no automatic queue recovery performed.')
                else:
                    payload = privacy_gate(stack, qbit)
                    if args.operation == 'readiness':
                        validate_storage(stack.root, int(stack.env['MINIMUM_FREE_GIB']))
                        stack.containment()
                        payload['applications'] = app_policy(stack)
                    print(json.dumps(payload))
            except BaseException:
                stack.stop_qbit()
                raise
        elif args.operation == 'backup':
            backup(stack, args.recipient)
        elif args.operation in {'restore-check', 'restore'}:
            restore(stack, args.archive, args.identity, check_only=args.operation == 'restore-check')
        elif args.operation == 'restore-check-initial':
            restore(stack, args.archive, args.identity, check_only=True,
                    initial_empty_secrets=True)
    return 0


def interrupt(signum, frame):
    raise GateError('Operation interrupted; privacy cleanup requested')


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGINT, interrupt)
    try:
        sys.exit(cli())
    except (GateError, OSError, ValueError, configparser.Error, tarfile.TarError, KeyError, TypeError):
        # Never print exception representations from external parsers/API/command input.
        error = sys.exc_info()[1]
        print(str(error) if isinstance(error, GateError) else 'Operation failed safely; inspect local configuration/permissions.', file=sys.stderr)
        sys.exit(1)
