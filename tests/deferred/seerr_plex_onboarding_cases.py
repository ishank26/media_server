"""Manual-only Seerr-Plex onboarding fixtures. Do not run/import until owner resumes tests.

The filename intentionally excludes default test*.py discovery. All state is
synthetic; OfflineCase blocks process/network entry points before each case.
"""
import copy
from contextlib import redirect_stdout
import io
import json
from types import SimpleNamespace
from unittest.mock import Mock, patch
import unittest

from arr_setup_cases import OfflineCase, native, GateError, NETWORKS


class SeerrPlexOnboardingCase(OfflineCase):
    def setUp(self):
        super().setUp()
        (self.root / 'config/seerr-plex').mkdir(mode=0o700)
        self.states = {name: None for name in NETWORKS}
        for index, name in enumerate(native.STREAMER_SERVICES + native.ARR_SERVICES + ('sabnzbd', 'seerr')):
            self.states[name] = {'Id': format(index + 1, '064x'),
                                 'State': {'Running': True, 'StartedAt': 'synthetic-start'}}
        self.initial = copy.deepcopy(self.states)
        self.stack = SimpleNamespace(
            root=self.root, env={'MINIMUM_FREE_GIB': '200'},
            config=Mock(return_value={'services': {'seerr-plex': {}}}),
            inspect=Mock(side_effect=lambda name, required=False: copy.deepcopy(self.states[name])),
            compose=Mock(side_effect=self.compose),
            wait=Mock(side_effect=lambda predicate, timeout: self.assertTrue(predicate())),
            containment=Mock())

    def compose(self, *args, **kwargs):
        self.assertEqual(args[-1], 'seerr-plex')
        if args[0] == 'up':
            self.assertEqual(args, ('up', '--detach', '--no-deps', 'seerr-plex'))
            self.states['seerr-plex'] = {'State': {'Running': True}}
        elif args[0] == 'stop':
            self.assertEqual(args, ('stop', '--timeout', '30', 'seerr-plex'))
            self.states['seerr-plex'] = {'State': {'Running': False}}
        else:
            raise AssertionError('Unexpected synthetic container action')
        return SimpleNamespace(returncode=0)

    def onboard(self):
        output = io.StringIO()
        with patch.object(native, 'validate_storage'), \
             patch.object(native, 'protected', side_effect=self.protect_fixture), redirect_stdout(output):
            native.start_seerr_plex_onboarding(self.stack)
        return output.getvalue()

    def assert_preserved(self):
        for name in NETWORKS:
            if name != 'seerr-plex':
                self.assertEqual(self.states[name], self.initial[name], name)

    def test_starts_only_seerr_plex_and_checks_running_preserved_apps(self):
        evidence = json.loads(self.onboard().splitlines()[0])
        self.stack.compose.assert_called_once_with('up', '--detach', '--no-deps', 'seerr-plex', timeout=300)
        selections = [call.args[0] for call in self.stack.containment.call_args_list]
        preserved = native.STREAMER_SERVICES + native.ARR_SERVICES + ('sabnzbd', 'seerr')
        self.assertEqual(selections, [preserved, ('seerr-plex',), preserved])
        self.assertEqual(evidence['arr_connections'], 'not_configured')
        self.assertEqual(evidence['request_approval_policy'], 'owner_setup_required')
        self.assertEqual(evidence['downloads'], 'not_requested')
        self.assertEqual(evidence['production_readiness'], 'not_verified')
        self.assert_preserved()

    def test_existing_configuration_or_database_is_retained_without_start(self):
        for filename in ('settings.json', 'db.sqlite3'):
            with self.subTest(filename=filename):
                marker = self.root / 'config/seerr-plex' / filename
                marker.write_text('synthetic owner state')
                with self.assertRaises(GateError):
                    self.onboard()
                self.stack.compose.assert_not_called()
                self.assertEqual(marker.read_text(), 'synthetic owner state')
                marker.unlink()
        self.assert_preserved()

    def test_stopped_and_absent_preserved_apps_keep_state_and_skip_containment(self):
        self.states['plex']['State']['Running'] = False
        self.states['prowlarr'] = None
        self.initial = copy.deepcopy(self.states)
        self.onboard()
        selected = tuple(name for name in native.STREAMER_SERVICES + native.ARR_SERVICES + ('sabnzbd', 'seerr')
                         if name not in ('plex', 'prowlarr'))
        self.assertEqual([call.args[0] for call in self.stack.containment.call_args_list],
                         [selected, ('seerr-plex',), selected])
        self.assert_preserved()

    def test_running_or_unknown_other_apps_and_seerr_plex_refused_without_start(self):
        for name in ('seerr-plex', 'gluetun', 'qbittorrent', 'bindery', 'homepage', 'uptime-kuma'):
            for running in (True, None, 0):
                with self.subTest(service=name, running=running):
                    self.states[name] = {'State': {'Running': running}}
                    with self.assertRaises(GateError):
                        self.onboard()
                    self.stack.compose.assert_not_called()
                    self.states[name] = copy.deepcopy(self.initial[name])

    def test_pre_start_preserved_containment_failure_changes_no_services(self):
        self.stack.containment.side_effect = GateError('Synthetic preserved containment failure')
        with self.assertRaises(GateError):
            self.onboard()
        self.stack.compose.assert_not_called()
        self.assert_preserved()

    def test_dependent_or_shared_network_target_is_refused(self):
        for service in ({'depends_on': {'plex': {}}}, {'network_mode': 'service:plex'}):
            with self.subTest(service=service):
                self.stack.config.return_value = {'services': {'seerr-plex': service}}
                with self.assertRaises(GateError):
                    self.onboard()
                self.stack.compose.assert_not_called()
        self.assert_preserved()

    def test_stopped_excluded_apps_and_optional_absent_seerr_are_preserved(self):
        for name in ('gluetun', 'qbittorrent', 'bindery', 'homepage', 'uptime-kuma'):
            self.states[name] = {'State': {'Running': False}}
        self.states['seerr'] = None
        self.initial = copy.deepcopy(self.states)
        self.onboard()
        self.assert_preserved()

    def test_wait_and_seerr_plex_containment_failure_stop_seerr_plex_only(self):
        for failure in ('wait', 'containment'):
            with self.subTest(failure=failure):
                self.states = copy.deepcopy(self.initial)
                self.stack.compose.reset_mock()
                self.stack.wait.side_effect = (GateError('Synthetic timeout') if failure == 'wait'
                                              else lambda predicate, timeout: self.assertTrue(predicate()))
                def containment(selected):
                    if failure == 'containment' and selected == ('seerr-plex',):
                        raise GateError('Synthetic Seerr-Plex containment failure')
                self.stack.containment.side_effect = containment
                with self.assertRaises(GateError):
                    self.onboard()
                self.assertEqual([call.args[0] for call in self.stack.compose.call_args_list], ['up', 'stop'])
                self.assertIs(self.states['seerr-plex']['State']['Running'], False)
                self.assert_preserved()

    def test_preserved_identity_running_or_start_time_drift_never_claims_safe_success(self):
        for name in native.STREAMER_SERVICES + native.ARR_SERVICES + ('sabnzbd', 'seerr'):
            for field in ('Id', 'Running', 'StartedAt'):
                with self.subTest(service=name, field=field):
                    self.states = copy.deepcopy(self.initial)
                    self.stack.compose.reset_mock()
                    def drift(selected):
                        if selected == ('seerr-plex',):
                            if field == 'Id':
                                self.states[name]['Id'] = 'f' * 64
                            else:
                                self.states[name]['State'][field] = (False if field == 'Running'
                                                                   else 'changed-start')
                    self.stack.containment.side_effect = drift
                    with self.assertRaisesRegex(GateError, 'inspect local service state'):
                        self.onboard()
                    self.assertIs(self.states['seerr-plex']['State']['Running'], False)
                    self.assertEqual([call.args[0] for call in self.stack.compose.call_args_list],
                                     ['up', 'stop'])

    def test_failed_cleanup_does_not_claim_seerr_plex_stopped(self):
        self.stack.wait.side_effect = GateError('Synthetic timeout')
        def failed_stop(*args, **kwargs):
            if args[0] == 'stop':
                return SimpleNamespace(returncode=1)
            return self.compose(*args, **kwargs)
        self.stack.compose.side_effect = failed_stop
        with self.assertRaisesRegex(GateError, 'inspect local service state'):
            self.onboard()
        self.assert_preserved()


if __name__ == '__main__':
    unittest.main()
