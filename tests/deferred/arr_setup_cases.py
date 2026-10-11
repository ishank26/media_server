"""Manually deferred Arr checks: disposable fixtures only; no live services.

This filename intentionally does not match unittest's default test*.py discovery.
Do not execute until the owner explicitly resumes the deferred test work.
"""
import copy
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / 'scripts/linux'))
import apps
import media_server as native
from policy import GateError, NETWORKS


KEYS = {'radarr': 'a' * 32, 'sonarr': 'b' * 32, 'prowlarr': 'c' * 32}
PROFILE_NAME = 'Maxcaddy 1080p+ (no upgrades)'


def quality_schema():
    # Upstream qualityprofile/schema is one object, not a singleton list.
    # A grouped cutoff uses the top-level group ID, not a child quality ID.
    return {'id': 999, 'name': 'template', 'upgradeAllowed': True, 'cutoff': 1,
            'items': [
                {'quality': {'id': 1, 'resolution': 720}, 'allowed': True},
                {'quality': {'id': 3, 'resolution': '2160'}, 'allowed': True},
                {'id': 1001, 'allowed': True, 'items': [
                    {'quality': {'id': 4, 'resolution': 480}, 'allowed': True}]},
                {'quality': {'id': 5, 'resolution': 1080}, 'allowed': False},
                {'id': 1002, 'allowed': False, 'items': [
                    {'quality': {'id': 6, 'resolution': 720}, 'allowed': True},
                    {'quality': {'id': 7, 'resolution': 1080}, 'allowed': False},
                    {'quality': {'id': 8, 'resolution': 2160}, 'allowed': False}]}]}


def application_schema(name):
    return {'id': 999, 'implementation': name, 'name': 'template',
            'fields': [{'name': 'baseUrl', 'value': ''},
                       {'name': 'prowlarrUrl', 'value': ''},
                       {'name': 'apiKey', 'value': ''},
                       {'name': 'syncCategories', 'value': [2000] if name == 'Radarr' else [5000]},
                       {'name': 'authUsername', 'value': 'placeholder'},
                       {'name': 'authPassword', 'value': 'placeholder'}]}


class FakeApi:
    """Strict, bounded endpoint model; records no authentication headers/keys."""
    def __init__(self, service, events):
        self.service, self.events = service, events
        self.writes = []
        self.fail_write = False
        self.mask_keys = True
        self.corrupt_cutoff = False
        self.readback_cutoff = None
        self.guard_reads = 0
        self.race_at = None
        if service == 'prowlarr':
            self.values = {'/api/v1/indexer': [], '/api/v1/downloadclient': [],
                           '/api/v1/applications': [],
                           '/api/v1/applications/schema': [application_schema('Radarr'),
                                                           application_schema('Sonarr')]}
        else:
            self.values = {'/api/v3/' + endpoint: [] for endpoint in
                           ('indexer', 'downloadclient', 'importlist', 'rootfolder',
                            'qualityprofile', 'movie' if service == 'radarr' else 'series')}
            self.values.update({'/api/v3/queue?page=1&pageSize=1': {'totalRecords': 0},
                                '/api/v3/config/mediamanagement':
                                {'id': 1, 'copyUsingHardlinks': False,
                                 'skipFreeSpaceCheckWhenImporting': True,
                                 'minimumFreeSpaceWhenImporting': 0, 'unrelatedSetting': 'keep'},
                                '/api/v3/qualityprofile/schema': quality_schema()})

    def request(self, endpoint, method='GET', json_body=None):
        if method == 'GET':
            if endpoint not in self.values:
                raise AssertionError('Unexpected fake API read')
            if endpoint == '/api/v1/indexer':
                self.guard_reads += 1
                if self.guard_reads == self.race_at:
                    return [{'id': 1}]
            value = copy.deepcopy(self.values[endpoint])
            if endpoint == '/api/v3/qualityprofile' and self.corrupt_cutoff and self.writes:
                for item in value:
                    item['cutoff'] = self.readback_cutoff
            if endpoint == '/api/v1/applications' and self.mask_keys:
                for item in value:
                    for field in item['fields']:
                        if field['name'] == 'apiKey':
                            field['value'] = '********'
            return value
        permitted = {'/api/v3/config/mediamanagement/1': 'PUT',
                     '/api/v3/rootfolder': 'POST', '/api/v3/qualityprofile': 'POST',
                     '/api/v3/qualityprofile/23': 'PUT', '/api/v1/applications': 'POST',
                     '/api/v1/applications/31': 'PUT', '/api/v1/applications/32': 'PUT'}
        if permitted.get(endpoint) != method:
            raise AssertionError('Unexpected fake API mutation')
        self.events.append(('mutation', self.service, method, endpoint))
        if self.fail_write:
            raise GateError('Synthetic API write failure')
        payload = copy.deepcopy(json_body)
        # Preserve the outgoing request before simulating server-generated IDs.
        self.writes.append((method, endpoint, copy.deepcopy(payload)))
        if endpoint == '/api/v3/config/mediamanagement/1':
            self.values['/api/v3/config/mediamanagement'] = payload
        elif endpoint == '/api/v3/rootfolder':
            payload['id'] = 11
            self.values[endpoint].append(payload)
        else:
            collection = '/api/v1/applications' if '/applications' in endpoint else '/api/v3/qualityprofile'
            items = self.values[collection]
            if method == 'POST':
                payload['id'] = 31 + len(items) if collection.endswith('applications') else 23
                items.append(payload)
            else:
                items[:] = [payload if item['id'] == payload['id'] else item for item in items]
        return copy.deepcopy(payload)


class OfflineCase(unittest.TestCase):
    def setUp(self):
        # A regression must fail locally instead of invoking Docker or a real API.
        def forbidden(*args, **kwargs):
            raise AssertionError('Live process/network access forbidden in deferred fixture checks')
        for target in ('subprocess.run', 'subprocess.Popen', 'urllib.request.urlopen',
                       'urllib.request.OpenerDirector.open', 'socket.create_connection',
                       'socket.socket.connect'):
            guard = patch(target, side_effect=forbidden)
            guard.start()
            self.addCleanup(guard.stop)
        api_guard = patch.object(native, 'Api', side_effect=forbidden)
        api_guard.start()
        self.addCleanup(api_guard.stop)
        temporary = tempfile.TemporaryDirectory(prefix='deferred-arr-fixture-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for name in native.ARR_SERVICES:
            (self.root / 'config' / name).mkdir(parents=True, mode=0o700)
        (self.root / 'state').mkdir(mode=0o700)

    def protect_fixture(self, path, directory=False):
        path = Path(path)
        if not path.is_relative_to(self.root) or path.is_symlink():
            raise AssertionError('Fixture escaped disposable root')
        if not (path.is_dir() if directory else path.is_file()):
            raise AssertionError('Fixture path has wrong type')


class ArrBootstrapCases(OfflineCase):
    def setUp(self):
        super().setUp()
        self.events, self.journals = [], []
        self.apis = {name: FakeApi(name, self.events) for name in native.ARR_SERVICES}
        for name in native.ARR_SERVICES:
            self.write_auth(name)
        self.stack = SimpleNamespace(root=self.root)

    def write_auth(self, name, method='Forms', required='Enabled', url_base='', key=None):
        text = ('<Config><ApiKey>' + (KEYS[name] if key is None else key) + '</ApiKey>'
                '<AuthenticationMethod>' + method + '</AuthenticationMethod>'
                '<AuthenticationRequired>' + required + '</AuthenticationRequired>'
                '<UrlBase>' + url_base + '</UrlBase></Config>')
        path = self.root / 'config' / name / 'config.xml'
        path.write_text(text)
        path.chmod(0o600)

    def factory(self, url, headers):
        ports = {'http://127.0.0.1:7878': 'radarr', 'http://127.0.0.1:8989': 'sonarr',
                 'http://127.0.0.1:19696': 'prowlarr'}
        name = ports.get(url)
        self.assertIsNotNone(name, 'Only expected loopback API endpoints may be selected')
        self.assertTrue(headers == {'X-Api-Key': KEYS[name]}, 'Synthetic API authentication mismatch')
        return self.apis[name]

    def journal_write(self, path, content):
        self.protect_fixture(path.parent, directory=True)
        self.assertFalse(path.exists())
        path.write_text(content)
        path.chmod(0o600)
        self.journals.append(json.loads(content))
        self.events.append(('journal',))

    def bootstrap(self):
        return apps.arr_bootstrap(self.stack, self.factory, self.protect_fixture, self.journal_write)

    def assert_preflight_rejected(self):
        with self.assertRaises(GateError):
            self.bootstrap()
        self.assertEqual(self.events, [])
        self.assertEqual(self.journals, [])
        self.assertEqual(list((self.root / 'state').iterdir()), [])
        self.assertTrue(all(not api.writes for api in self.apis.values()))

    def test_single_object_schema_grouped_cutoff_and_masked_linkage_transaction(self):
        originals = {name: copy.deepcopy(api.values) for name, api in self.apis.items()}
        output = io.StringIO()
        with redirect_stdout(output):
            evidence = self.bootstrap()
        self.assertEqual(self.events[0], ('journal',))
        self.assertEqual(len(self.journals), 1)
        self.assertEqual(len([event for event in self.events if event[0] == 'mutation']), 8)
        for name, library in [('radarr', '/data/media/movies'), ('sonarr', '/data/media/tv')]:
            api = self.apis[name]
            profile = api.values['/api/v3/qualityprofile'][0]
            self.assertEqual(profile['cutoff'], 1002)
            self.assertIs(profile['upgradeAllowed'], False)
            self.assertEqual(apps.quality_resolutions(profile['items']), [1080, 1080, 2160])
            self.assertFalse(profile['items'][0]['allowed'])
            self.assertFalse(profile['items'][1]['allowed'])
            self.assertFalse(profile['items'][2]['allowed'])
            self.assertFalse(profile['items'][-1]['items'][0]['allowed'])
            self.assertEqual(api.values['/api/v3/rootfolder'][0]['path'], library)
            media = api.values['/api/v3/config/mediamanagement']
            self.assertIs(media['copyUsingHardlinks'], True)
            self.assertIs(media['skipFreeSpaceCheckWhenImporting'], False)
            self.assertEqual(media['minimumFreeSpaceWhenImporting'], 100)
            self.assertEqual(media['unrelatedSetting'], 'keep')
            self.assertEqual(self.journals[0][name]['media'],
                             originals[name]['/api/v3/config/mediamanagement'])
            posted = next(body for method, endpoint, body in api.writes
                          if endpoint == '/api/v3/qualityprofile')
            self.assertNotIn('id', posted)
        for app in self.apis['prowlarr'].values['/api/v1/applications']:
            fields = {field['name']: field['value'] for field in app['fields']}
            name = app['name'].lower()
            self.assertTrue(fields['apiKey'] == KEYS[name], 'Linkage must use synthetic app key')
            self.assertEqual(fields['authUsername'], '')
            self.assertEqual(fields['authPassword'], '')
            self.assertEqual(fields['prowlarrUrl'], 'http://prowlarr:9696')
        self.assertEqual(evidence['arr_core'], 'configured_and_read_back')
        self.assertEqual(evidence['download_clients'], 'not_configured')
        self.assertEqual(evidence['indexers'], 'not_configured')
        self.assertEqual(evidence['privacy_download_playback_reboot_acceptance'], 'not_verified')
        public_output = output.getvalue() + json.dumps(evidence)
        self.assertTrue(all(key not in public_output for key in KEYS.values()),
                        'Evidence must not expose synthetic API credentials')

    def test_existing_managed_objects_update_without_duplicates(self):
        for name, root in [('radarr', '/data/media/movies'), ('sonarr', '/data/media/tv')]:
            profile = quality_schema()
            profile.update(id=23, name=PROFILE_NAME)
            self.apis[name].values['/api/v3/qualityprofile'] = [profile]
            self.apis[name].values['/api/v3/rootfolder'] = [{'id': 11, 'path': root}]
        for number, name in enumerate(('Radarr', 'Sonarr'), 31):
            app = application_schema(name)
            app.update(id=number, name=name)
            self.apis['prowlarr'].values['/api/v1/applications'].append(app)
        self.bootstrap()
        self.assertEqual(len(self.events), 7)  # One journal plus six updates.
        self.assertTrue(all(method == 'PUT' for api in self.apis.values()
                            for method, endpoint, body in api.writes))
        for name in ('radarr', 'sonarr'):
            self.assertEqual(len(self.apis[name].values['/api/v3/qualityprofile']), 1)
            self.assertEqual(self.journals[0][name]['profiles'][0]['upgradeAllowed'], True)
        self.assertEqual(len(self.apis['prowlarr'].values['/api/v1/applications']), 2)

    def test_any_existing_work_or_integration_rejects_before_journal_or_mutation(self):
        cases = [('prowlarr', '/api/v1/indexer'), ('prowlarr', '/api/v1/downloadclient')]
        for name in ('radarr', 'sonarr'):
            cases += [(name, '/api/v3/' + endpoint) for endpoint in
                      ('indexer', 'downloadclient', 'importlist',
                       'movie' if name == 'radarr' else 'series')]
        for name, endpoint in cases:
            with self.subTest(service=name, endpoint=endpoint):
                self.apis[name].values[endpoint] = [{'id': 1}]
                self.assert_preflight_rejected()
                self.apis[name].values[endpoint] = []
        for name in ('radarr', 'sonarr'):
            for queue in ({'totalRecords': 1}, {'totalRecords': True}, {'totalRecords': '0'}, {}):
                with self.subTest(service=name, queue=queue):
                    self.apis[name].values['/api/v3/queue?page=1&pageSize=1'] = queue
                    self.assert_preflight_rejected()
            self.apis[name].values['/api/v3/queue?page=1&pageSize=1'] = {'totalRecords': 0}

    def test_each_authentication_bypass_or_invalid_key_rejects_before_mutation(self):
        for name in native.ARR_SERVICES:
            for change in ({'method': 'None'}, {'required': 'Disabled'},
                           {'required': 'DisabledForLocalAddresses'}, {'url_base': '/arr'},
                           {'key': 'invalid-fixture-key'}):
                with self.subTest(service=name, setting=next(iter(change))):
                    self.write_auth(name, **change)
                    self.assert_preflight_rejected()
                    self.write_auth(name)

    def test_schema_drift_rejects_before_mutation(self):
        cases = [('radarr', '/api/v3/qualityprofile/schema', [quality_schema()]),
                 ('sonarr', '/api/v3/qualityprofile/schema', {'items': []}),
                 ('prowlarr', '/api/v1/applications/schema', [application_schema('Radarr')])]
        for name, endpoint, value in cases:
            with self.subTest(service=name):
                original = self.apis[name].values[endpoint]
                self.apis[name].values[endpoint] = value
                self.assert_preflight_rejected()
                self.apis[name].values[endpoint] = original

    def test_work_appearing_after_snapshot_blocks_first_mutation_but_retains_journal(self):
        self.apis['prowlarr'].race_at = 2
        with self.assertRaises(GateError):
            self.bootstrap()
        self.assertEqual(self.events, [('journal',)])
        self.assertEqual(len(self.journals), 1)
        self.assertTrue(all(not api.writes for api in self.apis.values()))

    def test_partial_api_failure_retains_original_journal_and_stops_transaction(self):
        self.apis['sonarr'].fail_write = True
        with self.assertRaises(GateError):
            self.bootstrap()
        self.assertEqual(self.events[0], ('journal',))
        self.assertEqual(len(self.journals), 1)
        self.assertEqual(self.journals[0]['radarr']['roots'], [])
        self.assertEqual(self.journals[0]['radarr']['profiles'], [])
        self.assertEqual(len(self.apis['radarr'].writes), 3)
        self.assertEqual(self.apis['sonarr'].writes, [])
        self.assertEqual(self.apis['prowlarr'].writes, [])

    def test_wrong_or_noninteger_persisted_cutoff_rejects_success_and_retains_journal(self):
        for cutoff in (1001, True, '1002', None):
            with self.subTest(cutoff=cutoff):
                self.events.clear()
                self.journals.clear()
                for path in (self.root / 'state').iterdir():
                    self.protect_fixture(path)
                    path.unlink()
                self.apis = {name: FakeApi(name, self.events) for name in native.ARR_SERVICES}
                self.apis['radarr'].corrupt_cutoff = True
                self.apis['radarr'].readback_cutoff = cutoff
                with self.assertRaisesRegex(GateError, 'configuration did not persist'):
                    self.bootstrap()
                self.assertEqual(self.events[0], ('journal',))
                self.assertEqual(len(self.journals), 1)
                self.assertEqual(self.journals[0]['radarr']['profiles'], [])
                self.assertEqual(len(self.apis['radarr'].writes), 3)
                self.assertEqual(self.apis['sonarr'].writes, [])
                self.assertEqual(self.apis['prowlarr'].writes, [])


class ArrOnboardingCases(OfflineCase):
    def setUp(self):
        super().setUp()
        self.states = {name: None for name in NETWORKS}
        self.states['sabnzbd'] = {'State': {'Running': False}}
        self.states['plex'] = {'Id': 'd' * 64, 'State': {'Running': True, 'StartedAt': 'fixture-plex'}}
        self.states['jellyfin'] = {'Id': 'e' * 64, 'State': {'Running': True, 'StartedAt': 'fixture-jellyfin'}}
        self.initial = copy.deepcopy(self.states)
        model = {'services': {name: {} for name in native.ARR_SERVICES}}
        self.stack = SimpleNamespace(root=self.root, env={'MINIMUM_FREE_GIB': '200'},
                                     config=Mock(return_value=model),
                                     inspect=Mock(side_effect=lambda name, required=False:
                                                  copy.deepcopy(self.states[name])),
                                     compose=Mock(side_effect=self.compose),
                                     wait=Mock(side_effect=self.wait), containment=Mock())

    def compose(self, *args, **kwargs):
        if args[0] == 'up':
            for name in args[3:]:
                self.states[name] = {'State': {'Running': True}}
        elif args[0] == 'stop':
            for name in args[3:]:
                self.states[name] = {'State': {'Running': False}}
        else:
            raise AssertionError('Unexpected compose action in fixture')
        return SimpleNamespace(returncode=0)

    def wait(self, predicate, timeout):
        self.assertTrue(predicate())

    def onboard(self):
        output = io.StringIO()
        with patch.object(native, 'validate_storage'), \
             patch.object(native, 'protected', side_effect=self.protect_fixture), redirect_stdout(output):
            native.start_arr_onboarding(self.stack)
        return output.getvalue()

    def assert_preserved(self):
        for name in NETWORKS:
            if name not in native.ARR_SERVICES:
                self.assertEqual(self.states[name], self.initial[name], name)

    def assert_arr_only_cleanup(self):
        calls = self.stack.compose.call_args_list
        self.assertEqual([call.args[0] for call in calls], ['up', 'stop'])
        self.assertEqual(calls[0].args, ('up', '--detach', '--no-deps', *native.ARR_SERVICES))
        self.assertEqual(calls[1].args, ('stop', '--timeout', '30', *native.ARR_SERVICES))
        self.assertEqual(calls[1].kwargs, {'checked': False})
        for name in native.ARR_SERVICES:
            self.assertIs(self.states[name]['State']['Running'], False)

    def test_starts_only_arr_preserves_streamer_identities_and_excludes_provider_clients(self):
        output = self.onboard()
        self.stack.compose.assert_called_once_with('up', '--detach', '--no-deps',
                                                   *native.ARR_SERVICES, timeout=300)
        self.stack.containment.assert_called_once_with(native.ARR_SERVICES)
        self.assert_preserved()
        inspected = {call.args[0] for call in self.stack.inspect.call_args_list}
        self.assertTrue({'sabnzbd', 'gluetun', 'qbittorrent', 'bindery'} <= inspected)
        evidence = json.loads(output.splitlines()[0])
        self.assertEqual(evidence['application_authentication'], 'owner_setup_required')
        self.assertEqual(evidence['production_readiness'], 'not_verified')

    def test_nonempty_configuration_blocks_start_without_touching_owner_state(self):
        marker = self.root / 'config' / 'sonarr' / 'config.xml'
        marker.write_text('synthetic owner state')
        with self.assertRaises(GateError):
            self.onboard()
        self.stack.compose.assert_not_called()
        self.assertEqual(marker.read_text(), 'synthetic owner state')
        self.assert_preserved()

    def test_running_or_unknown_excluded_services_block_before_start(self):
        for name in ('sabnzbd', 'gluetun', 'qbittorrent', 'bindery'):
            for state in ({'Running': True}, {'Running': None}, {'Running': 0}):
                with self.subTest(service=name, state=state):
                    self.states[name] = {'State': state}
                    with self.assertRaises(GateError):
                        self.onboard()
                    self.stack.compose.assert_not_called()
                    self.states[name] = copy.deepcopy(self.initial[name])

    def test_timeout_and_containment_failure_stop_arr_only(self):
        for failure in ('wait', 'containment'):
            with self.subTest(failure=failure):
                self.states = copy.deepcopy(self.initial)
                self.stack.compose.reset_mock()
                failing = getattr(self.stack, failure)
                original = failing.side_effect
                failing.side_effect = GateError('Synthetic onboarding failure')
                with self.assertRaisesRegex(GateError, 'Synthetic onboarding failure'):
                    self.onboard()
                failing.side_effect = original
                self.assert_arr_only_cleanup()
                self.assert_preserved()

    def test_streamer_identity_drift_triggers_cleanup_and_refuses_safe_success(self):
        def drift(selected):
            self.states['plex']['Id'] = 'f' * 64
        self.stack.containment.side_effect = drift
        with self.assertRaisesRegex(GateError, 'inspect local service state'):
            self.onboard()
        self.assert_arr_only_cleanup()
        self.assertTrue(all(self.states[name] == self.initial[name]
                            for name in NETWORKS if name not in native.ARR_SERVICES + ('plex',)))

    def test_failed_cleanup_does_not_claim_safe_stopped_state(self):
        self.stack.wait.side_effect = GateError('Synthetic readiness timeout')
        def failed_stop(*args, **kwargs):
            if args[0] == 'stop':
                return SimpleNamespace(returncode=1)
            return self.compose(*args, **kwargs)
        self.stack.compose.side_effect = failed_stop
        with self.assertRaisesRegex(GateError, 'inspect local service state'):
            self.onboard()
        self.assertEqual([call.args[0] for call in self.stack.compose.call_args_list], ['up', 'stop'])
        self.assert_preserved()

    def configure_fixture(self, bootstrap):
        for name in native.ARR_SERVICES:
            path = self.root / 'config' / name / 'config.xml'
            path.write_text('<Config>synthetic generated configuration</Config>')
            path.chmod(0o644)
            self.states[name] = {'State': {'Running': True}}
        output = io.StringIO()
        with patch.object(native, 'validate_storage'), \
             patch.object(native, 'protected', side_effect=self.protect_fixture), \
             patch.object(native, 'primary_identity', return_value=(os.getuid(), os.getgid())), \
             patch.object(native, 'arr_bootstrap', side_effect=bootstrap), redirect_stdout(output):
            native.configure_arr(self.stack)
        return output.getvalue()

    def test_configuration_authentication_rejection_preserves_safe_ui_for_owner_retry(self):
        def rejected(*args):
            raise GateError('Synthetic owner authentication incomplete')
        with self.assertRaisesRegex(GateError, 'owner authentication incomplete'):
            self.configure_fixture(rejected)
        self.stack.compose.assert_not_called()
        self.assertEqual(self.stack.containment.call_count, 2)
        self.assert_preserved()
        for name in native.ARR_SERVICES:
            self.assertIs(self.states[name]['State']['Running'], True)
            self.assertEqual((self.root / 'config' / name / 'config.xml').stat().st_mode & 0o777, 0o600)

    def test_configuration_preservation_drift_stops_arr_and_refuses_success(self):
        def drift(*args):
            self.states['jellyfin']['State']['StartedAt'] = 'changed-fixture-start-time'
            return {'arr_core': 'configured_and_read_back'}
        with self.assertRaisesRegex(GateError, 'ARR stopped, inspect locally'):
            self.configure_fixture(drift)
        self.stack.compose.assert_called_once_with('stop', '--timeout', '30',
                                                   *native.ARR_SERVICES, checked=False)
        for name in native.ARR_SERVICES:
            self.assertIs(self.states[name]['State']['Running'], False)
        self.assertTrue(all(self.states[name] == self.initial[name]
                            for name in NETWORKS if name not in native.ARR_SERVICES + ('jellyfin',)))

    def test_initial_configuration_containment_failure_stops_arr_before_bootstrap_or_mode_change(self):
        self.stack.containment.side_effect = GateError('Synthetic initial containment failure')
        bootstrap = Mock(return_value={'arr_core': 'configured_and_read_back'})
        with self.assertRaisesRegex(GateError, 'ARR stopped, inspect locally'):
            self.configure_fixture(bootstrap)
        bootstrap.assert_not_called()
        self.stack.containment.assert_called_once_with(native.ARR_SERVICES)
        self.stack.compose.assert_called_once_with('stop', '--timeout', '30',
                                                   *native.ARR_SERVICES, checked=False)
        self.assert_preserved()
        for name in native.ARR_SERVICES:
            self.assertIs(self.states[name]['State']['Running'], False)
            path = self.root / 'config' / name / 'config.xml'
            self.assertEqual(path.stat().st_mode & 0o777, 0o644)
            self.assertEqual(path.read_text(), '<Config>synthetic generated configuration</Config>')


if __name__ == '__main__':
    unittest.main()
