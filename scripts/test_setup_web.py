import contextlib,importlib.util,io,json,tempfile,threading,unittest,urllib.request,urllib.error
from pathlib import Path
from unittest.mock import Mock,patch
spec=importlib.util.spec_from_file_location('setup_web',Path(__file__).with_name('setup-web.py'));m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class Tests(unittest.TestCase):
    def test_local_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter=Mock();adapter.env_for.return_value={'COMPOSE_PROFILES':'music,passwords','MUSIC_ADMIN':'owner'}
            s=m.Session(Path(tmp),adapter=adapter);server=m.Server(0,s);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            def req(path,data=None,auth=True,origin=None,host=None):
                headers={}
                if auth:headers['Authorization']='Bearer '+s.token
                if host:headers['Host']=host
                if data is not None:headers.update({'Origin':origin or server.origin,'Content-Type':'application/json','X-Jobbi-Setup':'1'})
                q=urllib.request.Request(server.origin+path,headers=headers,data=None if data is None else json.dumps(data).encode())
                try:
                    with urllib.request.urlopen(q,timeout=5) as r:return r.status,json.loads(r.read())
                except urllib.error.HTTPError as e:return e.code,json.loads(e.read())
            payload={'app':'music','username':'owner','email':'owner@example.invalid','password':'fixture-password','confirm':'fixture-password'}
            try:
                self.assertEqual(req('/api/status',auth=False)[0],401)
                self.assertEqual(req('/api/status',host='evil.example')[0],403)
                self.assertEqual(req('/api/create',payload,origin='https://evil.example')[0],403)
                self.assertEqual(req('/api/create',{**payload,'app':'movies'})[0],400)
                self.assertEqual(req('/api/options',{'services':['dns'],'consent':True,'dns_password':'fixture-password'})[0],400)
                self.assertEqual(req('/api/indexers',{'action':'list'},auth=False)[0],401)
                self.assertEqual(req('/api/indexers',{'action':'list'})[0],400)
                self.assertEqual(req('/api/tailnet',{'consent':True})[0],400)
                self.assertEqual(req('/api/tailnet-status')[0],400)
                self.assertEqual(req('/api/tailnet-status',auth=False)[0],401)
                self.assertEqual(req('/api/options-recheck',{})[0],400)
                self.assertEqual(req('/api/finish-tailnet',{'consent':True,'host':'customer.example.ts.net'})[0],400)
                adapter.create.assert_not_called()
                self.assertEqual(req('/api/create',{**payload,'app':'all'})[0],200)
                adapter.create.assert_called_once_with(Path(tmp),'music','owner','owner@example.invalid','fixture-password')
                self.assertEqual(req('/api/create',payload)[0],400)
                self.assertEqual(req('/api/create',{**payload,'app':'passwords'})[0],400)
                self.assertEqual(req('/api/create',{**payload,'app':'passwords','password':'','confirm':''})[0],200)
                adapter.invite_vault.assert_called_once_with(Path(tmp),'owner@example.invalid')
                self.assertNotIn('fixture-password',json.dumps(req('/api/status')[1]))
                self.assertEqual(req('/api/finish',{})[0],200)
                self.assertEqual(req('/api/status')[0],410)
            finally:server.shutdown();server.server_close();thread.join()
    def test_tailnet_connection_independent_of_active_service_operation(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter=Mock();adapter.env_for.return_value={'COMPOSE_PROFILES':'music','MUSIC_ADMIN':'owner'}
            s=m.Session(Path(tmp),adapter=adapter);s.lan={'address':'192.168.1.168'};s.done=set(s.apps)
            result={'state':'NeedsLogin','url':'https://login.tailscale.com/a/fixture'}
            with patch.object(m.pilot_options,'tailnet_connect',return_value=result) as connect,patch.object(m.pilot_options,'tailnet_status',return_value=result):
                response=[]
                worker=threading.Thread(target=lambda:response.append(s.enroll({'consent':True})),daemon=True)
                with s.lock:  # simulate ongoing optional provisioning or provider tests
                    self.assertEqual(s.tailnet_status(),result)
                    worker.start();worker.join(2)
                    self.assertFalse(worker.is_alive(),'Tailscale blocked behind unrelated setup lock')
                self.assertEqual(response,[{'tailnet':result}])
                connect.assert_called_once()
                with self.assertRaises(ValueError):s.enroll({'consent':False})
                s.closed=True
                with self.assertRaises(ValueError):s.tailnet_status()
                with self.assertRaises(ValueError):s.enroll({'consent':True})
    def test_paired_finish_requires_owner_credentials(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter=Mock();adapter.env_for.return_value={'COMPOSE_PROFILES':'music','MUSIC_ADMIN':'owner'}
            s=m.Session(Path(tmp),adapter=adapter);s.lan={'address':'192.168.1.168','network':'192.168.1.0/24'};s.done=set(s.apps)
            with patch('owner_console.enabled',return_value=False),patch('pilot_tailnet.finish') as finish:
                with self.assertRaisesRegex(ValueError,'Owner Tools'):s.finish_tailnet({'consent':True,'host':'customer.example.ts.net'})
                finish.assert_not_called()
            self.assertFalse(s.closed)
    def test_pairing_banner_uses_current_https_identity_and_live_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter=Mock();adapter.env_for.return_value={'COMPOSE_PROFILES':'music','MUSIC_ADMIN':'owner'}
            s=m.Session(Path(tmp),adapter=adapter)
            s.lan={'fingerprint':'synthetic-fingerprint'}
            out=io.StringIO()
            with contextlib.redirect_stdout(out):m.pairing_banner(s,'https://192.168.1.200:18080')
            self.assertIn('https://192.168.1.200:18080',out.getvalue())
            self.assertIn('synthetic-fingerprint',out.getvalue())
            self.assertIn(s.token,out.getvalue())
    def test_rotate_only_expired_unfinished_paired_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter=Mock();adapter.env_for.return_value={'COMPOSE_PROFILES':'music','MUSIC_ADMIN':'owner'}
            s=m.Session(Path(tmp),adapter=adapter)
            self.assertEqual(m.expired_exit(s,True),0)
            s.lan={'address':'192.168.1.168'}
            self.assertEqual(m.expired_exit(s,False),0)
            self.assertEqual(m.expired_exit(s,True),75)
            (s.instance/'.pilot-lan-client.json').write_text('{}')
            self.assertEqual(m.expired_exit(s,True),0)
if __name__=='__main__':unittest.main()


