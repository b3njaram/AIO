import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
import service_configuration as config

class ConfigurationTests(unittest.TestCase):
    def test_probe_cannot_follow_remote_or_nonloopback(self):
        with self.assertRaises(ValueError):
            config.local_url({'BIND_IP':'0.0.0.0','DNS_WEB_PORT':'8080'},'DNS_WEB_PORT','/')
        self.assertIsNone(config.NoRedirect().redirect_request(None,None,None,None,None,None))

    def test_connection_probe_classifies_success_login_redirect_and_failure(self):
        response=Mock(status=204)
        response.__enter__=Mock(return_value=response)
        response.__exit__=Mock(return_value=False)
        with patch.object(config,'opener') as make_opener:
            make_opener.return_value.open.return_value=response
            self.assertEqual(config.test({'BIND_IP':'127.0.0.1','MONITOR_PORT':'18090'},'monitor'),
                             {'state':'reachable','group':'monitor'})
            response.status=403
            self.assertEqual(config.test({'BIND_IP':'127.0.0.1','MONITOR_PORT':'18090'},'monitor'),
                             {'state':'login-required','group':'monitor'})
            response.status=503
            self.assertEqual(config.test({'BIND_IP':'127.0.0.1','MONITOR_PORT':'18090'},'monitor'),
                             {'state':'unreachable','group':'monitor'})
        self.assertEqual(make_opener.return_value.open.call_args.args[0],
                         'http://127.0.0.1:18090/')
    def test_nextcloud_status_requires_readiness(self):
        response=Mock(status=200)
        response.__enter__=Mock(return_value=response);response.__exit__=Mock(return_value=False)
        env={'BIND_IP':'127.0.0.1','CLOUD_PORT':'18083'}
        with patch.object(config,'opener') as opener:
            opener.return_value.open.return_value=response
            for installed,maintenance,upgrade,expected in [(False,False,False,'reachable'),(True,False,False,'reachable'),(True,True,False,'unreachable'),(True,False,True,'unreachable')]:
                response.read.return_value=json.dumps({'installed':installed,'maintenance':maintenance,'needsDbUpgrade':upgrade}).encode()
                self.assertEqual(config.test(env,'files')['state'],expected)
            response.read.return_value=b'not json'
            self.assertEqual(config.test(env,'files')['state'],'unreachable')
            response.status=404
            self.assertEqual(config.test(env,'files')['state'],'unreachable')

    def test_rollback_restores_credential_and_recreates_only_dns(self):
        with tempfile.TemporaryDirectory() as root:
            i=Path(root);env=i/'.env';old=b'DNS_PASSWORD=oldpassword123\nBIND_IP=127.0.0.1\n'
            env.write_bytes(old);env.chmod(0o600)
            execute=Mock()
            with patch.object(config,'verify_dns',side_effect=[None,ValueError('failed validation'),None]) as verify:
                with self.assertRaises(ValueError):
                    config.rotate_dns(i,{'DNS_PASSWORD':'oldpassword123'},'newpassword123',execute)
            self.assertEqual(env.read_bytes(),old)
            self.assertFalse((i/config.PENDING).exists())
            self.assertEqual(execute.call_count,2)
            self.assertEqual(execute.call_args.args[-1],'pihole')
            self.assertIn('--no-deps',execute.call_args.args)
            self.assertEqual(verify.call_args.args[-1],'oldpassword123')
    def test_failed_rollback_retains_private_journal(self):
        with tempfile.TemporaryDirectory() as root:
            i=Path(root);env=i/'.env';old=b'DNS_PASSWORD=oldpassword123\n'
            env.write_bytes(old);env.chmod(0o600)
            with patch.object(config,'verify_dns',side_effect=[None,ValueError('new failed'),ValueError('old failed')]):
                with self.assertRaises(ValueError):
                    config.rotate_dns(i,{'DNS_PASSWORD':'oldpassword123'},'newpassword123',Mock())
            self.assertEqual((i/config.PENDING).read_bytes(),old)
            self.assertEqual((i/config.PENDING).stat().st_mode&0o777,0o600)

    def test_application_configuration_validation_is_profile_specific(self):
        env={'BIND_IP':'127.0.0.1','TASK_URL':'http://127.0.0.1:18088/'}
        services={'vikunja':{
            'environment':{
                'VIKUNJA_SERVICE_ENABLEREGISTRATION':'false',
                'VIKUNJA_SERVICE_PUBLICURL':env['TASK_URL'],
            },
            'ports':[{'host_ip':'127.0.0.1','published':'18088'}],
        },'vikunja-db':{}}
        runtime={name:{'running':True,'health':'healthy','restart':'unless-stopped'}
                 for name in ('vikunja','vikunja-db')}
        self.assertEqual(config.configuration_issues(env,'tasks',services,runtime),[])
        services['vikunja']['environment']['VIKUNJA_SERVICE_ENABLEREGISTRATION']='true'
        services['vikunja']['ports'][0]['host_ip']='0.0.0.0'
        issues=config.configuration_issues(env,'tasks',services,runtime)
        self.assertEqual(issues,['non-loopback-port','security-setting'])

    def test_disabled_application_validation_checks_durable_runtime_state(self):
        services={'uptime-kuma':{'ports':[{'host_ip':'127.0.0.1'}]}}
        stopped={'uptime-kuma':{'running':False,'health':'none','restart':'unless-stopped'}}
        self.assertEqual(config.configuration_issues(
            {'BIND_IP':'127.0.0.1'},'monitor',services,stopped,{'monitor'}),[])
        running={'uptime-kuma':{**stopped['uptime-kuma'],'running':True}}
        self.assertEqual(config.configuration_issues(
            {'BIND_IP':'127.0.0.1'},'monitor',services,running,{'monitor'}),
            ['disabled-service-running'])

    def test_provider_validation_checks_credentials_privacy_and_read_only_companion(self):
        services={
            'slskd':{'environment':{
                'SLSKD_NO_HTTPS':'true','SLSKD_REMOTE_CONFIGURATION':'false',
                'SLSKD_SHARED_DIR':'/shares','SLSKD_SLSK_USERNAME':'owner',
                'SLSKD_SLSK_PASSWORD':'private','SLSKD_API_KEY':'private-key'},
                'ports':[{'host_ip':'127.0.0.1'}]},
            'invidious':{'environment':{'INVIDIOUS_CONFIG':json.dumps({
                'registration_enabled':False,'statistics_enabled':False,
                'invidious_companion':[{'private_url':'http://invidious-companion:8282/companion'}],
                'hmac_key':'private','invidious_companion_key':'private'})},
                'ports':[{'host_ip':'127.0.0.1'}]},
            'invidious-companion':{'read_only':True,'cap_drop':['ALL']},
            'invidious-db':{},
        }
        runtime={name:{'running':True,'health':'healthy','restart':'unless-stopped'}
                 for name in ('slskd','invidious','invidious-companion','invidious-db')}
        self.assertEqual(config.configuration_issues(
            {'BIND_IP':'127.0.0.1'},'soulseek',{'slskd':services['slskd']},
            {'slskd':runtime['slskd']}),[])
        self.assertEqual(config.configuration_issues(
            {'BIND_IP':'127.0.0.1'},'invidious',
            {name:services[name] for name in ('invidious','invidious-companion','invidious-db')},
            {name:runtime[name] for name in ('invidious','invidious-companion','invidious-db')}),[])
        services['slskd']['environment']['SLSKD_SLSK_PASSWORD']=''
        services['invidious']['environment']['INVIDIOUS_CONFIG']=json.dumps({
            'registration_enabled':True,'statistics_enabled':False})
        services['invidious-companion']['read_only']=False
        self.assertEqual(config.configuration_issues(
            {'BIND_IP':'127.0.0.1'},'soulseek',{'slskd':services['slskd']},
            {'slskd':runtime['slskd']}),['provider-credentials'])
        self.assertEqual(config.configuration_issues(
            {'BIND_IP':'127.0.0.1'},'invidious',
            {name:services[name] for name in ('invidious','invidious-companion','invidious-db')},
            {name:runtime[name] for name in ('invidious','invidious-companion','invidious-db')}),
            ['security-setting'])

    def test_validation_endpoint_returns_only_sanitized_issue_codes(self):
        import service_lifecycle
        from production_cutover import snapshot
        with patch.object(service_lifecycle,'checked_call',return_value=json.dumps({
                'services':{'vaultwarden':{'environment':{'SIGNUPS_ALLOWED':'true','DOMAIN':'secret-url'},
                                           'ports':[{'host_ip':'0.0.0.0'}]}}})), \
                patch('production_cutover.snapshot',return_value=[
                    {'service':'vaultwarden','running':True,'health':'healthy','restart':'unless-stopped'}]):
            result=config.validate(Path('/unused'),{
                'BIND_IP':'127.0.0.1','VAULT_DOMAIN':'private-secret'},'passwords')
        self.assertEqual(result['state'],'needs-review')
        self.assertEqual(result['issues'],['non-loopback-port','origin-setting','security-setting'])
        self.assertNotIn('secret',json.dumps(result))

    def test_nextcloud_preferences_rollback_on_partial_failure(self):
        old={'default_language':'fr','default_phone_region':None}
        new={'default_language':'es','default_phone_region':'MX'}
        with tempfile.TemporaryDirectory() as root:
            i=Path(root)
            with patch.object(config,'nextcloud_values',return_value=old),patch.object(config,'nextcloud_apply',side_effect=[ValueError('partial'),None]) as apply:
                with self.assertRaisesRegex(ValueError,'partial'):config.rotate_nextcloud(i,new)
            self.assertEqual([x.args[1] for x in apply.call_args_list],[new,old])
            self.assertFalse((i/config.PENDING).exists())

    def test_nextcloud_locale_change_keeps_unspecified_defaults(self):
        old={'default_language':'de','default_phone_region':None,'default_locale':'de_DE'}
        new={'default_language':'','default_phone_region':'','default_locale':'es_MX'}
        with tempfile.TemporaryDirectory() as root:
            i=Path(root)
            with patch.object(config,'nextcloud_values',return_value=old),patch.object(config,'nextcloud_apply') as apply:
                self.assertEqual(config.rotate_nextcloud(i,new)['state'],'settings-saved')
                apply.assert_called_once_with(i,{**old,'default_locale':'es_MX'})
            self.assertFalse((i/config.PENDING).exists())
            with self.assertRaises(ValueError):config.rotate_nextcloud(i,{**new,'default_locale':'../../wrong'})

    def test_nextcloud_recovery_refuses_unrelated_preference_changes(self):
        state={'schema':1,'group':'files','before':{'default_language':'en','default_phone_region':None},
               'after':{'default_language':'es','default_phone_region':'MX'}}
        with tempfile.TemporaryDirectory() as root:
            i=Path(root)
            with patch.object(config,'nextcloud_values',return_value={'default_language':'de','default_phone_region':'MX'}),patch.object(config,'nextcloud_apply') as apply:
                with self.assertRaises(ValueError):config.recover_nextcloud(i,state)
            apply.assert_not_called()

    def test_dns_recovery_refuses_unrelated_environment_edits(self):
        with tempfile.TemporaryDirectory() as root:
            i=Path(root);before=b'DNS_PASSWORD=original123\nOTHER=old\n'
            (i/'.env').write_bytes(b'DNS_PASSWORD=updated123\nOTHER=new\n');(i/'.env').chmod(0o600)
            from unittest.mock import Mock
            execute=Mock()
            with patch('active_instance.env',return_value={'COMPOSE_PROFILES':'dns'}):
                with self.assertRaises(ValueError):config.recover_dns(i,before,execute)
            execute.assert_not_called()

    def test_routed_dns_rotation_rolls_back_origin_and_password_transaction(self):
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as root:
            i=Path(root);state={'schema':1,'group':'dns'}
            with patch.object(config,'routed_dns_record',return_value=state),patch.object(config,'verify_dns'),patch.object(config,'apply_routed_dns',side_effect=[ValueError('failed'),None]) as apply:
                with self.assertRaisesRegex(ValueError,'failed'):
                    config.rotate_routed_dns(i,{'DNS_PASSWORD':'oldpass123456'},'newpass123456',Mock())
            self.assertEqual(apply.call_count,2)
            self.assertEqual(apply.call_args.kwargs,{'restore':True})
            self.assertFalse((i/config.PENDING).exists())

    def test_tmdb_routed_key_rollback_restores_both_private_baselines(self):
        import json
        from unittest.mock import Mock
        import service_routes as route
        with tempfile.TemporaryDirectory() as root:
            i=Path(root);(i/route.ORIGINS).mkdir()
            old='COMPOSE_PROFILES=movies\nTMDB_API_KEY=\nMOVIE_HTTPS=true\n'
            base=old.replace('MOVIE_HTTPS=true','MOVIE_HTTPS=false')
            new=old.replace('TMDB_API_KEY=','TMDB_API_KEY='+'a'*32)
            new_base=base.replace('TMDB_API_KEY=','TMDB_API_KEY='+'a'*32)
            for path,value in ((i/'.env',old),(i/route.ORIGINS/'.env',base)):
                path.write_text(value);path.chmod(0o600)
            (i/'dashboard.json').write_text('{"apps":[{"id":"movies"}]}')
            manifest={'.env':route.digest(old.encode()),'dashboard.json':route.digest((i/'dashboard.json').read_bytes())}
            route.write(i/route.ORIGINS,'manifest.json',manifest)
            plan={'movies':{'url':'https://fixture.example.ts.net:20443'}}
            journal={'instance':str(i),'host':'fixture.example.ts.net','routes':plan}
            route.write(i,route.JOURNAL,journal)
            a=Mock();a.output.return_value=json.dumps({'BackendState':'Running','Self':{'DNSName':journal['host']}});a.hostname.return_value=journal['host']
            current={'COMPOSE_PROFILES':'movies','TMDB_API_KEY':'','MOVIE_HTTPS':'true'}
            execute=Mock()
            def verify(_i,_e,key):
                if key=='a'*32:
                    self.assertEqual((i/'.env').read_text(),new)
                    self.assertEqual((i/route.ORIGINS/'.env').read_text(),new_base)
                    raise ValueError('injected backend failure')
            with patch.object(route,'check',return_value=(a,journal,manifest,{})),patch.object(route,'adapter',return_value=a),patch.object(route,'route_plan',return_value=plan),patch.object(route,'serve_status',return_value={}),patch.object(config,'verify_tmdb_runtime',side_effect=verify):
                with self.assertRaisesRegex(ValueError,'injected backend failure'):
                    config.rotate_tmdb(i,current,'a'*32,execute)
            self.assertEqual((i/'.env').read_text(),old)
            self.assertEqual((i/route.ORIGINS/'.env').read_text(),base)
            self.assertEqual(route.read(i/route.ORIGINS,'manifest.json'),manifest)
            self.assertEqual(route.read(i,route.JOURNAL),journal)
            self.assertEqual(execute.call_count,2)
            self.assertFalse((i/config.PENDING).exists())

    def test_tmdb_recovery_rejects_unrelated_env_edits(self):
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as root:
            i=Path(root)
            old='COMPOSE_PROFILES=movies\nTMDB_API_KEY=\nOTHER=original\n'
            new=old.replace('TMDB_API_KEY=','TMDB_API_KEY='+'a'*32)
            (i/'.env').write_text(new.replace('OTHER=original','OTHER=changed'));(i/'.env').chmod(0o600)
            execute=Mock()
            with self.assertRaisesRegex(ValueError,'changed outside'):
                config.apply_tmdb(i,{'schema':1,'group':'movies','old':old,'new':new},execute,restore=True)
            execute.assert_not_called()


class NativePreferenceTests(unittest.TestCase):
    def test_all_apps_return_only_fixed_boolean_values(self):
        from service_disabled import GROUPS,PROVIDERS
        for group in {*GROUPS,*PROVIDERS}:
            result=config.application_settings(group,{})
            self.assertTrue(result)
            self.assertTrue(all(type(v) is bool for v in result.values()))
        services={'backend':{'environment':{'TMDB_API_KEY':'sensitive-credential',
                                           'PROWLARR_API_KEY':'other-secret'}}}
        result=config.application_settings('movies',services)
        self.assertEqual(result,{'tmdb_configured':True,'indexer_configured':True,'private_https':False})
        self.assertNotIn('secret',str(result))

    def test_dns_preferences_validate_and_rollback(self):
        old={'dnssec':False,'privacy':0}
        new={'dnssec':True,'privacy':2}
        with tempfile.TemporaryDirectory() as root:
            i=Path(root)
            with patch('service_lifecycle.definitions',return_value={'pihole':{}}),patch.object(config,'verify_dns'),patch.object(config,'dns_preferences',side_effect=[old,new]),patch.object(config,'apply_dns_preferences',side_effect=[ValueError('partial'),None]) as apply,patch('active_instance.env',return_value={'DNS_PASSWORD':'private'}):
                with self.assertRaisesRegex(ValueError,'partial'):
                    config.rotate_dns_preferences(i,{'DNS_PASSWORD':'private'},new)
                self.assertEqual(apply.call_args.args[-1],old)
                self.assertFalse((i/config.PENDING).exists())
            for bad in ({'dnssec':True,'privacy':True},{'dnssec':'true','privacy':2},{'dnssec':True,'privacy':4},{'dnssec':True,'privacy':0,'path':'/etc/passwd'}):
                self.assertFalse(config.valid_dns_preferences(bad))

    def test_dns_recovery_refuses_unrelated_change(self):
        with tempfile.TemporaryDirectory() as root:
            i=Path(root);record={'schema':1,'group':'dns-preferences','before':{'dnssec':False,'privacy':0},'after':{'dnssec':True,'privacy':2}}
            config.atomic_write(i/config.PENDING,json.dumps(record).encode(),0o600)
            with patch.object(config,'dns_preferences',return_value={'dnssec':True,'privacy':3}),patch.object(config,'apply_dns_preferences') as apply:
                with self.assertRaises(ValueError):config.recover_dns_preferences(i,record)
                apply.assert_not_called()
            self.assertTrue((i/config.PENDING).exists())

    def test_dns_reads_only_two_typed_preferences(self):
        with patch('owner_management.call',return_value='[dns]\ndnssec=true\n[misc]\nprivacylevel=1\n[webserver.api]\npwhash="secret"\n'):
            self.assertEqual(config.dns_preferences(Path('/unused')),{'dnssec':True,'privacy':1})
