"""Offline Intel admission/containment tests; no device opens or containers."""
# The controller modules live in scripts/linux and are imported via sys.path at runtime.
# pyright: reportMissingImports=false
import copy
import grp
import importlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from typing import Any, cast
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts/linux'))
import intel
import media_server as native
from policy import GateError, transcode_tmpfs, validate_compose


class DeviceAdmission(unittest.TestCase):
    def fixture(self, directory):
        base = Path(directory)
        dri, drm, pci = base / 'dri', base / 'drm', base / 'pci'
        (dri / 'by-path').mkdir(parents=True)
        node = dri / 'renderD128'; node.touch()
        link = dri / 'by-path/pci-0000:00:02.0-render'
        link.symlink_to('../renderD128')
        selected = pci / '0000:00:02.0'; selected.mkdir(parents=True)
        (selected / 'vendor').write_text('0x8086\n')
        (selected / 'class').write_text('0x030000\n')
        driver = base / 'drivers/i915'; driver.mkdir(parents=True)
        (selected / 'driver').symlink_to(driver)
        (drm / node.name).mkdir(parents=True)
        (drm / node.name / 'device').symlink_to(selected)
        (drm / node.name / 'dev').write_text('226:128\n')
        return base, dri, drm, pci, selected, node, link

    def inspect(self, fixture, *, owner=0, mode=0o660, major=226, minor=128, gid=992,
                writable_parent=False, group='render', expected_node=None):
        base, dri, drm, pci, selected, node, link = fixture
        original = Path.lstat
        def metadata(path, *args, **kwargs):
            if path == node:
                return SimpleNamespace(st_mode=stat.S_IFCHR | mode, st_uid=owner,
                                       st_gid=gid, st_rdev=os.makedev(major, minor))
            if path in (base, dri, dri / 'by-path'):
                return SimpleNamespace(st_mode=stat.S_IFDIR | (0o777 if writable_parent else 0o755),
                                       st_uid=0)
            if path == link:
                return SimpleNamespace(st_mode=stat.S_IFLNK | 0o777, st_uid=owner)
            return original(path, *args, **kwargs)
        with patch.object(intel, 'DRI', dri), patch.object(intel, 'DRM', drm), patch.object(intel, 'PCI', pci), \
             patch.object(Path, 'lstat', metadata), patch.object(intel.grp, 'getgrgid', return_value=SimpleNamespace(gr_name=group)):
            return intel.inspect_device('0000:00:02.0', '992', expected_node)

    def test_verified_single_intel_render_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            f = self.fixture(directory)
            value = self.inspect(f)
            self.assertEqual((value['major'], value['minor'], value['gid']), (226, 128, 992))
            self.assertEqual(value['source'], str(f[6]))

    def test_owner_mode_character_identity_group_and_parent_drift_refused(self):
        cases = ({'owner': 1000}, {'mode': 0o666}, {'major': 195}, {'minor': 129},
                 {'gid': 993}, {'group': 'video'}, {'writable_parent': True})
        for changed in cases:
            with self.subTest(changed=changed), tempfile.TemporaryDirectory() as directory:
                with self.assertRaises(GateError):
                    self.inspect(self.fixture(directory), **cast(Any, changed))

    def test_nvidia_wrong_driver_wrong_pci_and_namespace_drift_refused(self):
        for reason in ('vendor', 'driver', 'pci', 'minor', 'link'):
            with self.subTest(reason=reason), tempfile.TemporaryDirectory() as directory:
                f = self.fixture(directory); base, dri, drm, pci, selected, node, link = f
                if reason == 'vendor': (selected / 'vendor').write_text('0x10de')
                if reason == 'driver':
                    other = base / 'drivers/nouveau'; other.mkdir()
                    (selected / 'driver').unlink(); (selected / 'driver').symlink_to(other)
                if reason == 'pci':
                    other = pci / '0000:01:00.0'; other.mkdir()
                    (drm / node.name / 'device').unlink(); (drm / node.name / 'device').symlink_to(other)
                if reason == 'minor': (drm / node.name / 'dev').write_text('226:129')
                if reason == 'link': link.unlink(); link.symlink_to('../../elsewhere')
                with self.assertRaises(GateError): self.inspect(f)

    def test_configured_render_node_must_match_the_verified_device(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = self.fixture(directory)
            value = self.inspect(fixture, expected_node='renderD128')
            self.assertEqual((value['node'], value['path']), ('renderD128', '/dev/dri/renderD128'))
            with self.assertRaises(GateError):
                self.inspect(fixture, expected_node='renderD129')

    def test_options_default_off_and_explicit_verified_gid_required(self):
        values = {'JELLYFIN_INTEL_ACCELERATION': 'off', 'PLEX_INTEL_ACCELERATION': 'off',
                  'INTEL_PCI': '0000:00:02.0', 'INTEL_RENDER_NODE': '', 'INTEL_RENDER_GID': ''}
        intel.validate_options(values)
        verified = {'INTEL_RENDER_NODE': 'renderD129'}
        intel.validate_options({**values, **verified, 'JELLYFIN_INTEL_ACCELERATION': 'on', 'INTEL_RENDER_GID': '992'})
        intel.validate_options({**values, **verified, 'PLEX_INTEL_ACCELERATION': 'on', 'INTEL_RENDER_GID': '992'})
        intel.validate_options({**values, **verified, 'JELLYFIN_INTEL_ACCELERATION': 'on',
                                'PLEX_INTEL_ACCELERATION': 'on', 'INTEL_RENDER_GID': '992'})
        for changed in ({'INTEL_RENDER_GID': '992'}, {'JELLYFIN_INTEL_ACCELERATION': 'on'},
                        {'PLEX_INTEL_ACCELERATION': 'on'}, {'PLEX_INTEL_ACCELERATION': 'auto'},
                        {'INTEL_PCI': '../../nvidia'},
                        {'PLEX_INTEL_ACCELERATION': 'on', 'INTEL_RENDER_GID': str(2**31)},
                        # A node name is required with an explicit opt-in and must be a
                        # real render index: libva/iHD would otherwise fall back to CPU.
                        {'JELLYFIN_INTEL_ACCELERATION': 'on', 'INTEL_RENDER_GID': '992', 'INTEL_RENDER_NODE': ''},
                        {'JELLYFIN_INTEL_ACCELERATION': 'on', 'INTEL_RENDER_GID': '992',
                         'INTEL_RENDER_NODE': 'renderD999'},
                        {'JELLYFIN_INTEL_ACCELERATION': 'on', 'INTEL_RENDER_GID': '992',
                         'INTEL_RENDER_NODE': '/dev/dri/renderD129'},
                        {'INTEL_RENDER_NODE': 'renderD129'}):
            with self.subTest(changed=changed), self.assertRaises(GateError):
                intel.validate_options({**values, **changed})


class AuthorityAndCache(unittest.TestCase):
    descriptor = {'source': '/dev/dri/by-path/pci-0000:00:02.0-render', 'node': 'renderD128',
                  'path': '/dev/dri/renderD128', 'gid': 992}

    def test_effective_enabled_overlay_and_disabled_device_refusal(self):
        binary = os.environ.get('MEDIA_SERVER_COMPOSE_BINARY')
        command = [binary] if binary else ['docker', 'compose']
        environment = {'PATH': os.environ.get('PATH', ''), 'JELLYFIN_INTEL_ACCELERATION': 'on',
                       'INTEL_RENDER_NODE': 'renderD128', 'INTEL_RENDER_GID': '992'}
        args = ['--env-file', str(ROOT / '.env.linux.example')]
        for name in ('docker-compose.yml', 'compose.linux.yaml', 'compose.jellyfin-intel.yaml'):
            args += ['-f', str(ROOT / name)]
        result = subprocess.run([*command, *args, 'config', '--format', 'json'], env=environment,
                                capture_output=True, timeout=30, check=True)
        model = json.loads(result.stdout)
        validate_compose(model, intel=self.descriptor, intel_services={'jellyfin'})
        with self.assertRaises(GateError): validate_compose(model)
        for field, value in (('devices', [{'source': '/dev/nvidia0', 'target': '/dev/nvidia0', 'permissions': 'rw'}]),
                             ('group_add', ['0']), ('gpus', 'all'), ('runtime', 'nvidia'),
                             ('device_cgroup_rules', ['c 226:* rwm'])):
            bad = copy.deepcopy(model); bad['services']['jellyfin'][field] = value
            with self.subTest(field=field), self.assertRaises(GateError):
                validate_compose(bad, intel=self.descriptor, intel_services={'jellyfin'})

    def test_plex_grant_is_separate_and_default_off(self):
        self.assertEqual(intel.validate_options({
            'JELLYFIN_INTEL_ACCELERATION': 'off', 'PLEX_INTEL_ACCELERATION': 'off',
            'INTEL_PCI': '0000:00:02.0', 'INTEL_RENDER_NODE': '', 'INTEL_RENDER_GID': ''}), None)
        binary = os.environ.get('MEDIA_SERVER_COMPOSE_BINARY')
        command = [binary] if binary else ['docker', 'compose']
        environment = {'PATH': os.environ.get('PATH', ''), 'PLEX_INTEL_ACCELERATION': 'on',
                       'INTEL_RENDER_NODE': 'renderD128', 'INTEL_RENDER_GID': '992'}
        args = ['--env-file', str(ROOT / '.env.linux.example')]
        for name in ('docker-compose.yml', 'compose.linux.yaml', 'compose.plex-intel.yaml'):
            args += ['-f', str(ROOT / name)]
        result = subprocess.run([*command, *args, 'config', '--format', 'json'], env=environment,
                                capture_output=True, timeout=30, check=True)
        model = json.loads(result.stdout)
        validate_compose(model, intel=self.descriptor, intel_services={'plex'})
        with self.assertRaises(GateError):
            validate_compose(model, intel=self.descriptor, intel_services={'jellyfin'})
        with self.assertRaises(GateError):
            validate_compose(model)

    def test_overlay_extra_devices_or_groups_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            for service in ('jellyfin', 'plex'):
                source_path = ROOT / f'compose.{service}-intel.yaml'
                intel.validate_overlay(source_path, service)
                source = json.loads('\n'.join(l for l in source_path.read_text().splitlines()
                                               if not l.startswith('#')))
                renamed = copy.deepcopy(source)
                renamed['services'][service]['devices'][0]['target'] = '/dev/dri/renderD128'
                path = Path(directory) / f'{service}-renamed.json'; path.write_text(json.dumps(renamed))
                with self.subTest(service=service, field='renamed-target'), self.assertRaises(GateError):
                    intel.validate_overlay(path, service)
                for field, value in (('devices', []), ('group_add', ['0']), ('privileged', True)):
                    altered = copy.deepcopy(source); altered['services'][service][field] = value
                    path = Path(directory) / f'{service}-overlay.json'; path.write_text(json.dumps(altered))
                    with self.subTest(service=service, field=field), self.assertRaises(GateError):
                        intel.validate_overlay(path, service)

    def test_live_device_runtime_group_and_cache_drift_refused(self):
        host = {'Devices': [{'PathOnHost': self.descriptor['source'], 'PathInContainer': intel.CONTAINER_NODE,
                             'CgroupPermissions': 'rw'}], 'GroupAdd': ['992'],
                'Tmpfs': {'/transcode': transcode_tmpfs('1000', '1000')}, 'Runtime': 'runc'}
        intel.live_devices('jellyfin', host, self.descriptor, '1000', '1000', {'jellyfin'})
        for field, value in (('DeviceRequests', [{'Driver': 'nvidia'}]), ('DeviceCgroupRules', ['c 226:* rwm']),
                             ('Runtime', 'nvidia'), ('Devices', []), ('GroupAdd', ['0']),
                             ('Tmpfs', {'/transcode': 'size=1g'})):
            with self.subTest(field=field), self.assertRaises(GateError):
                intel.live_devices('jellyfin', {**host, field: value}, self.descriptor, '1000', '1000', {'jellyfin'})
        with self.assertRaises(GateError):
            intel.live_devices('jellyfin', host, None, '1000', '1000', {'jellyfin'})

    def test_docker29_short_jellyfin_tmpfs_uses_hostconfig_view(self):
        # Docker 29 reports Compose's short-form tmpfs in HostConfig.Tmpfs,
        # while the top-level Mounts array contains only the three bind mounts.
        host = {'Devices': [{'PathOnHost': self.descriptor['source'], 'PathInContainer': intel.CONTAINER_NODE,
                             'CgroupPermissions': 'rw'}], 'GroupAdd': ['992'],
                'Tmpfs': {'/transcode': transcode_tmpfs('1000', '1000')}, 'Runtime': 'runc'}
        intel.live_devices('jellyfin', host, self.descriptor, '1000', '1000', {'jellyfin'})
        actual_mounts = [{'Type': 'bind', 'Destination': '/config', 'RW': True},
                         {'Type': 'bind', 'Destination': '/data/media/movies', 'RW': False},
                         {'Type': 'bind', 'Destination': '/data/media/tv', 'RW': False}]
        self.assertEqual(intel.live_transcode_mounts('jellyfin', actual_mounts), actual_mounts)

        # A Docker build that does expose the tmpfs in Mounts is accepted only
        # as a writable tmpfs at the one fixed target.
        visible = [*actual_mounts, {'Type': 'tmpfs', 'Destination': '/transcode', 'RW': True}]
        self.assertEqual(intel.live_transcode_mounts('jellyfin', visible), actual_mounts)
        for malformed_host in (
            {**host, 'Tmpfs': None},
            {**host, 'Tmpfs': {'/transcode': 'rw,size=1073741824,mode=0700,uid=1000,gid=1000'}},
            {**host, 'Tmpfs': {'/transcode': 'rw,size=536870912,mode=0700,uid=0,gid=1000'}},
        ):
            with self.subTest(host=malformed_host), self.assertRaises(GateError):
                intel.live_devices('jellyfin', malformed_host, self.descriptor, '1000', '1000', {'jellyfin'})
        for malformed_mounts in (
            [*actual_mounts, {'Type': 'bind', 'Destination': '/transcode', 'RW': True}],
            [*actual_mounts, {'Type': 'volume', 'Destination': '/transcode', 'RW': True}],
            [*actual_mounts, {'Type': 'tmpfs', 'Destination': '/transcode', 'RW': False}],
            [*actual_mounts, {'Type': 'tmpfs', 'Destination': '/transcode', 'RW': True},
             {'Type': 'tmpfs', 'Destination': '/transcode', 'RW': True}],
            [*actual_mounts, {'Type': 'tmpfs', 'Destination': '/unexpected', 'RW': True}],
            [*actual_mounts, None],
        ):
            with self.subTest(mounts=malformed_mounts), self.assertRaises(GateError):
                intel.live_transcode_mounts('jellyfin', malformed_mounts)

    def test_plex_device_and_bounded_tmpfs_contract_are_exact(self):
        host = {'Devices': [{'PathOnHost': self.descriptor['source'], 'PathInContainer': intel.CONTAINER_NODE,
                             'CgroupPermissions': 'rw'}], 'GroupAdd': ['992'], 'Runtime': 'runc',
                'Mounts': [{'Type': 'tmpfs', 'Target': '/transcode',
                            'TmpfsOptions': {'SizeBytes': 536870912, 'Mode': 1023}}]}
        intel.live_devices('plex', host, self.descriptor, '1000', '1000', {'plex'})
        plex_mounts = [{'Type': 'bind', 'Destination': '/config', 'RW': True},
                       {'Type': 'tmpfs', 'Destination': '/transcode', 'RW': True},
                       {'Type': 'bind', 'Destination': '/data/media/movies', 'RW': False},
                       {'Type': 'bind', 'Destination': '/data/media/tv', 'RW': False}]
        without_tmpfs = intel.live_transcode_mounts('plex', plex_mounts)
        self.assertEqual({mount['Destination'] for mount in without_tmpfs},
                         {'/config', '/data/media/movies', '/data/media/tv'})
        for malformed_mounts in (
            plex_mounts[:2],
            [*plex_mounts, {'Type': 'tmpfs', 'Destination': '/transcode', 'RW': True}],
            [*plex_mounts[:2], {'Type': 'bind', 'Destination': '/transcode', 'RW': True}, *plex_mounts[3:]],
            [*plex_mounts[:2], {'Type': 'tmpfs', 'Destination': '/transcode', 'RW': False}, *plex_mounts[3:]],
        ):
            with self.subTest(mounts=malformed_mounts), self.assertRaises(GateError):
                intel.live_transcode_mounts('plex', malformed_mounts)
        for altered in (
            {**host, 'GroupAdd': ['0']},
            {**host, 'Devices': []},
            {**host, 'DeviceRequests': [{'Driver': 'nvidia'}]},
            {**host, 'Mounts': [{'Type': 'tmpfs', 'Target': '/transcode',
                                 'TmpfsOptions': {'SizeBytes': 1073741824, 'Mode': 1023}}]},
            {**host, 'Tmpfs': {'/transcode': 'size=1g'}},
        ):
            with self.subTest(altered=altered), self.assertRaises(GateError):
                intel.live_devices('plex', altered, self.descriptor, '1000', '1000', {'plex'})

    def test_cache_type_size_and_unknown_stats_rejected(self):
        intel.cache_statistics(b'tmpfs:131072:4096')
        for value in (b'ext2/ext3:131072:4096', b'tmpfs:262144:4096', b'tmpfs:0:4096', b'SECRET_SENTINEL'):
            with self.subTest(value=value), self.assertRaises(GateError): intel.cache_statistics(value)


class FixtureEvidence(unittest.TestCase):
    def test_jellyfin_capability_uses_fixed_iHD_open_not_test_access_checks(self):
        calls = []
        output = (b'Driver version: Intel iHD driver\n'
                  b'VAProfileH264Main : VAEntrypointVLD\n'
                  b'VAProfileH264Main : VAEntrypointEncSlice\n')
        def execute(name, *args, user=None):
            calls.append((name, args, user))
            return SimpleNamespace(stdout=b'1000 992\n' if args == ('id', '-G') else output)

        stack = SimpleNamespace(intel={'gid': 992}, intel_services={'jellyfin'},
                                env={'MEDIA_SERVER_UID': '1000'}, execute=execute)
        intel.capabilities(stack)
        self.assertEqual(calls, [
            ('jellyfin', ('id', '-G'), '1000'),
            ('jellyfin', ('env', 'LIBVA_DRIVER_NAME=iHD', intel.VAINFO,
                          '--display', 'drm', '--device', intel.CONTAINER_NODE), '1000'),
        ])

    def test_jellyfin_capability_refuses_missing_group_or_bad_iHD_profiles(self):
        calls = []
        def missing_group(name, *args, user=None):
            calls.append((name, args, user))
            return SimpleNamespace(stdout=b'1000 100\n')
        stack = SimpleNamespace(intel={'gid': 992}, intel_services={'jellyfin'},
                                env={'MEDIA_SERVER_UID': '1000'}, execute=missing_group)
        with self.assertRaises(GateError): intel.capabilities(stack)
        self.assertEqual(calls, [('jellyfin', ('id', '-G'), '1000')])

        good_groups = lambda name, *args, user=None: SimpleNamespace(stdout=b'1000 992\n')
        for output in (b'Driver version: Intel iHD driver\nVAProfileH264Main : VAEntrypointVLD\n',
                       b'Driver version: NVIDIA\nVAProfileH264Main : VAEntrypointVLD\n'
                       b'VAProfileH264Main : VAEntrypointEncSlice\n'):
            def bad_vainfo(name, *args, user=None):
                if args == ('id', '-G'):
                    return good_groups(name, *args, user=user)
                self.assertEqual(args, ('env', 'LIBVA_DRIVER_NAME=iHD', intel.VAINFO,
                                        '--display', 'drm', '--device', intel.CONTAINER_NODE))
                self.assertEqual(user, '1000')
                return SimpleNamespace(stdout=output)
            stack.execute = bad_vainfo
            with self.subTest(output=output), self.assertRaises(GateError): intel.capabilities(stack)

    def test_jellyfin_capability_fails_closed_when_actual_drm_probe_errors_or_times_out(self):
        for failure in ('open failed', 'timed out'):
            def execute(name, *args, user=None):
                if args == ('id', '-G'):
                    return SimpleNamespace(stdout=b'1000 992\n')
                raise GateError('simulated ' + failure)
            stack = SimpleNamespace(intel={'gid': 992}, intel_services={'jellyfin'},
                                    env={'MEDIA_SERVER_UID': '1000'}, execute=execute)
            with self.subTest(failure=failure), self.assertRaises(GateError): intel.capabilities(stack)

    def test_metadata_requires_expected_codec_geometry_frames_and_duration(self):
        value = {'streams': [{'codec_name': 'h264', 'width': 160, 'height': 90, 'nb_frames': '48'}],
                 'format': {'duration': '2.0'}}
        intel.fixture_result(json.dumps(value))
        for field, bad in (('codec_name', 'hevc'), ('width', 320), ('nb_frames', '0')):
            altered = copy.deepcopy(value); altered['streams'][0][field] = bad
            with self.subTest(field=field), self.assertRaises(GateError): intel.fixture_result(json.dumps(altered))
        for duration in ('nan', '0', '999'):
            altered = copy.deepcopy(value); altered['format']['duration'] = duration
            with self.assertRaises(GateError): intel.fixture_result(json.dumps(altered))

    def test_missing_hardware_codec_or_unknown_driver_never_passes(self):
        supported = b'Driver version: Intel iHD driver\nVAProfileH264Main : VAEntrypointVLD\nVAProfileH264Main : VAEntrypointEncSlice\n'
        intel.validate_vainfo(supported)
        for payload in (supported.replace(b'Intel iHD', b'NVIDIA'),
                        supported.replace(b'VAEntrypointEncSlice', b'VAEntrypointEncSliceLP'),
                        b'VAProfileH264Main : VAEntrypointVLD', b'x' * 65537):
            with self.subTest(payload=payload[:40]), self.assertRaises(GateError): intel.validate_vainfo(payload)

    def test_failed_encode_cleans_only_its_bounded_synthetic_files(self):
        stack = SimpleNamespace(intel={'gid': 992}, intel_services={'jellyfin'},
                                env={'MEDIA_SERVER_UID': '1000'}, root=Path('/unused'),
                                config=Mock(), containment=Mock())
        calls = []
        def execute(name, *args, **kwargs):
            calls.append(args)
            if args[0] == 'env': raise GateError('simulated hardware encode failure')
            return SimpleNamespace(stdout=b'')
        stack.execute = execute
        with patch.object(intel, 'encoding_check'), patch.object(intel, 'capabilities'):
            with self.assertRaises(GateError): intel.acceptance(stack, Mock())
        self.assertEqual(calls[-2][0:2], ('rm', '-f'))
        self.assertEqual(len(calls[-2]), 4)
        self.assertTrue(calls[-2][2].startswith('/transcode/native-intel-test-'))
        self.assertTrue(calls[-2][2].endswith('/source.mp4'))
        self.assertTrue(calls[-2][3].endswith('/encoded.mp4'))
        self.assertEqual(calls[-1][0], 'rmdir')


class EncodingConfiguration(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.root.chmod(0o700)
        self.directory = self.root / 'config/jellyfin'
        self.directory.mkdir(parents=True, mode=0o700)
        self.path = self.directory / 'encoding.xml'

    def xml(self, enabled=False):
        root = intel.ET.Element('EncodingOptions')
        for key, value in intel.encoding_policy(enabled).items():
            intel.ET.SubElement(root, key).text = value
        codecs = intel.ET.SubElement(root, 'HardwareDecodingCodecs')
        if enabled:
            intel.ET.SubElement(codecs, 'string').text = 'h264'
        # Configuration outside the bounded policy must survive explicit edits.
        intel.ET.SubElement(root, 'EncoderPreset').text = 'private-existing-preference'
        return intel.ET.tostring(root, encoding='utf-8', xml_declaration=True)

    def save(self, payload):
        native.atomic_write(self.path, payload)

    def stack(self, enabled=False):
        state = {'Running': True}
        def stop(*args):
            self.assertEqual(args, ('stop', '--timeout', '20', 'jellyfin'))
            state['Running'] = False
        return SimpleNamespace(root=self.root, intel={'gid': 992} if enabled else None,
                               intel_services={'jellyfin'} if enabled else set(),
                               config=Mock(), compose=Mock(side_effect=stop),
                               inspect_optional=Mock(return_value={'State': state}))

    def test_parser_rejects_duplicate_dtd_entities_oversize_and_unknown_root(self):
        valid = self.xml()
        invalid = [b'<EncodingOptions><VaapiDevice>a</VaapiDevice><VaapiDevice>b</VaapiDevice></EncodingOptions>',
                   b'<!DOCTYPE EncodingOptions><EncodingOptions/>',
                   b'<!DOCTYPE EncodingOptions [<!ENTITY v "unsafe">]><EncodingOptions>&v;</EncodingOptions>',
                   b'<OtherOptions/>', b'<EncodingOptions>',
                   valid + b' ' * (1024 ** 2)]
        for payload in invalid:
            self.save(payload)
            with self.subTest(payload=payload[:60]), self.assertRaises(GateError):
                intel.encoding_xml(self.path, native.protected)

    def test_xml_read_is_bounded_and_protection_precedes_open(self):
        source = Mock()
        source.read.return_value = b'x' * (1024 ** 2 + 1)
        path = Mock()
        path.open.return_value.__enter__ = Mock(return_value=source)
        path.open.return_value.__exit__ = Mock(return_value=False)
        protect = Mock()
        with self.assertRaises(GateError): intel.encoding_xml(path, protect)
        protect.assert_called_once_with(path)
        source.read.assert_called_once_with(1024 ** 2 + 1)
        path.open.reset_mock()
        protect.side_effect = GateError('unsafe private configuration')
        with self.assertRaises(GateError): intel.encoding_xml(path, protect)
        path.open.assert_not_called()

    def test_private_file_permissions_and_symlinks_refused(self):
        self.save(self.xml())
        self.path.chmod(0o640)
        with self.assertRaises(GateError): intel.encoding_check(self.root, False, native.protected)
        self.path.chmod(0o600)
        original = self.path.with_suffix('.saved')
        self.path.rename(original)
        self.path.symlink_to(original)
        with self.assertRaises(GateError): intel.encoding_check(self.root, False, native.protected)

    def test_encoding_policy_mode_cache_encoder_and_codec_drift_refused(self):
        for enabled in (False, True):
            self.save(self.xml(enabled))
            intel.encoding_check(self.root, enabled, native.protected)
            edits = [('TranscodingTempPath', '/config/cache/transcodes'),
                     ('HardwareAccelerationType', 'none' if enabled else 'vaapi'),
                     ('EnableHardwareEncoding', 'false' if enabled else 'true'),
                     ('EnableTonemapping', 'true'), ('EncodingThreadCount', '200')]
            for key, value in edits:
                xml = intel.ET.fromstring(self.xml(enabled)); xml.find(key).text = value
                self.save(intel.ET.tostring(xml))
                with self.subTest(enabled=enabled, key=key), self.assertRaises(GateError):
                    intel.encoding_check(self.root, enabled, native.protected)
            xml = intel.ET.fromstring(self.xml(enabled))
            intel.ET.SubElement(xml.find('HardwareDecodingCodecs'), 'string').text = 'hevc'
            self.save(intel.ET.tostring(xml))
            with self.assertRaises(GateError): intel.encoding_check(self.root, enabled, native.protected)

    def test_bootstrap_only_allows_pristine_empty_jellyfin_with_acceleration_off(self):
        intel.encoding_check(self.root, False, native.protected, allow_empty=True)
        with self.assertRaises(GateError):
            intel.encoding_check(self.root, True, native.protected, allow_empty=True)
        native.atomic_write(self.directory / 'existing-state', 'state')
        with self.assertRaises(GateError):
            intel.encoding_check(self.root, False, native.protected, allow_empty=True)
        self.save(b'<EncodingOptions/>')
        with self.assertRaises(GateError):
            intel.encoding_check(self.root, False, native.protected, allow_empty=True)

    def test_configure_preserves_exact_private_previous_xml_and_unrelated_preferences(self):
        for enabled in (True, False):
            prior = self.xml(not enabled)
            self.save(prior)
            stack = self.stack(enabled)
            intel.configure(stack, native.protected, native.atomic_write)
            stack.config.assert_called_once()
            stack.compose.assert_called_once_with('stop', '--timeout', '20', 'jellyfin')
            stack.inspect_optional.assert_called_once_with('jellyfin')
            self.assertFalse(stack.inspect_optional.return_value['State']['Running'])
            copies = [p for p in self.directory.glob('encoding.before-native-*.xml') if p.read_bytes() == prior]
            self.assertTrue(copies)
            for path in [self.path, *copies]:
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
                native.protected(path)
            xml = intel.encoding_xml(self.path, native.protected)
            self.assertEqual(xml.findtext('EncoderPreset'), 'private-existing-preference')
            intel.encoding_check(self.root, enabled, native.protected)

    def test_config_or_stop_failure_or_still_running_does_not_write_configuration(self):
        prior = self.xml()
        for failure in ('config', 'stop', 'running'):
            self.save(prior)
            stack = self.stack(True)
            if failure == 'config': stack.config.side_effect = GateError('admission failed')
            if failure == 'stop': stack.compose.side_effect = GateError('stop failed')
            if failure == 'running': stack.compose.side_effect = None
            write = Mock()
            with self.subTest(failure=failure), self.assertRaises(GateError):
                intel.configure(stack, native.protected, write)
            write.assert_not_called()
            self.assertEqual(self.path.read_bytes(), prior)
            self.assertFalse(list(self.directory.glob('encoding.before-native-*.xml')))
            if failure == 'config': stack.compose.assert_not_called()
            else: stack.compose.assert_called_once_with('stop', '--timeout', '20', 'jellyfin')

    def test_failed_backup_or_replacement_write_retains_old_configuration_and_stopped_service(self):
        prior = self.xml()
        for failure in ('backup', 'replacement'):
            self.save(prior)
            stack = self.stack(True)
            def write(path, payload):
                if failure == 'backup' or path == self.path:
                    raise OSError('simulated local write failure')
                native.atomic_write(path, payload)
            with self.subTest(failure=failure), self.assertRaises(OSError):
                intel.configure(stack, native.protected, write)
            self.assertEqual(self.path.read_bytes(), prior)
            self.assertFalse(stack.inspect_optional.return_value['State']['Running'])
            stack.compose.assert_called_once_with('stop', '--timeout', '20', 'jellyfin')
            copies = list(self.directory.glob('encoding.before-native-*.xml'))
            self.assertEqual(len(copies), 0 if failure == 'backup' else 1)
            if copies:
                self.assertEqual(copies[0].read_bytes(), prior)
                self.assertEqual(stat.S_IMODE(copies[0].stat().st_mode), 0o600)

    def test_unknown_or_nonboolean_stopped_state_refuses_all_configuration_writes(self):
        prior = self.xml()
        states = ({'State': {}}, {'State': {'Running': None}}, {'State': {'Running': 0}},
                  {'State': {'Running': ''}}, {'State': None}, {})
        for item in states:
            self.save(prior)
            stack = self.stack(True)
            stack.inspect_optional.return_value = item
            stack.compose.side_effect = None
            write = Mock()
            with self.subTest(item=item), self.assertRaises(GateError):
                intel.configure(stack, native.protected, write)
            write.assert_not_called()
            self.assertEqual(self.path.read_bytes(), prior)
            self.assertFalse(list(self.directory.glob('encoding.before-native-*.xml')))

    def test_configure_backs_up_one_bounded_validated_snapshot_without_rereading_source(self):
        prior = self.xml()
        self.save(prior)
        stack = self.stack(True)
        def write(path, payload):
            if path != self.path:
                self.assertEqual(payload, prior)
                # Simulate an external file change after parsing. The private
                # rollback must retain the validated snapshot, never reread it.
                with self.path.open('wb') as source:
                    source.write(b'x' * (1024 ** 2 + 1))
            native.atomic_write(path, payload)
        with patch.object(Path, 'read_bytes', side_effect=AssertionError('unbounded source reread')):
            intel.configure(stack, native.protected, write)
        copies = list(self.directory.glob('encoding.before-native-*.xml'))
        self.assertEqual(len(copies), 1)
        self.assertEqual(copies[0].read_bytes(), prior)
        native.protected(copies[0])
        intel.encoding_check(self.root, True, native.protected)
        self.assertFalse(stack.inspect_optional.return_value['State']['Running'])

    def test_readback_drift_fails_with_private_original_retained_and_no_restart(self):
        prior = self.xml()
        self.save(prior)
        stack = self.stack(True)
        def write(path, payload):
            native.atomic_write(path, self.xml(False) if path == self.path else payload)
        with self.assertRaises(GateError): intel.configure(stack, native.protected, write)
        self.assertFalse(stack.inspect_optional.return_value['State']['Running'])
        stack.compose.assert_called_once_with('stop', '--timeout', '20', 'jellyfin')
        copies = list(self.directory.glob('encoding.before-native-*.xml'))
        self.assertEqual(len(copies), 1)
        self.assertEqual(copies[0].read_bytes(), prior)
        native.protected(copies[0])


if __name__ == '__main__': unittest.main()
