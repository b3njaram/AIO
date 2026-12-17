import unittest,json
from unittest.mock import patch
from pathlib import Path
import owner_management as m
class Tests(unittest.TestCase):
    def test_explicit_private_route_recovery_dispatch(self):
        result={'state':'recovered','group':'monitor'}
        with patch('service_routes.recover_pending',return_value=result) as recover:
            self.assertEqual(m.handle(Path('/fixture'),{
                'action':'recover-service-route','consent':True}),result)
        recover.assert_called_once_with(Path('/fixture'))

    def test_photo_administration_keeps_credentials_on_stdin(self):
        request = dict(app='photos', action='create', admin_email='owner@example.invalid',
                       admin_password='admin secret', name='Fixture', email='photo@example.invalid',
                       password='fixture-password', consent=True)
        with patch.object(m,'installed',return_value={'photos'}),patch.object(m,'call',return_value='{"ok":true}') as command:
            for bad in ({'consent':1},{'isAdmin':True},{'email':'bad'},{'password':'short'}):
                with self.assertRaises(ValueError):m.handle(Path('/fixture'),{**request,**bad})
            command.assert_not_called()
            self.assertEqual(m.handle(Path('/fixture'),request),{'ok':True})
            self.assertEqual(json.loads(command.call_args.args[2]),request)
            for secret in ('fixture-password','admin secret'):
                self.assertNotIn(secret,str(command.call_args.args[1]))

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

    def test_nextcloud_refuses_grouped_and_external_accounts(self):
        request = {'app': 'files', 'action': 'disable', 'username': 'fixture', 'consent': True}
        for groups, backend in [(['admin'], 'Database'), ([], 'LDAP')]:
            info = {'user_id': 'fixture', 'groups': groups, 'enabled': True, 'backend': backend}
            with patch.object(m, 'installed', return_value={'files'}), patch.object(
                m, 'call', return_value=json.dumps(info)
            ) as call:
                with self.assertRaises(ValueError):
                    m.handle(Path('/fixture'), request)
                self.assertEqual(call.call_count, 1)

    def test_nextcloud_reset_uses_stdin(self):
        info = {'user_id': 'fixture', 'groups': [], 'enabled': True, 'backend': 'Database'}
        secret = 'fixture-nextcloud-password'
        with patch.object(m, 'installed', return_value={'files'}), patch.object(
            m, 'call', side_effect=[json.dumps(info), '']
        ) as call:
            result = m.handle(Path('/fixture'), {'app': 'files', 'action': 'reset-password',
                                               'username': 'fixture', 'password': secret, 'consent': True})
        self.assertEqual(result, {'ok': True})
        self.assertNotIn(secret, str(call.call_args.args[1]))
        self.assertEqual(call.call_args.args[2], secret + '\n')

    def test_timeline_returns_fixed_categories_without_container_text(self):
        service = {'service': 'backend'}
        log = '2026-12-03T18:00:00.123Z ERROR private token=hidden\ncontinuation secret'
        with patch.object(m, 'snapshot', return_value=[service]), patch.object(m, 'call', return_value=log) as call:
            request = {'action': 'timeline', 'service': 'backend', 'minutes': 15}
            with self.assertRaises(ValueError):
                m.handle(Path('/fixture'), {**request, 'minutes': 10000})
            call.assert_not_called()
            self.assertEqual(m.handle(Path('/fixture'), request), {
                'events': [{'at': '2026-12-03T18:00:00.123Z', 'type': 'error'}],
            })
            self.assertIn('100', call.call_args.args[1])

    def test_app_stop_preserves_containers_and_refuses_running_dependents(self):
        defs={'services':{'vaultwarden':{},'helper':{}}}
        before=[dict(service='vaultwarden',id='a'*64,restart='unless-stopped',running=True),
                dict(service='helper',id='b'*64,restart='unless-stopped',running=True)]
        after=[{**before[0],'running':False},before[1]]
        request={'action':'stop-application','group':'passwords','consent':True}
        with patch.object(m,'installed',return_value={'passwords'}),patch.object(m,'snapshot',side_effect=[before,after]),patch.object(m,'call',side_effect=[json.dumps(defs),'']) as command:
            self.assertFalse(m.handle(Path('/fixture'),request)['running'])
            self.assertEqual(command.call_args.args[1],['stop','--timeout','20','vaultwarden'])
        defs['services']['helper']['depends_on']={'vaultwarden':{}}
        with patch.object(m,'installed',return_value={'passwords'}),patch.object(m,'snapshot',return_value=before),patch.object(m,'call',return_value=json.dumps(defs)) as command:
            with self.assertRaises(ValueError):m.handle(Path('/fixture'),request)
            command.assert_called_once()
