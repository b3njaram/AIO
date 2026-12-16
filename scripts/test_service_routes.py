import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
import service_routes as route
from service_disabled import read as disabled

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
            with patch.object(route,'check',return_value=(Mock(),before,{'.env':'x'},baseline)),patch.object(route,'desired',return_value=({'apps':[]},self.small)),patch.object(route,'reconcile') as reconcile,patch.object(route,'verify_backends'):
                with self.assertRaises(ValueError):
                    route.transition(i,{},cfg,'monitor',False,[],power,publish)
            self.assertEqual([c.args[0] for c in power.call_args_list],[False,True])
            self.assertEqual(disabled(i),set())
            self.assertEqual(reconcile.call_args.args[2:],(self.small,self.full))
            self.assertFalse((i/route.PENDING).exists())
