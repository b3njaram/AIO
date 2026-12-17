import json
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
import service_lifecycle as life
import service_disabled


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
                patch('owner_management.application_power') as power, patch.object(life, 'publish') as publish, \
                patch.object(life, 'definitions', return_value={'uptime-kuma': {}}), \
                patch.object(life, 'disabled', return_value=set()), patch.object(life, 'set_disabled') as set_disabled:
            result = life.visibility(i, 'monitor', {}, cfg, False)
        self.assertEqual(result['state'], 'retired')
        set_disabled.assert_called_once_with(i, {'monitor'})
        power.assert_called_once_with(i, {'action': 'stop-application', 'group': 'monitor', 'consent': True})
        publish.assert_called_once_with(i, {'apps': [{'id': 'files'}]})

    def test_native_management_with_valid_provider_overlay(self):
        with tempfile.TemporaryDirectory() as tmp:
            i=Path(tmp);(i/'deployment').mkdir();(i/'deployment/pilot-media.json').touch()
            e={'BIND_IP':'127.0.0.1','MUSIC_HTTPS':'false','MOVIE_HTTPS':'false'}
            cfg={'apps':[]}
            release={'aio_commit':'a'*40,'customer_patch_version':life.VERSION,'source_pins':{}}
            with patch('optional_recovery.validate',return_value={'services':{}}) as validate:
                self.assertIsNone(life.blocked(i,e,cfg,release))
                self.assertTrue(life.existing_native_allowed(i,e,cfg))
                validate.assert_called_with(i,native_pending=True)
            with patch('optional_recovery.validate',side_effect=ValueError('invalid overlay')):
                self.assertIsNotNone(life.blocked(i,e,cfg,release))
                self.assertFalse(life.existing_native_allowed(i,e,cfg))

    def test_routed_native_install_allowed_with_valid_provider(self):
        with tempfile.TemporaryDirectory() as tmp:
            i=Path(tmp);(i/'deployment').mkdir();(i/'deployment/pilot-media.json').touch()
            release={'aio_commit':'a'*40,'customer_patch_version':life.VERSION,'source_pins':{}}
            with patch.object(life,'existing_routed_allowed',return_value=True):
                self.assertTrue(life.routed_install_allowed(i,{}, {},release,'photos'))
                (i/'deployment/recovery-images.json').touch()
                self.assertFalse(life.routed_install_allowed(i,{}, {},release,'photos'))

    def test_music_cannot_be_disabled_while_optional_provider_runs(self):
        current={name:{'running':True,'id':'a'*64} for name in life.GROUPS['music']|{'slskd'}}
        with patch.object(life,'rows',return_value=current),patch.object(life,'definitions',return_value={}),patch.object(life,'set_disabled') as disable:
            with self.assertRaisesRegex(ValueError,'Disable active optional music providers first'):
                life.visibility(Path('/unused'),'music',{}, {'apps':[]},False)
            disable.assert_not_called()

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

    def test_dependency_guard_is_bidirectional(self):
        defs = {'a': {'depends_on': {'db': {}}}, 'db': {}}
        with self.assertRaises(ValueError):
            life.dependency_check(defs, {'a'}, {'db': {'running': False}}, True)
        with self.assertRaises(ValueError):
            life.dependency_check(defs, {'db'}, {'a': {'running': True}}, False)
        life.dependency_check(defs, {'a', 'db'}, {}, True)

    def test_capacity_rejects_low_data_and_docker_space(self):
        from collections import namedtuple
        usage = namedtuple('usage', 'total used free')
        with tempfile.TemporaryDirectory() as path:
            i = Path(path)
            with patch.object(life.subprocess, 'check_output', return_value=path):
                for values in ([0], [life.MIN_DATA_FREE, 0]):
                    with patch.object(life.shutil, 'disk_usage', side_effect=[usage(9, 1, n) for n in values]):
                        with self.assertRaises(ValueError):
                            life.capacity(i)

    def test_progress_returns_only_non_secret_fields(self):
        with patch.object(life, 'pending', return_value={'group': 'music', 'phase': 'prepared',
                                                               'pin': 'secret', 'existing': {'secret': 'id'}}):
            self.assertEqual(life.progress(Path('/unused')), {'group': 'music', 'phase': 'prepared'})

    def test_pause_preserves_journal_and_container(self):
        i = Path('/unused')
        running = {'id': 'a' * 64, 'running': True}
        stopped = {**running, 'running': False}
        state = {'group': 'monitor', 'phase': 'started'}
        cfg = {'apps': [{'id': 'monitor'}, {'id': 'files'}]}
        with patch.object(life, 'verify_others', side_effect=[{'uptime-kuma': running}, {'uptime-kuma': stopped}]), \
                patch.object(life, 'definitions', return_value={'uptime-kuma': {}}), \
                patch.object(life, 'execute') as execute, patch.object(life, 'publish') as publish, \
                patch.object(life, 'save') as save, patch.object(life,'disabled',return_value=set()), patch.object(life,'set_disabled') as mark:
            self.assertEqual(life.pause_install(i, 'monitor', cfg, state)['state'], 'paused')
        execute.assert_called_once_with(i, 'stop', '--timeout', '20', 'uptime-kuma', timeout=180)
        mark.assert_called_once_with(i,{'monitor'})
        publish.assert_called_once_with(i, {'apps': [{'id': 'files'}]})
        save.assert_called_once_with(i, life.PENDING, {**state, 'phase': 'initialized'})

    def test_failed_enable_reinstates_disable_and_stops_group(self):
        i = Path('/unused')
        row = {'id': 'a' * 64, 'running': False}
        with patch.object(life, 'rows', return_value={'uptime-kuma': row}), \
                patch.object(life, 'definitions', return_value={'uptime-kuma': {}}), \
                patch.object(life, 'disabled', return_value={'monitor'}), \
                patch.object(life, 'set_disabled') as state, \
                patch('owner_management.application_power', side_effect=ValueError('test')), \
                patch.object(life, 'execute') as execute:
            with self.assertRaises(ValueError):
                life.visibility(i, 'monitor', {}, {'apps': []}, True)
        self.assertEqual([a.args[1] for a in state.call_args_list], [set(), {'monitor'}])
        execute.assert_called_once_with(i, 'stop', '--timeout', '20', 'uptime-kuma', timeout=180)

    def test_failed_install_automatically_pauses_pending_group(self):
        state={'group':'monitor','phase':'started'}
        i=Path('/unused')
        cfg={'apps':[]}
        with patch.object(life,'context',return_value=({},cfg,{},None)), patch.object(life,'pending',side_effect=[None,state]), patch.object(life,'install',side_effect=ValueError('readiness failure')), patch.object(life,'record',return_value=cfg), patch.object(life,'pause_install') as pause:
            with self.assertRaises(ValueError):
                life.handle(i,{'action':'install-service','group':'monitor','consent':True,'dns_password':''})
        pause.assert_called_once_with(i,'monitor',cfg,state)

    def test_partial_uninstall_restores_exact_stopped_image(self):
        i=Path('/unused')
        row={'id':'a'*64,'running':False}
        retained_row={'id':'a'*64}
        with patch.object(life,'disabled',return_value={'monitor'}), \
                patch.object(life,'rows',return_value={'uptime-kuma':row}), \
                patch.object(life,'definitions',return_value={'uptime-kuma':{}}), \
                patch.object(life,'dependency_check'), \
                patch.object(life.retained,'read',return_value={}), \
                patch.object(life.retained,'verify_storage'), \
                patch.object(life.retained,'retained_row',return_value=retained_row), \
                patch.object(life.retained,'image_id',return_value='a'*64), \
                patch.object(life.retained,'write') as save, \
                patch.object(life.retained,'remove_stopped',side_effect=ValueError('remove interrupted')), \
                patch.object(life,'env',return_value={'COMPOSE_PROFILES':'monitor'}), \
                patch.object(life,'reinstall') as reinstall:
            with self.assertRaisesRegex(ValueError,'remove interrupted'):
                life.uninstall(i,'monitor',{'apps':[]})
        save.assert_called_once_with(i,{'monitor':{'uptime-kuma':retained_row}})
        reinstall.assert_called_once_with(i,'monitor',{'COMPOSE_PROFILES':'monitor'},
                                          {'apps':[]},{'uptime-kuma'})

    def test_failed_reinstall_keeps_retained_record_and_data(self):
        with tempfile.TemporaryDirectory() as root:
            i=Path(root);marker=i/'customer-marker';marker.write_text('keep')
            retained_state={'monitor':{'uptime-kuma':life.retained.retained_row('sha256:'+'a'*64)}}
            service_disabled.write(i,{'monitor'})
            life.retained.write(i,retained_state)
            config={'services':{'uptime-kuma':{'volumes':[]}},'volumes':{}}
            with patch.object(life,'rows',return_value={'dashboard':{'id':'b'*64,'running':True}}), \
                    patch.object(life,'capacity'), \
                    patch.object(life,'checked_call',return_value=json.dumps(config)), \
                    patch.object(life,'execute',side_effect=ValueError('create failed')), \
                    patch.object(life.retained,'write') as save:
                with self.assertRaisesRegex(ValueError,'create failed'):
                    life.reinstall(i,'monitor',{'COMPOSE_PROJECT_NAME':'jobbi-test'},{'apps':[]})
            save.assert_not_called()
            self.assertEqual(life.retained.read(i),retained_state)
            self.assertEqual(service_disabled.read(i),{'monitor'})
            self.assertEqual(marker.read_text(),'keep')

    def test_publish_waits_for_docker_health_not_just_http(self):
        from unittest.mock import Mock
        i=Path('/unused');cfg={'apps':[]}
        ready={'dashboard':{'id':'a'*64,'running':True,'health':'healthy'}}
        starting={'dashboard':{'id':'a'*64,'running':True,'health':'starting'}}
        with patch.object(life,'record',return_value=cfg),patch.object(life,'rows',side_effect=[ready,starting,ready]) as rows,patch.object(life,'execute'),patch.object(life,'launcher_ready'),patch.object(life.time,'sleep') as sleep:
            life.publish(i,cfg)
        self.assertEqual(rows.call_count,3)
        sleep.assert_called_once_with(2)

    def test_staged_private_owner_setup_only_for_pending_group(self):
        i=Path('/unused')
        cfg={'apps':[]}
        state={'group':'photos','routed':True,'phase':'onboarding'}
        request={'action':'configure-service','group':'photos','consent':True,
                 'username':'owner','email':'owner@example.test','password':'long-password'}
        with patch.object(life,'pending',return_value=state), patch.object(life,'context',return_value=({},cfg,{},'private')), patch.object(life,'existing_native_allowed',return_value=False), patch.object(life,'existing_routed_allowed',return_value=True), patch.object(life,'disabled',return_value=set()), patch.object(life,'account_status',return_value={}), patch.object(life,'configure') as configure, patch.object(life,'finish_routed_install') as finish, patch.object(life,'env',return_value={}), patch.object(life,'verify_others'), patch.object(Path,'unlink'):
            with self.assertRaises(ValueError):
                life.handle(i,{**request,'group':'monitor'})
            configure.assert_not_called()
            finish.assert_not_called()
            self.assertEqual(life.handle(i,request),{'state':'configured','group':'photos'})
            configure.assert_called_once_with(i,'photos',request)
            finish.assert_called_once_with(i,'photos',{},cfg,state)

    def test_private_publication_fails_before_power_without_verified_account(self):
        i=Path('/unused')
        cfg={'apps':[]}
        with patch('service_routes.check',return_value=(None,{},None,None)), patch('service_routes.require_onboarded',side_effect=ValueError('owner needed')), patch.object(life,'execute') as execute, patch.object(life,'publish') as publish:
            with self.assertRaisesRegex(ValueError,'owner needed'):
                life.finish_routed_install(i,'photos',{},cfg,{})
            execute.assert_not_called()
            publish.assert_not_called()

    def test_application_readiness_retries_listener_after_container_start(self):
        with patch('service_configuration.test',side_effect=[{'state':'unreachable'},{'state':'reachable'}]) as probe, patch('pilot_options.time.sleep'):
            life.wait_application_ready({},'tasks')
        self.assertEqual(probe.call_count,2)
        with patch('service_configuration.test',return_value={'state':'unreachable'}), patch('pilot_options.time.sleep'):
            with self.assertRaisesRegex(ValueError,'endpoint not ready'):
                life.wait_application_ready({},'tasks')
