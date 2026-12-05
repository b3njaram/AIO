import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
import service_lifecycle as life


class ServiceLifecycleTests(unittest.TestCase):
    def test_catalog_entries_use_fixed_ports_and_no_public_routes(self):
        e = {'MUSIC_PORT': '18081', 'NAV_PORT': '18082'}
        rows = life.entries('music', e)
        self.assertEqual({r['id'] for r in rows}, {'music', 'navidrome'})
        self.assertEqual({r['port'] for r in rows}, {18081, 18082})
        self.assertTrue(all('url' not in r for r in rows))

    def test_invalid_actions_and_consent_rejected_before_io(self):
        for request in (
            {'action': 'install-service', 'group': 'home', 'consent': True, 'dns_password': ''},
            {'action': 'retire-service', 'group': 'music', 'consent': False},
            {'action': 'restore-service', 'group': 'music', 'consent': True, 'url': 'https://example.org'},
        ):
            with patch.object(life, 'context') as context:
                with self.assertRaises(ValueError):
                    life.handle(Path('/unused'), request)
                context.assert_not_called()

    def test_routed_installation_rejected(self):
        with patch.object(life, 'context', return_value=({}, {}, {}, 'reviewed-network-or-recovery-required')), \
                patch.object(life, 'install') as install:
            with self.assertRaises(ValueError):
                life.handle(Path('/unused'), {'action': 'install-service', 'group': 'photos',
                                              'consent': True, 'dns_password': ''})
            install.assert_not_called()

    def test_retirement_keeps_container_identity_and_profile(self):
        i = Path('/unused')
        row = {'id': 'a' * 64, 'running': True}
        stopped = {**row, 'running': False}
        cfg = {'apps': [{'id': 'monitor'}, {'id': 'files'}]}
        with patch.object(life, 'rows', side_effect=[{'uptime-kuma': row}, {'uptime-kuma': stopped}]), \
                patch('owner_management.application_power') as power, patch.object(life, 'publish') as publish:
            result = life.visibility(i, 'monitor', {}, cfg, False)
        self.assertEqual(result['state'], 'retired')
        power.assert_called_once_with(i, {'action': 'stop-application', 'group': 'monitor', 'consent': True})
        publish.assert_called_once_with(i, {'apps': [{'id': 'files'}]})

    def test_pending_install_cannot_be_replaced(self):
        with patch.object(life, 'context', return_value=({}, {}, {}, None)), \
                patch.object(life, 'pending', return_value={'group': 'photos'}), \
                patch.object(life, 'install') as install:
            with self.assertRaises(ValueError):
                life.handle(Path('/unused'), {'action': 'install-service', 'group': 'files',
                                              'consent': True, 'dns_password': ''})
            install.assert_not_called()

    def test_private_pending_record_round_trip(self):
        with tempfile.TemporaryDirectory() as path:
            i = Path(path)
            state = {'group': 'photos', 'phase': 'prepared', 'profiles': ['files'],
                     'existing': {'dashboard': 'a' * 64}, 'pin': None}
            life.save(i, life.PENDING, state)
            self.assertEqual(life.pending(i), state)
            self.assertEqual((i / life.PENDING).stat().st_mode & 0o777, 0o600)

    def test_explicit_compose_profiles_keep_existing_groups(self):
        with patch.object(life, 'env', return_value={'COMPOSE_PROFILES': 'files,monitor'}), \
                patch.object(life, 'checked_call', return_value='{"services":{}}') as call:
            life.definitions(Path('/unused'), 'photos')
            call.assert_called_once_with(Path('/unused'), '--profile', 'files',
                                         '--profile', 'monitor', '--profile', 'photos',
                                         'config', '--format', 'json')
