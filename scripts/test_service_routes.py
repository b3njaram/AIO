import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
import service_routes as route
from service_disabled import read as disabled, write as set_disabled

class RouteTests(unittest.TestCase):
    def setUp(self):
        self.host='home.example.ts.net'
        self.dashboard={'port':19443,'target':'http://127.0.0.1:8080','url':'https://home.example.ts.net:19443'}
        self.monitor={'port':19449,'target':'http://127.0.0.1:8081','url':'https://home.example.ts.net:19449'}
        self.full={'dashboard':self.dashboard,'monitor':self.monitor}
        self.small={'dashboard':self.dashboard}
    def test_only_selected_route_is_removed_and_restored(self):
        a=route.adapter()
        active=dict(self.full)
        def status():
            return {'TCP':{str(r['port']):{'HTTPS':True} for r in active.values()},
                    'Web':{self.host+':'+str(r['port']):{'Handlers':{'/':{'Proxy':r['target']}}} for r in active.values()}}
        def run(command,**kw):
            if command[-1]=='off':active.pop('monitor')
            else:active['monitor']=self.monitor
        with patch.object(route,'serve_status',side_effect=status),patch.object(route.subprocess,'run',side_effect=run) as cmd:
            route.reconcile(a,self.host,self.full,self.small)
            route.reconcile(a,self.host,self.small,self.full)
        self.assertEqual(cmd.call_args_list[0].args[0],['tailscale','serve','--https=19449','off'])
        self.assertEqual(cmd.call_args_list[1].args[0],['tailscale','serve','--bg','--https=19449','http://127.0.0.1:8081'])
        self.assertEqual(active,self.full)
    def test_provider_route_plan_uses_only_selected_private_provider(self):
        i=Path('/instance')
        before={'instance':str(i),'host':self.host,'routes':{
            'dashboard':{'port':19443},'music':{'port':19444}}}
        e={'BIND_IP':'127.0.0.1','DASH_PORT':'18080','MUSIC_PORT':'18081'}
        invidious=route.route_plan(i,e,{'apps':[{'id':'music'},{'id':'invidious'}]},
                                   before,route.adapter())
        self.assertEqual(invidious['invidious']['url'],
                         'https://home.example.ts.net:19453')
        self.assertNotIn('soulseek',invidious)
        soulseek=route.route_plan(i,e,{'apps':[{'id':'music'},{'id':'soulseek'}]},
                                  before,route.adapter())
        self.assertEqual(soulseek['soulseek']['url'],
                         'https://home.example.ts.net:19454')
        self.assertNotIn('invidious',soulseek)
    def test_public_funnel_refused_before_mutation(self):
        a=route.adapter()
        with patch.object(route,'serve_status',return_value={'AllowFunnel':{'public':True}}),patch.object(route.subprocess,'run') as cmd:
            with self.assertRaises(ValueError):
                route.reconcile(a,self.host,self.full,self.small)
            cmd.assert_not_called()
    def test_failed_launcher_write_restores_routes_and_running_state(self):
        with tempfile.TemporaryDirectory() as root:
            i=Path(root);(i/route.ORIGINS).mkdir()
            cfg={'apps':[{'id':'monitor','url':self.monitor['url']}]}
            baseline={'apps':[{'id':'monitor'}]}
            before={'instance':str(i),'host':self.host,'routes':self.full}
            (i/'dashboard.json').write_text('{}')
            power=Mock();publish=Mock(side_effect=[ValueError('publish failed'),None])
            with patch.object(route,'check',return_value=(Mock(),before,{'.env':'x'},baseline)),patch.object(route,'desired',return_value=({'apps':[]},self.small)),patch.object(route,'reconcile') as reconcile,patch.object(route,'verify_backends'),patch('service_lifecycle.rows',return_value={'uptime-kuma':{'id':'a'*64}}):
                with self.assertRaises(ValueError):
                    route.transition(i,{},cfg,'monitor',False,[],power,publish)
            self.assertEqual([c.args[0] for c in power.call_args_list],[False,True])
            self.assertEqual(disabled(i),set())
            self.assertEqual(reconcile.call_args.args[2:],(self.small,self.full))
            self.assertFalse((i/route.PENDING).exists())

    def recovery_fixture(self, i):
        (i/route.ORIGINS).mkdir(mode=0o700)
        env=(f'INSTANCE_DIR={i}\nCOMPOSE_PROJECT_NAME=jobbi-{i.name}\n'
             'OWNER_UID=1000\nOWNER_GID=1000\nBIND_IP=127.0.0.1\nCOMPOSE_PROFILES=monitor\n').encode()
        (i/'.env').write_bytes(env);(i/'.env').chmod(0o600)
        cfg={'apps':[{'id':'monitor','url':self.monitor['url']}]}
        proposed={'apps':[]}
        (i/'dashboard.json').write_text(json.dumps(cfg,indent=2)+'\n')
        (i/'dashboard.json').chmod(0o644)
        baseline={'apps':[{'id':'monitor'}]}
        before={'instance':str(i),'host':self.host,'routes':self.full}
        manifest={'.env':hashlib.sha256(env).hexdigest(),
                  'dashboard.json':hashlib.sha256((json.dumps(cfg,indent=2)+'\n').encode()).hexdigest()}
        route.write(i/route.ORIGINS,'dashboard.json',baseline)
        route.write(i/route.ORIGINS,'manifest.json',manifest)
        route.write(i,route.JOURNAL,before)
        route.write(i,route.PENDING,{'schema':1,'group':'monitor','before':before,
            'target':self.small,'dashboard':cfg,'baseline':baseline,'manifest':manifest,
            'disabled':[],'containers':{'uptime-kuma':'a'*64}})
        set_disabled(i,{'monitor'})
        adapter=Mock()
        adapter.output.return_value=json.dumps({'BackendState':'Running','Self':{'DNSName':self.host}})
        adapter.hostname.side_effect=lambda value:value.rstrip('.')
        return cfg,proposed,baseline,before,manifest,adapter

    def test_provider_rollback_checks_only_previous_exact_routes(self):
        import service_provider as provider
        with tempfile.TemporaryDirectory() as root:
            i=Path(root)/'home';i.mkdir()
            cfg,_,_,before,_,a=self.recovery_fixture(i)
            (i/route.PENDING).unlink()
            music={'image':'sha256:'+'a'*64,'environment':{k:'' for k in provider.MUSIC_KEYS},'overlay':{'services':{}}}
            provider.write(i,'soulseek','prepared',music=music)
            # Deliberately incomplete provider preparation must not block
            # checking the old route journal for a safe rollback.
            (i/'data/pilot-media').mkdir(parents=True)
            e={}
            with patch.object(route,'route_plan',return_value=before['routes']),patch.object(route,'serve_status',return_value={}):
                route.check(i,e,cfg,a,provider_recovery_group='soulseek')
                a.verify_config.assert_called_once_with({},before['routes'],before['host'])
                with self.assertRaises(ValueError):route.check(i,e,cfg,a,provider_recovery_group='invidious')
                with self.assertRaises(ValueError):route.check(i,e,{'apps':[{'id':'soulseek'}]},a,provider_recovery_group='soulseek')

    def test_interrupted_route_transition_recovers_exact_prior_state(self):
        with tempfile.TemporaryDirectory() as root:
            i=Path(root)/'home';i.mkdir()
            cfg,proposed,baseline,before,manifest,a=self.recovery_fixture(i)
            stopped={'uptime-kuma':{'id':'a'*64,'running':False}}
            running={'uptime-kuma':{'id':'a'*64,'running':True}}
            with patch.object(route,'adapter',return_value=a),patch.object(
                    route,'desired',return_value=(proposed,self.small)),patch.object(
                    route,'reconcile') as reconcile,patch.object(route,'verify_backends'),patch(
                    'service_lifecycle.rows',side_effect=[stopped,running]),patch(
                    'service_lifecycle.definitions',return_value={'uptime-kuma':{}}),patch(
                    'service_lifecycle.dependency_check'),patch(
                    'service_lifecycle.execute') as execute,patch(
                    'service_lifecycle.publish') as publish:
                self.assertEqual(route.recover_pending(i),{'state':'recovered','group':'monitor'})
            execute.assert_called_once_with(i,'start','uptime-kuma',timeout=180)
            reconcile.assert_called_once_with(a,self.host,{**self.full},{**self.full})
            publish.assert_not_called()
            self.assertFalse((i/route.PENDING).exists())
            self.assertEqual(disabled(i),set())
            self.assertEqual(route.read(i,route.JOURNAL),before)
            self.assertEqual(route.read(i/route.ORIGINS,'dashboard.json'),baseline)
            self.assertEqual(route.read(i/route.ORIGINS,'manifest.json'),manifest)

    def test_failed_route_recovery_fails_closed_and_keeps_journal(self):
        with tempfile.TemporaryDirectory() as root:
            i=Path(root)/'home';i.mkdir()
            cfg,proposed,baseline,before,manifest,a=self.recovery_fixture(i)
            stopped={'uptime-kuma':{'id':'a'*64,'running':False}}
            running={'uptime-kuma':{'id':'a'*64,'running':True}}
            with patch.object(route,'adapter',return_value=a),patch.object(
                    route,'desired',return_value=(proposed,self.small)),patch.object(
                    route,'reconcile',side_effect=[ValueError('route unavailable'),None]) as reconcile,patch.object(
                    route,'verify_backends'),patch(
                    'service_lifecycle.rows',side_effect=[stopped,running,running,stopped]),patch(
                    'service_lifecycle.definitions',return_value={'uptime-kuma':{}}),patch(
                    'service_lifecycle.dependency_check'),patch(
                    'service_lifecycle.execute') as execute,patch(
                    'service_lifecycle.publish') as publish:
                with self.assertRaisesRegex(ValueError,'route unavailable'):
                    route.recover_pending(i)
            self.assertTrue((i/route.PENDING).exists())
            self.assertEqual(disabled(i),{'monitor'})
            self.assertEqual(execute.call_args.args[1:4],('stop','--timeout','20'))
            publish.assert_called_once_with(i,proposed)
            self.assertEqual(reconcile.call_count,2)

    def test_private_route_requires_owner_onboarding(self):
        with tempfile.TemporaryDirectory() as root:
            with patch('account_progress.read',return_value={}):
                with self.assertRaises(ValueError):route.require_onboarded(Path(root),'photos')
                with self.assertRaises(ValueError):route.require_onboarded(Path(root),'passwords')
            with patch('account_progress.read',return_value={'photos':'verified'}):
                route.require_onboarded(Path(root),'photos')

    def dns_env_fixture(self,i):
        (i/route.ORIGINS).mkdir()
        old='COMPOSE_PROFILES=monitor\nDNS_PASSWORD=old123456789\nDNS_LISTEN_PORT=53\nMUSIC_HTTPS=true\n'
        base=old.replace('MUSIC_HTTPS=true','MUSIC_HTTPS=false')
        values={'COMPOSE_PROFILES':'dns,monitor','DNS_PASSWORD':'new123456789','DNS_LISTEN_PORT':'1053'}
        new=route._dns_profile_patch(old,values)
        new_base=route._dns_profile_patch(base,values)
        cfg={'apps':[{'id':'monitor'}]}
        (i/'dashboard.json').write_text(json.dumps(cfg))
        manifest={'.env':route.digest(old.encode()),'dashboard.json':route.digest((i/'dashboard.json').read_bytes())}
        for path,value in ((i/'.env',new),(i/route.ORIGINS/'.env',base)):
            path.write_text(value);path.chmod(0o600)
        route.write(i/route.ORIGINS,'manifest.json',manifest)
        before={'instance':str(i),'host':self.host,'routes':self.full}
        route.write(i,route.JOURNAL,before)
        state={'group':'dns','routed':True,'profiles':['monitor'],'route_env':{
            'old':old,'new':new,'base':base,'new_base':new_base,'manifest':manifest}}
        a=Mock();a.output.return_value=json.dumps({'BackendState':'Running','Self':{'DNSName':self.host}});a.hostname.return_value=self.host
        return state,a,new,new_base

    def test_routed_dns_profile_resume_repairs_manifest_without_overwriting_other_origins(self):
        with tempfile.TemporaryDirectory() as root:
            i=Path(root);state,a,new,new_base=self.dns_env_fixture(i)
            with patch.object(route,'adapter',return_value=a),patch.object(route,'route_plan',return_value=self.full),patch.object(route,'serve_status',return_value={}),patch('service_lifecycle.save') as save:
                route.reconcile_dns_install_env(i,state)
            self.assertIsNone(state['route_env'])
            self.assertEqual((i/'.env').read_text(),new)
            self.assertEqual((i/route.ORIGINS/'.env').read_text(),new_base)
            self.assertIn('MUSIC_HTTPS=false',new_base)
            self.assertEqual(route.read(i/route.ORIGINS,'manifest.json')['.env'],route.digest(new.encode()))
            save.assert_called_once()

    def test_routed_dns_origin_resume_rejects_unrelated_edits(self):
        with tempfile.TemporaryDirectory() as root:
            i=Path(root);state,a,new,new_base=self.dns_env_fixture(i)
            (i/'.env').write_text(new.replace('MUSIC_HTTPS=true','MUSIC_HTTPS=false'))
            with patch.object(route,'adapter') as adapter:
                with self.assertRaisesRegex(ValueError,'changed outside'):
                    route.reconcile_dns_install_env(i,state)
            adapter.assert_not_called()

    def test_native_profile_fields_do_not_change_unrelated_origins(self):
        base='COMPOSE_PROFILES=monitor\nTASK_URL=http://127.0.0.1:8010/\nTASK_REGISTRATION=false\nMUSIC_HTTPS=false\n'
        current=base.replace('MUSIC_HTTPS=false','MUSIC_HTTPS=true')
        for group in ('photos','files','monitor','tasks'):
            selected='monitor,'+group
            values,baseline=route.profile_values(group,{'COMPOSE_PROFILES':selected},
                    {'tasks':{'url':'https://private.example.test:444'}})
            actual=route._profile_patch(current,values)
            rollback=route._profile_patch(base,baseline)
            self.assertIn('MUSIC_HTTPS=true',actual)
            self.assertIn('MUSIC_HTTPS=false',rollback)
            self.assertIn('COMPOSE_PROFILES='+selected,actual)
            self.assertIn('COMPOSE_PROFILES='+selected,rollback)
            self.assertIn('TASK_URL=http://127.0.0.1:8010/',rollback)
            if group=='tasks':
                self.assertIn('TASK_URL=https://private.example.test:444/',actual)
                self.assertIn('TASK_REGISTRATION=false',actual)
            else:self.assertIn('TASK_URL=http://127.0.0.1:8010/',actual)

    def test_staged_origin_values_are_scoped_and_do_not_erase_rollback_credentials(self):
        target={'passwords':{'url':'https://private.example.test:444'}}
        self.assertEqual(route.staged_values('origin','music',{},target),({'MUSIC_HTTPS':'true'},{}))
        self.assertEqual(route.staged_values('origin','movies',{},target),({'MOVIE_HTTPS':'true'},{}))
        current,baseline=route.staged_values('origin','passwords',{},target)
        self.assertEqual(current,{'VAULT_DOMAIN':target['passwords']['url'],'VAULT_ADMIN_TOKEN':''})
        self.assertEqual(baseline,{})
        base='VAULT_ADMIN_TOKEN=only-local-admin\nVAULT_DOMAIN=http://127.0.0.1:8000\nMUSIC_HTTPS=false\n'
        self.assertEqual(route._profile_patch(base,baseline),base)
        self.assertIn('VAULT_ADMIN_TOKEN=\n',route._profile_patch(base,current))
        self.assertIn('MUSIC_HTTPS=false',route._profile_patch(base,current))
        with self.assertRaises(ValueError):route.staged_values('origin','monitor',{},target)
        with self.assertRaises(ValueError):route.staged_values('key','movies',{'PROWLARR_API_KEY':'invalid'},target)
        self.assertEqual(route.staged_values('key','movies',{'PROWLARR_API_KEY':'k'*32},target),
                         ({'PROWLARR_API_KEY':'k'*32},{'PROWLARR_API_KEY':'k'*32}))

    def test_staged_music_origin_recovery_requires_account_and_preserves_baseline(self):
        with tempfile.TemporaryDirectory() as root:
            i=Path(root);state,a,_,_=self.dns_env_fixture(i)
            before='COMPOSE_PROFILES=monitor,music\nMUSIC_HTTPS=false\nMOVIE_HTTPS=true\n'
            after=before.replace('MUSIC_HTTPS=false','MUSIC_HTTPS=true')
            base=before.replace('MOVIE_HTTPS=true','MOVIE_HTTPS=false')
            for path,value in ((i/'.env',after),(i/route.ORIGINS/'.env',base)):
                path.write_text(value);path.chmod(0o600)
            manifest=route.read(i/route.ORIGINS,'manifest.json')
            manifest['.env']=route.digest(before.encode())
            route.write(i/route.ORIGINS,'manifest.json',manifest)
            state.update(group='music',phase='onboarding',route_env={
                'old':before,'new':after,'base':base,'new_base':base,
                'manifest':manifest,'mode':'origin'})
            with patch.object(route,'adapter',return_value=a),patch.object(route,'route_plan',return_value=self.full),patch.object(route,'serve_status',return_value={}),patch('service_lifecycle.save'),patch('service_lifecycle.account_status',return_value={}):
                with self.assertRaisesRegex(ValueError,'Verify owner setup'):
                    route.reconcile_dns_install_env(i,state)
            self.assertIsNotNone(state['route_env'])
            with patch.object(route,'adapter',return_value=a),patch.object(route,'route_plan',return_value=self.full),patch.object(route,'serve_status',return_value={}),patch('service_lifecycle.save'),patch('service_lifecycle.account_status',return_value={'music':'verified'}):
                route.reconcile_dns_install_env(i,state)
            self.assertIsNone(state['route_env'])
            self.assertEqual((i/'.env').read_text(),after)
            self.assertEqual((i/route.ORIGINS/'.env').read_text(),base)
            self.assertEqual(route.read(i/route.ORIGINS,'manifest.json')['.env'],route.digest(after.encode()))
