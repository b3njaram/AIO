import unittest,json
from unittest.mock import patch
from pathlib import Path
import owner_management as m
class Tests(unittest.TestCase):
    def test_accounts(self):
        with patch.object(m,'installed',return_value={'movies','files'}),patch.object(m,'call',return_value='{"ok":true}') as call:
            for app,u,consent in [('movies','test',False),('files','--admin',True)]:
                with self.assertRaises(ValueError):m.account(Path('/fixture'),{'app':app,'action':'create','username':u,'password':'longpassword123','consent':consent})
            call.assert_not_called()
            for app in ('movies','files'):
                m.account(Path('/fixture'),{'app':app,'action':'create','username':'test','password':'longpassword123','consent':True})
                self.assertNotIn('longpassword123',str(call.call_args.args[1]))
    def test_scope_and_events(self):
        row={'service':'backend','id':'a'*64,'running':True,'health':'healthy'}
        with patch.object(m,'snapshot',return_value=[row]),patch.object(m,'call',return_value='ERROR token=secret\nwarning\ntimeout') as call:
            for name in ('backend;id','immich-db','unknown'):
                with self.assertRaises(ValueError):m.diagnostics(Path('/fixture'),{'action':'restart','service':name,'consent':True})
            call.assert_not_called()
            self.assertEqual(m.diagnostics(Path('/fixture'),{'action':'restart','service':'backend','consent':True})['running'],True)
            d=m.diagnostics(Path('/fixture'),{'action':'events','service':'backend'})
            self.assertEqual(d['counts'],{'error':1,'warning':1,'timeout':1})
            self.assertNotIn('secret',str(d))

    def test_bundle_omits_raw_diagnostic_fields(self):
        report = {'at': 'fixture', 'data_free_percent': 60, 'docker_free_percent': None,
                  'ram_gib': {}, 'thermal_zones': [{'celsius': 42, 'sensor': 'private'}],
                  'alerts': ['private disk path'], 'disks': [{'device': 'private'}],
                  'services': [{'Service': 'backend', 'State': 'running', 'Health': None}]}
        with patch.object(m, 'inspect', return_value=report):
            bundle = m.handle(Path('/fixture'), {'action': 'support-bundle'})
        self.assertEqual(bundle['alert_count'], 1)
        self.assertEqual(bundle['services'][0]['health'], 'unverified')
        self.assertNotIn('private', json.dumps(bundle))

    def test_batch_validates_every_target_then_reports_partial_failure(self):
        data = {'action': 'create-accounts', 'username': 'fixture', 'consent': True,
                'passwords': {'movies': 'movie-password-xyz', 'files': 'files-password-xyz'}}
        with patch.object(m, 'installed', return_value={'movies', 'files'}), patch.object(
            m, 'account', side_effect=[{'ok': True}, ValueError('private provider text')]
        ) as create:
            with self.assertRaises(ValueError):
                m.handle(Path('/fixture'), {**data, 'passwords': {'movies': 'long-password', 'files': 'long-password'}})
            create.assert_not_called()
            result = m.handle(Path('/fixture'), data)
        self.assertEqual(result, {'results': {'movies': 'created', 'files': 'needs_review'}})
        self.assertEqual(create.call_count, 2)
