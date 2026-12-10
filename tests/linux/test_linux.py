"""Deterministic negative checks; no Docker daemon, VPN, media, or /srv writes."""
# pyright: reportMissingImports=false
import copy
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch, Mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / 'scripts/linux'))
import media_server as native
import policy
from apps import validate_arr, quality_resolutions, sab_size, sab_offline_preflight
from policy import (GateError, MOUNTS, QBIT_POLICY, PRIVACY_CHECKS, GUARD_TAG, MEMORY_MIB, CPU_MAX,
                    policy_drift, storage_transition, validate_compose)


def effective_compose():
    binary = os.environ.get('MEDIA_SERVER_COMPOSE_BINARY')
    args = [binary] if binary else ['docker', 'compose']
    result = subprocess.run(args + ['--env-file', str(REPO / '.env.linux.example'),
                            '-f', str(REPO / 'docker-compose.yml'),
                            '-f', str(REPO / 'compose.linux.yaml'), 'config', '--format', 'json'],
                            env={k: v for k, v in os.environ.items() if k in {'PATH', 'LANG'}},
                            capture_output=True, timeout=30)
    if result.returncode:
        raise RuntimeError('Actual Compose render failed')
    return json.loads(result.stdout)


class ComposeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = effective_compose()

    def test_official_compose_effective_policy(self):
        validate_compose(self.model)

    def test_private_qbit_umask_required(self):
        for value in (None, '022', '0777'):
            model=copy.deepcopy(self.model)
            if value is None:model['services']['qbittorrent']['environment'].pop('UMASK')
            else:model['services']['qbittorrent']['environment']['UMASK']=value
            with self.subTest(value=value),self.assertRaises(GateError):validate_compose(model)

    def test_omitted_false_json_requires_explicit_source_and_present_bind(self):
        model = copy.deepcopy(self.model)
        for service in model['services'].values():
            for mount in service['volumes']:
                if mount.get('type') == 'bind':
                    mount['bind'].pop('create_host_path', None)
        validate_compose(model)
        # A valid rendered model cannot hide an unsafe/implicit overlay source.
        overlay = copy.deepcopy(policy.linux_mount_overlay())
        overlay['services']['bindery']['volumes'][0]['bind'].pop('create_host_path')
        with patch.object(policy, 'linux_mount_overlay', return_value=overlay), self.assertRaises(GateError):
            validate_compose(model)
        for binding in (None, {'create_host_path': True}, {'create_host_path': None},
                        {'create_host_path': 'false'}, {'create_host_path': 0},
                        {'propagation': 'rshared'}):
            altered = copy.deepcopy(model)
            altered['services']['bindery']['volumes'][0]['bind'] = binding
            with self.subTest(binding=binding), self.assertRaises(GateError):
                validate_compose(altered)

    def test_overlay_mount_boundaries_and_strict_false_values(self):
        baseline = policy.linux_mount_overlay()
        edits = [lambda v: v['bind'].update(create_host_path=True),
                 lambda v: v['bind'].update(create_host_path=None),
                 lambda v: v['bind'].update(create_host_path='false'),
                 lambda v: v['bind'].update(create_host_path=0),
                 lambda v: v.update(read_only=0),
                 lambda v: v.update(type='volume'),
                 lambda v: v.update(source='${MEDIA_SERVER_ROOT}/data'),
                 lambda v: v.update(target='/unexpected'),
                 lambda v: v['bind'].update(propagation='rshared')]
        for number, edit in enumerate(edits):
            overlay = copy.deepcopy(baseline)
            edit(overlay['services']['bindery']['volumes'][0])
            with self.subTest(regression=number), self.assertRaises(GateError):
                policy.validate_mount_overlay(overlay)

    def test_reject_security_regressions(self):
        edits = [
            lambda m: m['services']['qbittorrent'].update(network_mode='bridge'),
            lambda m: m['services']['qbittorrent'].update(networks={'download_control': {}}),
            lambda m: m['services']['gluetun']['environment'].update(FIREWALL_OUTBOUND_SUBNETS='192.168.0.0/16'),
            lambda m: m['services']['gluetun']['environment'].update(FIREWALL='off'),
            lambda m: m['services']['gluetun']['ports'].append({'target': 8000, 'published': '8000', 'host_ip': '127.0.0.1'}),
            lambda m: m['services']['plex']['ports'][0].update(host_ip='0.0.0.0'),
            lambda m: m['services']['jellyfin']['volumes'][1].update(read_only=False),
            lambda m: m['services']['uptime-kuma']['volumes'].append({'type': 'bind', 'source': '/var/run/docker.sock', 'target': '/var/run/docker.sock'}),
            lambda m: m['services']['seerr'].update(restart='unless-stopped'),
            lambda m: m['services']['bindery']['networks'].update(arr_control={}),
            lambda m: m['services']['qbittorrent'].update(image='lscr.io/linuxserver/qbittorrent:latest'),
            lambda m: m['services']['sabnzbd']['volumes'][0]['bind'].update(create_host_path=True),
            lambda m: m['services']['prowlarr'].update(privileged=True),
            lambda m: m['services']['gluetun']['environment'].update(DNS_UPSTREAM_RESOLVER_TYPE='plain'),
            lambda m: m['services']['qbittorrent'].update(mem_limit=str(1024 ** 4)),
            lambda m: m['services']['qbittorrent'].update(memswap_limit='-1'),
            lambda m: m['services']['jellyfin'].update(cpus=1000),
            lambda m: m['services']['gluetun']['environment'].update(DNS_KEEP_NAMESERVER='on'),
            lambda m: m['services']['gluetun']['environment'].update(DNS_ADDRESS='10.0.0.53'),
            lambda m: m['services']['gluetun']['environment'].update(DNS_PLAINTEXT_ADDRESS='10.0.0.53'),
            lambda m: m['services']['gluetun']['environment'].update(DOT='off'),
        ]
        for number, edit in enumerate(edits):
            with self.subTest(regression=number):
                model = copy.deepcopy(self.model)
                edit(model)
                with self.assertRaises(GateError):
                    validate_compose(model)

    def test_live_dns_lan_bypass_ipv6_and_memory_drift_rejected(self):
        stack = native.Stack.__new__(native.Stack)
        stack.model = self.model
        objects = {}
        for name in ('gluetun', 'qbittorrent'):
            service = self.model['services'][name]
            objects[name] = {'Config': {'Image': service['image'], 'Env':
                            [k + '=' + str(v) for k, v in service['environment'].items()]},
                             'HostConfig': {'RestartPolicy': {'Name': 'no'},
                                            'CapAdd': ['NET_ADMIN'] if name == 'gluetun' else [],
                                            'Sysctls': service.get('sysctls', {}),
                                            'Memory': MEMORY_MIB[name] * 1024 ** 2,
                                            'MemorySwap': MEMORY_MIB[name] * 1024 ** 2,
                                            'PidsLimit': 512, 'NanoCpus': CPU_MAX[name] * 10 ** 9}}
        stack.inspect_optional = lambda name: objects[name]
        stack.vpn_contract()
        objects['gluetun']['HostConfig']['CapAdd'] = ['CAP_NET_ADMIN']
        stack.vpn_contract()
        baseline = copy.deepcopy(objects)
        edits = [lambda o: o['gluetun']['HostConfig'].update(CapAdd=['CAP_NET_ADMIN', 'CAP_SYS_ADMIN']),
                 lambda o: o['qbittorrent']['Config']['Env'].append('UMASK=022'),
                 lambda o: o['qbittorrent']['Config'].update(Env=[e for e in o['qbittorrent']['Config']['Env'] if not e.startswith('UMASK=')]),
                 lambda o: o['gluetun']['Config']['Env'].append('FIREWALL_OUTBOUND_SUBNETS=192.168.0.0/16'),
                 lambda o: o['gluetun']['Config']['Env'].append('DNS_UPSTREAM_RESOLVER_TYPE=plain'),
                 lambda o: o['gluetun']['HostConfig']['Sysctls'].update({'net.ipv6.conf.all.disable_ipv6': '0'}),
                 lambda o: o['qbittorrent']['HostConfig'].update(Memory=1024 ** 4),
                 lambda o: o['gluetun']['Config']['Env'].append('DNS_KEEP_NAMESERVER=on'),
                 lambda o: o['gluetun']['Config']['Env'].append('DNS_ADDRESS=10.0.0.53'),
                 lambda o: o['gluetun']['Config']['Env'].append('FIREWALL_ENABLED_DISABLING_IT_SHOOTS_YOU_IN_YOUR_FOOT=off'),
                 lambda o: o['gluetun']['Config']['Env'].insert(0, 'DNS_KEEP_NAMESERVER=on'),
                 lambda o: o['gluetun']['Config']['Env'].append('MALFORMED_WITHOUT_EQUALS')]
        for number, edit in enumerate(edits):
            objects = copy.deepcopy(baseline)
            edit(objects)
            with self.subTest(regression=number), self.assertRaises(GateError):
                stack.vpn_contract()

    def test_streamer_startup_has_no_dependencies_and_bounded_plex_tmpfs(self):
        plex = self.model['services']['plex']
        tmpfs = [mount for mount in plex['volumes'] if mount.get('target') == '/transcode']
        self.assertEqual(tmpfs, [{'type': 'tmpfs', 'target': '/transcode',
                                  'tmpfs': {'size': '536870912', 'mode': 1023}}])
        self.assertFalse(plex.get('depends_on'))
        self.assertFalse(self.model['services']['jellyfin'].get('depends_on'))
        edits = (
            lambda m: next(v for v in m['services']['plex']['volumes']
                           if v.get('target') == '/transcode')['tmpfs'].update(size='1073741824'),
            lambda m: next(v for v in m['services']['plex']['volumes']
                           if v.get('target') == '/transcode')['tmpfs'].update(mode=511),
            lambda m: m['services']['plex'].update(depends_on={'gluetun': {}}),
            lambda m: m['services']['jellyfin'].update(depends_on={'qbittorrent': {}}),
        )
        for number, edit in enumerate(edits):
            altered = copy.deepcopy(self.model)
            edit(altered)
            with self.subTest(regression=number), self.assertRaises(GateError):
                validate_compose(altered)

    def test_jellyfin_transcode_tmpfs_rejects_root_owner_even_when_rendered_consistently(self):
        for field in ('PUID', 'PGID'):
            altered = copy.deepcopy(self.model)
            environment = altered['services']['jellyfin']['environment']
            environment[field] = '0'
            cache = (f"/transcode:rw,noexec,nosuid,nodev,size=536870912,mode=0700,"
                     f"uid={environment['PUID']},gid={environment['PGID']}")
            altered['services']['jellyfin']['tmpfs'] = [cache]
            with self.subTest(field=field), self.assertRaises(GateError):
                validate_compose(altered)


class StreamerStartupTests(unittest.TestCase):
    def stack(self, states):
        model = {'services': {'plex': {}, 'jellyfin': {}}}
        return SimpleNamespace(
            root=Path('/srv/media-server'), env={'MINIMUM_FREE_GIB': '200'},
            intel_services=set(), model=model, config=Mock(return_value=model),
            render_node=Mock(return_value='/dev/dri/renderD128'),
            compose=Mock(return_value=SimpleNamespace(returncode=0)),
            inspect_optional=Mock(side_effect=lambda name: states.get(name)),
            wait=Mock(side_effect=lambda test, timeout=120: self.assertTrue(test())),
            containment=Mock())

    def run_start(self, stack):
        with redirect_stdout(io.StringIO()), patch.object(native, 'validate_storage'), \
             patch.object(native.intel_gpu, 'encoding_check'):
            native.start_streamers(stack)

    def test_absent_and_stopped_states_are_distinguished_and_unknown_rejected(self):
        stack = self.stack({'gluetun': None, 'qbittorrent': {'State': {'Running': False}}})
        self.assertEqual(native.service_stop_states(stack, ('gluetun', 'qbittorrent')),
                         {'gluetun': 'absent', 'qbittorrent': 'stopped'})
        for state in ({}, {'Running': None}, {'Running': 0}, {'Running': True}):
            with self.subTest(state=state), self.assertRaises(GateError):
                native.service_stop_states(self.stack({'qbittorrent': {'State': state}}), ('qbittorrent',))

    def test_only_plex_and_jellyfin_start_and_download_state_is_rechecked(self):
        states = {'gluetun': None, 'qbittorrent': {'State': {'Running': False}},
                  'plex': {'State': {'Running': True}}, 'jellyfin': {'State': {'Running': True}}}
        stack = self.stack(states)
        self.run_start(stack)
        up = next(c for c in stack.compose.call_args_list if c.args[0] == 'up')
        self.assertEqual(up.args, ('up', '--detach', '--no-deps', 'plex', 'jellyfin'))
        self.assertEqual(up.kwargs, {'timeout': 300})
        stack.containment.assert_called_once_with(('plex', 'jellyfin'))

    def test_running_or_unknown_downloader_blocks_before_any_start(self):
        states = {'gluetun': {'State': {'Running': True}}, 'qbittorrent': None,
                  'plex': {'State': {'Running': True}}, 'jellyfin': {'State': {'Running': True}}}
        stack = self.stack(states)
        with patch.object(native, 'validate_storage'), patch.object(native.intel_gpu, 'encoding_check'), \
             self.assertRaises(GateError):
            native.start_streamers(stack)
        stack.compose.assert_not_called()
        stack.inspect_optional.side_effect = lambda name: {'State': {}} if name == 'gluetun' else states.get(name)
        with patch.object(native, 'validate_storage'), patch.object(native.intel_gpu, 'encoding_check'), \
             self.assertRaises(GateError):
            native.start_streamers(stack)
        stack.compose.assert_not_called()

    def test_downloader_state_drift_triggers_streamer_cleanup_only(self):
        states = {'gluetun': None, 'plex': {'State': {'Running': True}},
                  'jellyfin': {'State': {'Running': True}}}
        stack = self.stack(states)
        calls = {'qbittorrent': 0}
        def inspect_optional(name):
            if name == 'qbittorrent':
                calls['qbittorrent'] += 1
                return {'State': {'Running': calls['qbittorrent'] >= 2}}
            return states.get(name)
        stack.inspect_optional.side_effect = inspect_optional
        with patch.object(native, 'validate_storage'), patch.object(native.intel_gpu, 'encoding_check'), \
             self.assertRaises(GateError):
            native.start_streamers(stack)
        stop = next(c for c in stack.compose.call_args_list if c.args[0] == 'stop')
        self.assertEqual(stop.args[3:], ('plex', 'jellyfin'))
        self.assertNotIn('qbittorrent', stop.args)

    def test_streamer_timeout_stops_only_streamers_and_rechecks_downloader_state(self):
        states = {'gluetun': None, 'qbittorrent': {'State': {'Running': False}},
                  'plex': {'State': {'Running': False}}, 'jellyfin': {'State': {'Running': False}}}
        stack = self.stack(states)
        def compose(*args, **kwargs):
            if args[0] == 'up':
                states['plex']['State']['Running'] = True
                states['jellyfin']['State']['Running'] = True
            elif args[0] == 'stop':
                states['plex']['State']['Running'] = False
                states['jellyfin']['State']['Running'] = False
            return SimpleNamespace(returncode=0)
        stack.compose.side_effect = compose
        stack.wait.side_effect = GateError('simulated streamer readiness timeout')
        with patch.object(native, 'validate_storage'), patch.object(native.intel_gpu, 'encoding_check'), \
             self.assertRaises(GateError):
            native.start_streamers(stack)
        self.assertEqual([call.args[0] for call in stack.compose.call_args_list], ['up', 'stop'])
        stop = stack.compose.call_args_list[1]
        self.assertEqual(stop.args[3:], ('plex', 'jellyfin'))
        self.assertEqual(states['gluetun'], None)
        self.assertIs(states['qbittorrent']['State']['Running'], False)
        self.assertIs(states['plex']['State']['Running'], False)
        self.assertIs(states['jellyfin']['State']['Running'], False)


class StoppedProofTests(unittest.TestCase):
    def stack(self, gluetun=None):
        states = {name: None for name in policy.NETWORKS}
        states['gluetun'] = gluetun
        stack = native.Stack.__new__(native.Stack)
        stack.inspect_optional = Mock(side_effect=lambda name: states[name])
        return stack

    def test_absent_or_exact_boolean_false_is_proven_stopped(self):
        native.Stack.stopped(self.stack())
        native.Stack.stopped(self.stack({'State': {'Running': False}}))

    def test_missing_unknown_or_truthy_state_never_proves_stopped(self):
        for item in ({}, {'State': {}}, {'State': {'Running': None}},
                     {'State': {'Running': 0}}, {'State': {'Running': 1}},
                     {'State': {'Running': True}},
                     {'State': {'Running': 'false'}}, {'State': None},
                     {'State': []}, [], False, 0, 'false'):
            with self.subTest(item=item), self.assertRaises(GateError):
                native.Stack.stopped(self.stack(item))


class LocalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.root.chmod(0o700)
        self.addCleanup(self.temp.cleanup)
        for rel in {src for mounts in MOUNTS.values() for src, _ in mounts.values()} | {
            'state', 'backups', 'data/downloads/complete', 'data/downloads/incomplete',
            'config/gluetun/wireguard', 'secrets/qbittorrent'}:
            (self.root / rel).mkdir(mode=0o700, parents=True, exist_ok=True)

    def env_file(self, edits=None):
        text = (REPO / '.env.linux.example').read_text().replace('/srv/media-server', str(self.root))
        uid, gid = native.primary_identity()
        text = text.replace('MEDIA_SERVER_UID=1000', f'MEDIA_SERVER_UID={uid}')
        text = text.replace('MEDIA_SERVER_GID=1000', f'MEDIA_SERVER_GID={gid}')
        for old, new in (edits or {}).items():
            text = text.replace(old, new)
        path = self.root / 'stack.env'
        native.atomic_write(path, text)
        return path

    def test_private_env_no_shell_evaluation(self):
        with patch.object(native, 'RUNTIME_ROOT', self.root):
            native.load_env(self.env_file())
            for old, new in [('APP_BIND_IP=127.0.0.1', 'APP_BIND_IP=0.0.0.0'),
                             ('MINIMUM_FREE_GIB=100', 'MINIMUM_FREE_GIB=1'),
                             ('VPN_PORT_FORWARDING=off', 'VPN_PORT_FORWARDING=on'),
                             ('TZ=America/New_York', 'TZ=$(touch /tmp/must-not-exist)'),
                             ('SERVER_COUNTRIES=', 'SERVER_COUNTRIES=\nTZ=UTC')]:
                with self.subTest(setting=old), self.assertRaises(GateError):
                    native.load_env(self.env_file({old: new}))

    def test_disabled_services_optional_and_bounded(self):
        with patch.object(native, 'RUNTIME_ROOT', self.root):
            self.assertEqual(native.load_env(self.env_file())['DISABLED_SERVICES'], '')
            env = native.load_env(self.env_file({'TZ=America/New_York': 'TZ=America/New_York\nDISABLED_SERVICES=plex,seerr-plex'}))
            self.assertEqual(native.disabled_services(env), {'plex', 'seerr-plex'})
            for value in ('jellyfin', 'gluetun', 'plex,plex', 'qbittorrent,plex'):
                with self.subTest(value=value), self.assertRaises(GateError):
                    native.load_env(self.env_file({'TZ=America/New_York': f'TZ=America/New_York\nDISABLED_SERVICES={value}'}))

    def test_disabled_services_skip_plex_application_checks(self):
        import apps
        stack = SimpleNamespace(root=self.root, env={'MINIMUM_FREE_GIB': '100', 'DISABLED_SERVICES': 'plex,seerr-plex'})
        seen = []
        class FakeApi:
            def __init__(self, base, headers=None): self.base = base
            def request(self, path, structured=True, **_):
                seen.append(self.base + path)
                return (200, b'{}')
        with patch.object(apps, 'sab_policy'), patch.object(apps, 'arr_policy'), \
                patch.object(apps, 'plex_policy') as plex:
            result = apps.applications(stack, FakeApi, lambda path: None)
        plex.assert_not_called()
        self.assertEqual(result['plex'], {'local_policy': 'disabled'})
        self.assertEqual(seen, ['http://127.0.0.1:8096/health', 'http://127.0.0.1:5055/api/v1/settings/public'])

    def test_containment_rejects_running_disabled_service(self):
        stack = SimpleNamespace(env={'DISABLED_SERVICES': 'plex'}, model={'services': {}},
                                hardware=lambda: None,
                                inspect_optional=lambda name: {'State': {'Running': True}})
        with self.assertRaisesRegex(GateError, 'plex: disabled service is running'):
            native.Stack.containment(stack)

    def test_group_readable_secret_and_symlink_rejected(self):
        path = self.env_file()
        path.chmod(0o640)
        with self.assertRaises(GateError):
            native.protected(path)
        path.chmod(0o600)
        link = self.root / 'linked.env'
        link.symlink_to(path)
        with self.assertRaises(GateError):
            native.protected(link)

    def test_initial_empty_secret_layout_rejects_extra_dirs_files_and_values(self):
        for rel in ('secrets', 'secrets/gluetun', 'secrets/homepage', 'secrets/qbittorrent'):
            (self.root / rel).mkdir(mode=0o700, parents=True, exist_ok=True)
            (self.root / rel).chmod(0o700)
        for rel in native.INITIAL_EMPTY_SECRET_FILES:
            path = self.root / rel
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            native.atomic_write(path, '')
        native.validate_initial_empty_secret_state(self.root)

        placeholder = self.root / sorted(native.INITIAL_EMPTY_SECRET_FILES)[0]
        native.atomic_write(placeholder, 'unexpected')
        with self.assertRaises(GateError):
            native.validate_initial_empty_secret_state(self.root)
        native.atomic_write(placeholder, '')

        extra_directory = self.root / 'secrets/unexpected'
        extra_directory.mkdir(mode=0o700)
        with self.assertRaises(GateError):
            native.validate_initial_empty_secret_state(self.root)
        extra_directory.rmdir()

        control_secret = self.root / 'secrets/gluetun/control-auth.toml'
        native.atomic_write(control_secret, '')
        with self.assertRaises(GateError):
            native.validate_initial_empty_secret_state(self.root)
        control_secret.unlink()

        wireguard = self.root / 'config/gluetun/wireguard/wg0.conf'
        native.atomic_write(wireguard, 'fixture')
        with self.assertRaises(GateError):
            native.validate_initial_empty_secret_state(self.root)
        wireguard.unlink()

        credential = self.root / 'secrets/qbittorrent/credential.json'
        native.atomic_write(credential, '{}')
        with self.assertRaises(GateError):
            native.validate_initial_empty_secret_state(self.root)

    def test_trusted_root_accepts_user_initialized_runtime_without_docker_group(self):
        path = self.env_file()
        (self.root / 'secrets').chmod(0o700)
        (self.root / 'secrets/qbittorrent').chmod(0o700)
        model = effective_compose()
        for service in model['services'].values():
            for mount in service.get('volumes', []):
                if mount.get('type') == 'bind':
                    mount['source'] = mount['source'].replace('/srv/media-server', str(self.root))
        with patch.object(native, 'RUNTIME_ROOT', self.root), patch.object(native, 'DEFAULT_ENV', path), \
             patch.object(native.os, 'geteuid', return_value=0):
            stack = native.Stack(path)
            with patch.object(stack, 'compose', return_value=SimpleNamespace(stdout=json.dumps(model).encode())):
                stack.config()
            private = self.root / 'secrets/qbittorrent/credential.json'
            native.atomic_write(private, '{}')
            native.protected(private)
            (self.root / 'secrets/qbittorrent').chmod(0o755)
            with self.assertRaises(GateError):
                native.protected(private)

    def test_storage_rejects_usb_even_if_same_filesystem(self):
        result = SimpleNamespace(stdout=json.dumps({'filesystems': [{'source': '/dev/sdb1', 'fstype': 'ext4', 'options': 'rw'}]}).encode())
        with patch.object(native, 'command', return_value=result), self.assertRaises(GateError):
            native.validate_storage(self.root, 200, require_free=False)

    def test_storage_unknown_and_low_space_fail_closed(self):
        result = SimpleNamespace(stdout=json.dumps({'filesystems': [{'source': '/dev/nvme0n1p2', 'fstype': 'ext4', 'options': 'rw'}]}).encode())
        with patch.object(native, 'command', return_value=result), patch.object(native.shutil, 'disk_usage', return_value=SimpleNamespace(free=5 * 1024 ** 3)):
            with self.assertRaises(GateError):
                native.validate_storage(self.root, 200)
        (self.root / 'data/media/tv').rmdir()
        with patch.object(native, 'command', return_value=result), self.assertRaises(GateError):
            native.validate_storage(self.root, 200, require_free=False)

    def test_archive_scope_excludes_media_and_state(self):
        self.env_file()
        native.atomic_write(self.root / 'config/sonarr/settings', 'sensitive-fixture')
        native.atomic_write(self.root / 'data/media/tv/media', 'media-fixture')
        paths = native.archive_members(self.root)
        self.assertIn(self.root / 'config/sonarr/settings', paths)
        self.assertNotIn(self.root / 'data/media/tv/media', paths)

    def test_archive_rejects_config_symlink(self):
        self.env_file()
        (self.root / 'config/sonarr/unsafe').symlink_to('/etc/passwd')
        with self.assertRaises(GateError):
            native.archive_members(self.root)

    def test_operation_lock_serializes_privacy_and_restore(self):
        with native.operation_lock(self.root):
            with self.assertRaises(GateError), native.operation_lock(self.root):
                pass

    def test_start_failure_stops_qbittorrent(self):
        stack = Mock()
        stack.config.side_effect = GateError('bad effective config')
        with self.assertRaises(GateError):
            native.start(stack)
        stack.stop_qbit.assert_called_once()
        stack.compose.assert_not_called()

    def test_offline_binding_preserves_password_and_other_preferences(self):
        directory = self.root / 'config/qbittorrent/qBittorrent'
        directory.mkdir(mode=0o700)
        path = directory / 'qBittorrent.conf'
        native.atomic_write(path, '[Preferences]\nWebUI\\Username=fixture\nWebUI\\Password_PBKDF2=fixture-hash\n[BitTorrent]\nSession\\Interface=eth0\n')
        native.offline_harden(self.root)
        text = path.read_text()
        self.assertIn('Session\\Interface=tun0', text)
        self.assertIn('WebUI\\Password_PBKDF2=fixture-hash', text)

    def test_restored_sab_plaintext_provider_refused_before_start(self):
        path = self.root / 'config/sabnzbd/sabnzbd.ini'
        native.atomic_write(path, '[misc]\ndownload_dir=/data/downloads/incomplete\ncomplete_dir=/data/downloads/complete\ndownload_free=200G\ncomplete_free=200G\n[servers]\n[[example]]\nenable=1\nssl=0\n[categories]\n')
        with self.assertRaises(GateError):
            sab_offline_preflight(self.root, 200, native.protected)

    @unittest.skipUnless(shutil.which('age') and shutil.which('age-keygen'), 'age tools unavailable; encrypted roundtrip not run')
    def test_real_encrypted_backup_restore_and_wrong_key_refusal(self):
        self.env_file()
        (self.root / 'secrets/qbittorrent').chmod(0o700)
        (self.root / 'secrets/gluetun').chmod(0o700)
        (self.root / 'secrets/homepage').chmod(0o700)
        (self.root / 'secrets').chmod(0o700)
        stack = SimpleNamespace(root=self.root, env={'MINIMUM_FREE_GIB': '200'}, config=lambda: None, stopped=lambda: None)
        native.setup_auth(stack)
        synthetic_key = native.base64.b64encode(native.secrets.token_bytes(32)).decode()
        native.atomic_write(self.root / 'config/gluetun/wireguard/wg0.conf',
                            '[Interface]\nPrivateKey=' + synthetic_key + '\nAddress=10.0.0.2/32\n[Peer]\nPublicKey=' + synthetic_key + '\nEndpoint=example.com:51820\nAllowedIPs=0.0.0.0/0\n')
        native.atomic_write(self.root / 'secrets/qbittorrent/credential.json', json.dumps({'username': 'fixture', 'password': 'synthetic-roundtrip-fixture'}))
        native.atomic_write(self.root / 'config/sonarr/database-fixture', 'synthetic-secret-config-fixture')
        identity = self.root / 'state/test-identity'
        native.command(['age-keygen', '--output', str(identity)])
        identity.chmod(0o600)
        recipient = native.command(['age-keygen', '-y', str(identity)]).stdout.decode().strip()
        with patch.object(native, 'validate_storage'), patch.object(native, 'RUNTIME_ROOT', self.root), redirect_stdout(io.StringIO()):
            native.backup(stack, recipient)
            archive = next((self.root / 'backups').glob('*.age'))
            self.assertNotIn(b'synthetic-secret-config-fixture', archive.read_bytes())
            native.restore(stack, archive, identity, check_only=True)
            native.atomic_write(self.root / 'config/sonarr/database-fixture', 'changed')
            native.restore(stack, archive, identity, check_only=False)
            self.assertEqual((self.root / 'config/sonarr/database-fixture').read_text(), 'synthetic-secret-config-fixture')
            self.assertTrue(list(self.root.glob('before-restore-*')))
            wrong_identity = self.root / 'state/wrong-identity'
            native.command(['age-keygen', '--output', str(wrong_identity)])
            wrong_identity.chmod(0o600)
            with self.assertRaises(GateError):
                native.restore(stack, archive, wrong_identity, check_only=True)
            archive.write_bytes(archive.read_bytes()[:-1] + b'x')
            with self.assertRaises(GateError):
                native.restore(stack, archive, identity, check_only=True)

    @unittest.skipUnless(shutil.which('age') and shutil.which('age-keygen'), 'age tools unavailable; encrypted roundtrip not run')
    def test_initial_restore_check_is_narrow_and_preserves_full_credential_gate(self):
        self.env_file()
        app_config = self.root / 'config/jellyfin/initial-config-fixture'
        native.atomic_write(app_config, 'before-restore-check')
        homepage = self.root / 'secrets/homepage'
        homepage.mkdir(mode=0o700, exist_ok=True)
        for rel in native.INITIAL_EMPTY_SECRET_FILES:
            path = self.root / rel
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            native.atomic_write(path, '')
        (self.root / 'config/gluetun/wireguard').mkdir(mode=0o700, parents=True, exist_ok=True)
        stack = SimpleNamespace(root=self.root, env={'MINIMUM_FREE_GIB': '200'},
                                config=lambda: None, stopped=lambda: None)
        identity = self.root / 'state/initial-identity'
        native.command(['age-keygen', '--output', str(identity)])
        identity.chmod(0o600)
        recipient = native.command(['age-keygen', '-y', str(identity)]).stdout.decode().strip()
        with patch.object(native, 'validate_storage'), patch.object(native, 'RUNTIME_ROOT', self.root), \
             redirect_stdout(io.StringIO()):
            native.backup(stack, recipient)
            archive = next((self.root / 'backups').glob('*.age'))
            # The production path remains strict about missing VPN and qB credentials.
            with self.assertRaises((GateError, OSError)):
                native.restore(stack, archive, identity, check_only=True)
            # This explicit mode validates encryption, extraction and only the exact
            # pre-credential secret layout; it cannot install the restored files.
            native.restore(stack, archive, identity, check_only=True, initial_empty_secrets=True)
            with self.assertRaises(GateError):
                native.restore(stack, archive, identity, check_only=False,
                               initial_empty_secrets=True)
            self.assertEqual(app_config.read_text(), 'before-restore-check')
            self.assertFalse(list(self.root.glob('before-restore-*')))
            self.assertFalse((self.root / 'config/gluetun/wireguard/wg0.conf').exists())
            self.assertFalse((self.root / 'secrets/qbittorrent/credential.json').exists())


class TorrentTests(unittest.TestCase):
    def test_policy_rejects_unknown_types_and_missing_preference(self):
        good = dict(QBIT_POLICY)
        self.assertEqual(policy_drift(good), {})
        self.assertIn('upnp', policy_drift({**good, 'upnp': 'false'}))
        good.pop('current_network_interface')
        with self.assertRaises(GateError):
            policy_drift(good)

    def test_storage_transition_preserves_seeding_and_manual_stop(self):
        def item(name, progress, state, tags=''):
            return dict(hash=name, progress=progress, state=state, tags=tags)
        torrents = [item('active', .5, 'downloading'), item('seed', 1, 'uploading', GUARD_TAG),
                    item('manual', .3, 'stoppedDL'), item('guarded', .3, 'stoppedDL', GUARD_TAG)]
        self.assertEqual(storage_transition(torrents), (['active'], ('addTags', 'stop')))
        self.assertEqual(storage_transition(torrents, recovery=True), (['guarded'], ('start', 'removeTags')))


class FakeStack:
    def __init__(self, root):
        self.root = root
        self.model = effective_compose()
        # Policy source roots remain canonical; runtime evidence writes are disposable.
        self.stop_count = 0

    def inspect(self, name):
        return {'State': {'Running': True}}

    def healthy(self):
        return True

    def vpn_contract(self):
        return None

    def execute(self, name, *args, **kwargs):
        payload = b'nameserver 127.0.0.1\n' if len(args) > 1 and args[1] == '/etc/resolv.conf' else b'1' if args[0] == 'cat' else b'net:[12345]'
        return SimpleNamespace(returncode=0, stdout=payload)

    def wait(self, test, timeout=120):
        # Mirrors Stack.wait: GateError and False both mean "not yet", bounded retries.
        for _ in range(5):
            try:
                if test():
                    return
            except GateError:
                pass
        raise GateError('Simulated timeout')

    def stop_qbit(self):
        self.stop_count += 1


class ScenarioPrivacy(native.Privacy):
    def __init__(self, stack, qbit, scenario='pass'):
        super().__init__(stack, qbit)
        self.scenario = scenario
        self.vpn = 'running'
        self.transitions = []

    def curl(self, url, **kwargs):
        return SimpleNamespace(returncode=7 if kwargs.get('ipv6') else 0, stdout=b'')

    def status(self, value=None):
        if value:
            self.transitions.append(value)
            self.vpn = value
            if self.scenario == 'lost_stop_response' and value == 'stopped':
                raise GateError('Response lost after VPN stopped')
            if self.scenario == 'recovery_failure' and value == 'running':
                raise GateError('Recovery failure')
        return self.vpn

    def public_ip(self):
        if self.scenario == 'slow_recovery' and self.transitions[-2:] == ['stopped', 'running']:
            self.slow_lookups = getattr(self, 'slow_lookups', 0) + 1
            if self.slow_lookups <= 2:
                raise GateError('VPN public-IP lookup failed')
        if self.scenario == 'recovery_host_ip' and self.transitions[-2:] == ['stopped', 'running']:
            return native.ipaddress.ip_address('9.9.9.9')
        return native.ipaddress.ip_address('8.8.8.8')

    def tcp(self, ipv6=False):
        if ipv6:
            return False
        return self.vpn == 'running' or self.scenario == 'tcp_leak'

    def dns(self, resolver=None):
        if self.scenario == 'missing_dns_tool':
            raise GateError('Probe unavailable')
        if self.scenario in ('slow_dns', 'dead_dns') and self.vpn == 'running' and not self.transitions:
            self.dns_tries = getattr(self, 'dns_tries', 0) + 1
            if self.scenario == 'dead_dns' or self.dns_tries <= 2:
                return False
        return self.vpn == 'running' or self.scenario == 'dns_leak'


class StorageSourceTests(unittest.TestCase):
    def sysfs(self, removable='0', uuid='CRYPT-LUKS2-abc-root', slaves=('nvme0n1p2',)):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / 'nvme0n1').mkdir()
        (root / 'nvme0n1/removable').write_text(removable + '\n')
        (root / 'dm-0/dm').mkdir(parents=True)
        (root / 'dm-0/dm/uuid').write_text(uuid + '\n')
        (root / 'dm-0/slaves').mkdir()
        for slave in slaves:
            (root / 'dm-0/slaves' / slave).mkdir()
        return root

    def check(self, source, **kwargs):
        with patch.object(native.os.path, 'realpath', return_value='/dev/dm-0'):
            return native.internal_nvme_source(source, self.sysfs(**kwargs))

    def test_accepts_direct_and_luks_internal_nvme(self):
        self.assertTrue(self.check('/dev/nvme0n1p2'))
        self.assertTrue(self.check('/dev/nvme0n1p2[/@]'))
        self.assertTrue(self.check('/dev/mapper/root[/@]'))
        self.assertTrue(self.check('/dev/mapper/root'))

    def test_rejects_usb_lvm_removable_and_multi_device(self):
        self.assertFalse(self.check('/dev/sda1'))
        self.assertFalse(self.check('/dev/mapper/root', uuid='LVM-abc'))
        self.assertFalse(self.check('/dev/mapper/root', slaves=('sda1',)))
        self.assertFalse(self.check('/dev/mapper/root', slaves=('nvme0n1p2', 'nvme0n1p3')))
        self.assertFalse(self.check('/dev/mapper/root', removable='1'))
        self.assertFalse(self.check('/dev/nvme0n1p2', removable='1'))
        self.assertFalse(self.check('//nas/share'))


class PrivacyTests(unittest.TestCase):
    def scenario(self, scenario):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / 'state').mkdir(mode=0o700)
        stack = FakeStack(root)
        qbit = SimpleNamespace(prefs=lambda: dict(QBIT_POLICY))
        runner = ScenarioPrivacy(stack, qbit, scenario)
        with patch.object(native, 'Api') as api, patch.object(native, 'validate_compose'):
            api.return_value.request.return_value = (200, b'9.9.9.9')
            try:
                runner.run()
                passed = True
            except GateError:
                passed = False
        evidence = json.loads((root / 'state/privacy-last-run.json').read_text())
        self.assertEqual(set(t['name'] for t in evidence['tests']), set(PRIVACY_CHECKS))
        self.assertNotIn('9.9.9.9', json.dumps(evidence))
        self.assertNotIn('8.8.8.8', json.dumps(evidence))
        return passed, runner, evidence

    def test_complete_gate(self):
        passed, runner, evidence = self.scenario('pass')
        self.assertTrue(passed and evidence['passed'])
        self.assertEqual(runner.transitions, ['stopped', 'running'])

    def test_tcp_dns_leaks_and_missing_probe_never_pass(self):
        for scenario in ('tcp_leak', 'dns_leak', 'missing_dns_tool', 'recovery_failure'):
            with self.subTest(scenario=scenario):
                passed, runner, evidence = self.scenario(scenario)
                self.assertFalse(passed or evidence['passed'])
                if scenario != 'missing_dns_tool':
                    self.assertEqual(runner.transitions[-1], 'running')
                else:
                    self.assertEqual(runner.transitions, [])

    def test_slow_dns_preflight_is_retried(self):
        passed, runner, evidence = self.scenario('slow_dns')
        self.assertTrue(passed and evidence['passed'])

    def test_dead_dns_preflight_never_passes_or_cuts_vpn(self):
        passed, runner, evidence = self.scenario('dead_dns')
        self.assertFalse(passed or evidence['passed'])
        self.assertFalse(runner.results['DNS_HEALTHY_PREFLIGHT'])

    def test_slow_vpn_recovery_is_retried(self):
        passed, runner, evidence = self.scenario('slow_recovery')
        self.assertTrue(passed and evidence['passed'])
        self.assertEqual(runner.slow_lookups, 3)

    def test_recovery_on_host_ip_never_passes(self):
        passed, runner, evidence = self.scenario('recovery_host_ip')
        self.assertFalse(passed or evidence['passed'])
        self.assertFalse(runner.results['VPN_RECOVERY_SUCCEEDS'])

    def test_response_loss_after_stop_still_restores(self):
        passed, runner, evidence = self.scenario('lost_stop_response')
        self.assertFalse(passed)
        self.assertEqual(runner.transitions, ['stopped', 'running'])
        self.assertTrue(runner.results['VPN_RECOVERY_SUCCEEDS'])

    def test_any_privacy_failure_stops_qbittorrent(self):
        stack = Mock()
        with patch.object(native, 'Privacy') as runner:
            runner.return_value.run.side_effect = GateError('privacy failed')
            with self.assertRaises(GateError):
                native.privacy_gate(stack, Mock())
        stack.stop_qbit.assert_called_once()


class ProbeParsingTests(unittest.TestCase):
    def runner(self, code, output, error=b''):
        stack = SimpleNamespace(execute=Mock(return_value=SimpleNamespace(
            returncode=code, stdout=output, stderr=error)))
        return native.Privacy(stack, None), stack

    def test_tcp_positive_preflight_and_proven_no_connection(self):
        runner, stack = self.runner(0, b'connections=1\nconnect_seconds=0.023410\nremote=1.1.1.1\n')
        self.assertTrue(runner.tcp())
        args = stack.execute.call_args.args
        self.assertEqual(args[:3], ('qbittorrent', 'curl', '--disable'))
        self.assertIn('--write-out', args)
        self.assertIn('/dev/null', args)
        self.assertEqual(args[-1], 'https://1.1.1.1/cdn-cgi/trace')
        for code in (7, 28):
            runner, _ = self.runner(code, b'connections=0\nconnect_seconds=0.000000\nremote=\n')
            self.assertFalse(runner.tcp())

    def test_tcp_post_connect_errors_never_qualify_blocked(self):
        for code in (35, 52, 56, 28):
            for output in (b'connections=1\nconnect_seconds=0.004321\nremote=1.1.1.1\n',
                           b'connections=0\nconnect_seconds=0.004321\nremote=\n',
                           b'connections=0\nconnect_seconds=0.000000\nremote=1.1.1.1\n'):
                runner, _ = self.runner(code, output)
                with self.subTest(code=code, output=output), self.assertRaises(GateError):
                    runner.tcp()
        # Even suspicious zero metadata cannot turn a known post-connect error
        # into a blocked verdict.
        for code in (35, 52, 56):
            runner, _ = self.runner(code, b'connections=0\nconnect_seconds=0.000000\nremote=\n')
            with self.subTest(code=code), self.assertRaises(GateError):
                runner.tcp()

    def test_tcp_missing_unknown_or_malformed_probe_never_qualifies_blocked(self):
        for code, output in [(127, b''), (6, b'connections=0\nconnect_seconds=0.000000\nremote=\n'),
                             (2, b'connections=0\nconnect_seconds=0.000000\nremote=\n'),
                             (28, b'connections=0\nconnect_seconds=NaN\nremote=\n'),
                             (7, b'x' * 257), (7, b'connections=0\nconnect_seconds=0.000000\n')]:
            runner, _ = self.runner(code, output)
            with self.subTest(code=code), self.assertRaises(GateError):
                runner.tcp()

    def test_ipv6_uses_literal_and_rejects_connected_error(self):
        runner, stack = self.runner(7, b'connections=0\nconnect_seconds=0.000000\nremote=\n')
        self.assertFalse(runner.tcp(ipv6=True))
        self.assertIn('-6', stack.execute.call_args.args)
        self.assertEqual(stack.execute.call_args.args[-1], 'https://[2606:4700:4700::1111]/cdn-cgi/trace')
        runner, _ = self.runner(35, b'connections=1\nconnect_seconds=0.004321\nremote=2606:4700:4700::1111\n')
        with self.assertRaises(GateError):
            runner.tcp(ipv6=True)

    def test_dns_success_and_exact_no_response(self):
        runner, stack = self.runner(0, b'Server:\t\t1.1.1.1\nAddress:\t1.1.1.1:53\n\nNon-authoritative answer:\nName:\texample.com\nAddress: 93.184.215.14\n\n')
        self.assertTrue(runner.dns('1.1.1.1'))
        self.assertEqual(stack.execute.call_args.args,
                         ('gluetun', 'busybox', 'nslookup', '-type=A', '-timeout=3', '-retry=1', 'example.com', '1.1.1.1'))
        runner, _ = self.runner(1, b';; connection timed out; no servers could be reached\n\n')
        self.assertFalse(runner.dns('9.9.9.9'))

    def test_exact_pinned_local_send_denial_without_any_response_is_blocked(self):
        timeout=b';; connection timed out; no servers could be reached\n\n'
        for resolver in ('1.1.1.1','9.9.9.9'):
            error=("nslookup: write to '"+resolver+"': Operation not permitted\n").encode()
            runner,_=self.runner(1,timeout,error)
            self.assertFalse(runner.dns(resolver))
        for output,error in [(timeout,b"nslookup: write to '9.9.9.9': Operation not permitted\n"),
                (timeout,b"nslookup: write to '1.1.1.1': Operation not permitted\nextra\n"),
                (b'Server: 1.1.1.1\n'+timeout,b"nslookup: write to '1.1.1.1': Operation not permitted\n")]:
            runner,_=self.runner(1,output,error)
            with self.assertRaises(GateError):runner.dns('1.1.1.1')

    def test_dns_error_response_unknown_and_mixed_timeout_never_blocked(self):
        for code, output, error in [
            (1, b"Server: 1.1.1.1\n** server can't find example.com: NXDOMAIN\n", b''),
            (1, b"Server: 1.1.1.1\n** server can't find example.com: SERVFAIL\n", b''),
            (1, b"** server can't find example.com: REFUSED\n", b''),
            (1, b'Server: 1.1.1.1\n;; connection timed out; no servers could be reached\n', b''),
            (1, b';; connection timed out; no servers could be reached\n', b'nslookup: read error\n'),
            (1, b'', b''), (127, b'', b'not found'),
            (0, b'Server: 1.1.1.1\nAddress: 1.1.1.1:53\n', b'')]:
            runner, _ = self.runner(code, output, error)
            with self.subTest(code=code, response=output), self.assertRaises(GateError):
                runner.dns('1.1.1.1')


class ArchiveTests(unittest.TestCase):
    def archive(self, extra=None):
        raw = io.BytesIO()
        with tarfile.open(fileobj=raw, mode='w') as tar:
            for name in ('config', 'secrets', 'stack.env'):
                member = tarfile.TarInfo(name)
                if name != 'stack.env':
                    member.type = tarfile.DIRTYPE
                tar.addfile(member, io.BytesIO())
            if extra:
                tar.addfile(extra, io.BytesIO(b'x' * extra.size))
        raw.seek(0)
        return tarfile.open(fileobj=raw, mode='r')

    def test_valid_archive(self):
        with self.archive() as tar:
            native.validate_archive(tar, 100)

    def test_traversal_symlink_device_duplicate_media_rejected(self):
        for name, kind in [('../escape', tarfile.REGTYPE), ('/absolute', tarfile.REGTYPE),
                           ('config/link', tarfile.SYMTYPE), ('config/device', tarfile.CHRTYPE),
                           ('stack.env', tarfile.REGTYPE), ('data/media/file', tarfile.REGTYPE)]:
            item = tarfile.TarInfo(name)
            item.type = kind
            item.linkname = '/etc/shadow'
            with self.subTest(name=name), self.archive(item) as tar, self.assertRaises(GateError):
                native.validate_archive(tar, 100)

    def test_oversized_archive_rejected(self):
        item = tarfile.TarInfo('config/huge')
        item.size = 101
        with self.archive(item) as tar, self.assertRaises(GateError):
            native.validate_archive(tar, 100)


class AppPolicyTests(unittest.TestCase):
    def test_nested_quality_resolution(self):
        self.assertEqual(quality_resolutions([{'items': [{'allowed': True, 'quality': {'resolution': 1080}}]}]), [1080])
        self.assertEqual(sab_size('200G'), 200 * 1024 ** 3)
        with self.assertRaises(GateError):
            sab_size('unlimited')

    def test_arr_bad_category_and_bypass_are_blocked(self):
        api = Mock()
        api.request.side_effect = [[{'enableRss': True, 'enableAutomaticSearch': True, 'enableInteractiveSearch': True}],
                                   {'copyUsingHardlinks': True, 'skipFreeSpaceCheckWhenImporting': False, 'minimumFreeSpaceWhenImporting': 100},
                                   {'enableCompletedDownloadHandling': True},
                                   [{'implementation': 'QBittorrent', 'enable': True, 'fields': [{'name': 'movieCategory', 'value': 'wrong'}]}], [], []]
        with self.assertRaises(GateError):
            validate_arr(api, 'radarr', 'radarr', '/data/media/movies')


class QbitSessionCookieTests(unittest.TestCase):
    def test_pinned_new_cookie_and_legacy_cookie_require_login_success(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);path=root/'secrets/qbittorrent';path.mkdir(parents=True)
            (path/'credential.json').write_text(json.dumps({'username':'fixture','password':'fixture-only'}))
            for status,body,cookie,success in [(204,b'', 'QBT_SID_8080',True),
                    (200,b'Ok.','SID',True),(204,b'','QBT_SID_9999',False),
                    (204,b'','unrelated',False),(204,b'',None,False),
                    (200,b'Fails.','QBT_SID_8080',False)]:
                def init(client,*args,**kwargs):
                    client.cookies=[] if cookie is None else [SimpleNamespace(name=cookie,value='fixture')]
                with self.subTest(cookie=cookie,status=status),patch.object(native,'protected'),patch.object(native.Api,'__init__',autospec=True,side_effect=init),patch.object(native.Api,'request',return_value=(status,body)):
                    if success:native.Qbit(root)
                    else:
                        with self.assertRaises(GateError):native.Qbit(root)


if __name__ == '__main__':
    unittest.main()
