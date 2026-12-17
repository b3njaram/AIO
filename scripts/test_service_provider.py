import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import service_provider as provider
from service_disabled import read, write, PROVIDERS

class ProviderTests(unittest.TestCase):
    def test_explicit_consent_and_fixed_actions(self):
        with patch.object(provider,'env') as env:
            for q in ({'group':'soulseek','action':'install-service','consent':False},
                      {'group':'invidious','action':'install-service','consent':True,'url':'https://public.example'},
                      {'group':'invalid','action':'install-service','consent':True}):
                with self.assertRaises(ValueError):provider.handle(Path('/unused'),q)
            env.assert_not_called()
    def test_soulseek_network_credentials_are_validated_before_appliance_access(self):
        for username,password in (('', 'password'),('valid_name',''),('valid_name','bad\npassword')):
            with patch.object(provider,'env') as env:
                with self.assertRaises(ValueError):
                    provider.handle(Path('/unused'),{'action':'install-service','group':'soulseek',
                        'consent':True,'dns_password':'','network_username':username,
                        'network_password':password})
                env.assert_not_called()
    def test_soulseek_install_passes_explicit_network_credentials_to_transaction(self):
        i=Path('/unused')
        credentials={'username':'owner_name','password':'network-secret'}
        with patch.object(provider,'env',return_value={'COMPOSE_PROFILES':'music'}), \
                patch('service_lifecycle.record',return_value={'apps':[]}), \
                patch.object(provider,'eligible',return_value=True), \
                patch.object(provider,'state',return_value=None), \
                patch.object(provider,'overlay',return_value={'services':{}}), \
                patch.object(provider,'install',return_value={'state':'installed'}) as install:
            result=provider.handle(i,{'action':'install-service','group':'soulseek','consent':True,
                'dns_password':'','network_username':credentials['username'],
                'network_password':credentials['password']})
        self.assertEqual(result,{'state':'installed'})
        self.assertEqual(install.call_args.args,(i,{'COMPOSE_PROFILES':'music'},'soulseek',credentials))
    def test_groups_and_private_pending_are_independent(self):
        with tempfile.TemporaryDirectory() as root:
            i=Path(root)
            self.assertFalse(PROVIDERS['soulseek']&PROVIDERS['invidious'])
            write(i,{'soulseek'});self.assertEqual(read(i),{'soulseek'})
            provider.write(i,'invidious','review')
            self.assertEqual(provider.state(i),{'group':'invidious','phase':'review'})
            self.assertEqual((i/provider.PENDING).stat().st_mode&0o777,0o600)
    def test_existing_provider_only_after_active_local_cutover(self):
        import json
        with tempfile.TemporaryDirectory() as root:
            i=Path(root);(i/'deployment').mkdir();(i/'deployment/recovery-images.json').touch()
            for name,state in (('.cutover-candidate.json','active'),('.optional-recovery.json','production-active')):
                (i/name).write_text(json.dumps({'state':state}));(i/name).chmod(0o600)
            e={'BIND_IP':'127.0.0.1','OWNER_UID':'1000','COMPOSE_PROFILES':'music','MUSIC_HTTPS':'false','INSTANCE_DIR':str(i)}
            with patch.object(provider.os,'geteuid',return_value=1000),patch.object(provider.os,'getuid',return_value=1000):
                self.assertFalse(provider.eligible(i,e,{'apps':[]}))
                self.assertTrue(provider.eligible(i,e,{'apps':[]},existing=True))
                self.assertFalse(provider.eligible(i,e,{'apps':[{'url':'https://host.example'}]},existing=True))
                (i/'.optional-recovery.json').write_text(json.dumps({'state':'stopped-awaiting-approval'}))
                self.assertFalse(provider.eligible(i,e,{'apps':[]},existing=True))

    def test_public_or_recovery_bindings_are_rejected(self):
        e={'BIND_IP':'0.0.0.0','OWNER_UID':'1000','COMPOSE_PROFILES':'music'}
        self.assertFalse(provider.eligible(Path('/unused'),e,{'apps':[]}))

    def test_graphical_configuration_validation_dispatches_for_provider(self):
        i=Path('/unused')
        expected={'state':'validated','group':'invidious','issues':[]}
        with patch.object(provider,'env',return_value={'COMPOSE_PROFILES':'music'}), \
                patch('service_lifecycle.record',return_value={'apps':[]}), \
                patch.object(provider,'eligible',return_value=True), \
                patch.object(provider,'state',return_value=None), \
                patch.object(provider,'overlay',return_value={
                    'services':{name:{} for name in PROVIDERS['invidious']}}), \
                patch.object(provider,'disabled',return_value=set()), \
                patch.object(provider.retained,'read',return_value={}), \
                patch('service_configuration.validate',return_value=expected) as validate:
            result=provider.handle(i,{'action':'validate-service-configuration',
                                      'group':'invidious','consent':True})
        self.assertEqual(result,expected)
        validate.assert_called_once_with(i,{'COMPOSE_PROFILES':'music'},'invidious')

    def test_graphical_retirement_reconciles_only_its_journaled_route(self):
        i=Path('/unused')
        cfg={'apps':[{'id':'music'},provider.APP_ROWS['soulseek']]}
        with tempfile.TemporaryDirectory() as root:
            i=Path(root);(i/'.private-serve.json').write_text('{}')
            with patch.object(provider,'env',return_value={'COMPOSE_PROFILES':'music'}), \
                    patch('service_lifecycle.record',return_value=cfg), \
                    patch.object(provider,'eligible',return_value=True), \
                    patch.object(provider,'state',return_value=None), \
                    patch.object(provider,'overlay',return_value={
                        'services':{name:{} for name in PROVIDERS['soulseek']}}), \
                    patch.object(provider,'disabled',return_value=set()), \
                    patch.object(provider.retained,'read',return_value={}), \
                    patch('service_routes.transition',return_value={'state':'retired'}) as transition, \
                    patch.object(provider,'_power') as power:
                result=provider.handle(i,{'action':'retire-service','group':'soulseek','consent':True})
        self.assertEqual(result,{'state':'retired'})
        args=transition.call_args.args
        self.assertEqual(args[:5],(i,{'COMPOSE_PROFILES':'music'},cfg,'soulseek',False))
        self.assertEqual(args[5],[provider.APP_ROWS['soulseek']])
        self.assertTrue(callable(args[6]))
        self.assertTrue(callable(args[7]))
        power.assert_not_called()

    def test_interrupted_provider_builds_keep_credentials_disabled_and_resumable(self):
        for group in ('soulseek','invidious'):
            with self.subTest(group=group),tempfile.TemporaryDirectory() as root:
                i=Path(root);provider.write(i,group,'review');write(i,{group})
                secret=i/'provider-credentials.json';secret.write_text('fixture-only-retained')
                members=PROVIDERS[group]
                rows={name:{'id':str(index+1)*64,'running':True}
                      for index,name in enumerate(members)}
                calls=[]
                def fail_at_build(*args,phase,**kwargs):
                    calls.append((args,phase))
                    if group=='soulseek' or 'build' in phase.lower():
                        raise ValueError('injected build failure')
                with patch.object(provider,'overlay',return_value={'services':{name:{} for name in members}}), \
                        patch('service_lifecycle.execute') as execute, \
                        patch('service_lifecycle.rows',return_value=rows), \
                        patch('provisioning_retry.run_network',side_effect=fail_at_build),patch.object(provider,'stop_pending_provider') as stop:
                    with self.assertRaisesRegex(ValueError,'injected build failure'):
                        provider.resume(i,{'COMPOSE_PROFILES':'music'},group)
                self.assertEqual(provider.state(i),{'group':group,'phase':'review'})
                self.assertEqual(read(i),{group})
                self.assertEqual(secret.read_text(),'fixture-only-retained')
                stop.assert_called_once_with(i,group)
                if group=='invidious':
                    self.assertEqual(calls[0][1],'Resume pinned companion pull')
                    self.assertEqual(calls[1][1],'Resume pinned Invidious build')

    def test_network_rotation_rolls_back_both_private_files(self):
        import json
        from pilot_media import credentials,soulseek
        with tempfile.TemporaryDirectory() as root:
            i=Path(root);(i/'data/pilot-media').mkdir(parents=True);(i/'deployment').mkdir()
            c=credentials({'username':'original_owner','password':'original-password'})
            config={'services':soulseek(i,1000,1000,c)}
            cred=i/'data/pilot-media/soulseek.json';media=i/'deployment/pilot-media.json'
            for path,value in ((cred,c),(media,config)):
                path.write_text(json.dumps(value));path.chmod(0o600)
            old=(cred.read_bytes(),media.read_bytes())
            row={'slskd':{'running':True,'id':'a'*64},'jobbi-music':{'running':True,'id':'b'*64}}
            with patch.object(provider,'overlay',return_value=config),patch.object(provider,'probe',return_value=True),patch('service_lifecycle.rows',return_value=row),patch('service_lifecycle.execute') as execute,patch.object(provider.retained,'image_id',return_value='sha256:'+'c'*64),patch('pilot_options.wait_ready',side_effect=[False,True]):
                with self.assertRaisesRegex(ValueError,'login not verified'):
                    provider.rotate_soulseek(i,{'OWNER_UID':'1000','OWNER_GID':'1000'},{'username':'new_owner','password':'new-password'})
            self.assertEqual((cred.read_bytes(),media.read_bytes()),old)
            self.assertFalse((i/'.service-config-pending.json').exists())
            self.assertEqual(execute.call_count,4)
            self.assertEqual(execute.call_args.args[-1],'slskd')

    def test_resume_already_published_provider_never_rebuilds(self):
        with tempfile.TemporaryDirectory() as root:
            i=Path(root);(i/'.private-serve.json').touch()
            provider.write(i,'soulseek','prepared')
            with patch.object(provider,'overlay',return_value={'services':{'slskd':{}}}),patch('service_lifecycle.record',return_value={'apps':[{'id':'soulseek'}]}),patch.object(provider,'publish_provider_route') as verify,patch('provisioning_retry.run_network') as network:
                result=provider.resume(i,{},'soulseek')
            self.assertEqual(result['state'],'installed')
            verify.assert_called_once_with(i,{},'soulseek')
            network.assert_not_called()
            self.assertIsNone(provider.state(i))

    def test_owner_can_pause_provider_after_interrupted_preparation(self):
        import json
        with tempfile.TemporaryDirectory() as root:
            i=Path(root)
            music={'image':'sha256:'+'a'*64,'environment':{k:'' for k in provider.MUSIC_KEYS},'overlay':{'services':{}}}
            provider.write(i,'soulseek','prepared',music=music)
            secret=i/'fixture-data';secret.write_text('retained')
            with patch.object(provider,'env',return_value={}),patch('service_lifecycle.record',return_value={'apps':[]}),patch.object(provider,'eligible',return_value=True),patch.object(provider,'stop_pending_provider') as stop,patch.object(provider,'restore_music') as restore:
                result=provider.handle(i,{'action':'pause-service-install','group':'soulseek','consent':True})
                self.assertEqual(result,{'state':'paused','group':'soulseek'})
                stop.assert_called_once_with(i,'soulseek')
                restore.assert_called_once_with(i,'soulseek')
                self.assertEqual(read(i),{'soulseek'})
                self.assertEqual(provider.state(i)['phase'],'review')
                self.assertEqual(secret.read_text(),'retained')

    def test_provider_readiness_requires_all_healthchecks_before_probe(self):
        current={n:{'running':True,'health':'healthy'} for n in PROVIDERS['invidious']}
        current['invidious']['health']='starting'
        with patch('service_lifecycle.rows',return_value=current),patch.object(provider,'probe',return_value=True) as probe:
            self.assertFalse(provider.ready(Path('/unused'),'invidious'))
            probe.assert_not_called()
            current['invidious']['health']='healthy'
            self.assertTrue(provider.ready(Path('/unused'),'invidious'))
            probe.assert_called_once()
            current['invidious-db']['running']=False
            self.assertFalse(provider.ready(Path('/unused'),'invidious'))

    def test_invidious_connection_test_does_not_follow_redirect(self):
        import urllib.error
        from unittest.mock import Mock
        client=Mock()
        client.open.side_effect=urllib.error.HTTPError('http://127.0.0.1:18091/',302,'redirect',{'Location':'https://external.example'},None)
        with patch.object(provider,'overlay',return_value={'services':{'invidious':{'ports':['127.0.0.1:18091:3000']}}}),patch('service_configuration.opener',return_value=client):
            self.assertTrue(provider.probe(Path('/unused'),'invidious'))
        client.open.assert_called_once_with('http://127.0.0.1:18091/',timeout=5)

    def test_provider_power_is_idempotent_for_rollback(self):
        row={'slskd':{'running':True,'id':'a'*64}}
        with patch('service_lifecycle.rows',return_value=row),patch('service_lifecycle.execute') as execute:
            provider._power(Path('/unused'),'soulseek',True)
        execute.assert_not_called()

    def test_provider_restore_overlay_contains_only_previous_services_and_exact_image(self):
        import json
        with tempfile.TemporaryDirectory() as root:
            i=Path(root);(i/'deployment').mkdir()
            env={k:'' for k in provider.MUSIC_KEYS};env['INVIDIOUS_URL']='disabled'
            old={'image':'sha256:'+'a'*64,'environment':env,'overlay':{'services':{}}}
            provider.write(i,'soulseek','review',music=old)
            value=provider.rollback_overlay(old)
            self.assertEqual(set(value['services']),{'jobbi-music'})
            self.assertEqual(value['services']['jobbi-music']['image'],'jobbi-provider-rollback:'+'a'*64)
            p=i/provider.ROLLBACK;p.write_text(json.dumps(value));p.chmod(0o600)
            provider.verify_rollback_overlay(i)
            value['services']['unrelated']={}
            p.write_text(json.dumps(value))
            with self.assertRaises(ValueError):provider.verify_rollback_overlay(i)

    def test_provider_failure_stops_only_selected_exact_container(self):
        i=Path('/unused');before={'slskd':{'running':True,'id':'a'*64},'jobbi-music':{'running':True,'id':'b'*64}}
        after={**before,'slskd':{**before['slskd'],'running':False}}
        with patch('service_lifecycle.rows',side_effect=[before,after]),patch.object(provider.subprocess,'run') as stop:
            provider.stop_pending_provider(i,'soulseek')
        self.assertEqual(stop.call_args.args[0],['docker','stop','--time','20','a'*64])

    def test_resume_routed_invidious_rebuilds_music_adapter(self):
        with tempfile.TemporaryDirectory() as root:
            i=Path(root);provider.write(i,'invidious','review');write(i,{'invidious'})
            config={'services':{name:{} for name in PROVIDERS['invidious']}}
            config['services']['jobbi-music']={'environment':{'JOBBI_LOCAL_INVIDIOUS':'true'}}
            with patch.object(provider,'overlay',return_value=config),patch('service_lifecycle.execute'),patch('provisioning_retry.run_network') as network,patch('pilot_options.wait_ready',return_value=True),patch.object(provider,'publish_provider_route') as publish:
                self.assertEqual(provider.resume(i,{},'invidious')['state'],'installed')
            self.assertTrue(any(c.args[0][-2:]==['build','jobbi-music'] for c in network.call_args_list))
            self.assertIn('jobbi-music',network.call_args.args[0])
            publish.assert_called_once_with(i,{},'invidious')
            self.assertEqual(read(i),set())
