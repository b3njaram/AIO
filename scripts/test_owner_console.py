import tempfile,unittest,os
from pathlib import Path
from unittest.mock import patch
from owner_console import tmdb_env,allowed_host,valid_token,create_code,enabled
class OwnerTests(unittest.TestCase):
    def test_exact_env_change(self):
        before=b'OTHER=secret\nTMDB_API_KEY=\nLAST=unchanged\n'
        key='a'*32
        self.assertEqual(tmdb_env(before,key),b'OTHER=secret\nTMDB_API_KEY='+key.encode()+b'\nLAST=unchanged\n')
        for invalid in ('abc','a'*32+'\nOTHER=x'):
            with self.assertRaises(ValueError):tmdb_env(before,invalid)
        with self.assertRaises(ValueError):tmdb_env(before+b'TMDB_API_KEY=\n',key)
    def test_host(self):
        for host in ('192.168.1.171:18093','machine.example.ts.net:19455'):self.assertTrue(allowed_host(host))
        for host in ('evil.example:18093','8.8.8.8:18093','localhost:18093','a.ts.net','machine.example.ts.net.evil:19455'):self.assertFalse(allowed_host(host))
    def test_token_not_stored_in_plaintext(self):
        with tempfile.TemporaryDirectory() as tmp,patch('owner_console.environment'):
            i=Path(tmp);code=create_code(i)
            self.assertTrue(enabled(i));self.assertTrue(valid_token(i,code));self.assertFalse(valid_token(i,'b'*43))
            self.assertNotIn(code,(i/'.owner-console.json').read_text())
            with self.assertRaises(ValueError):create_code(i)

class OwnerSessionTests(unittest.TestCase):
    def setUp(self):
        from owner_auth import Sessions
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.i=Path(self.tmp.name)
        with patch('owner_console.environment'):
            self.code=create_code(self.i)
        self.now=1000
        self.sessions=Sessions(self.i,clock=lambda:self.now)

    def test_bootstrap_rotation_and_session_renewal(self):
        from owner_auth import AuthError, SESSION_IDLE
        initial=self.sessions.login('owner',self.code)
        self.assertTrue(initial['setup_required'])
        with self.assertRaises(AuthError):self.sessions.info(initial['token'],require_ready=True)
        with self.assertRaises(ValueError):self.sessions.change(initial['token'],'owner',self.code)
        fresh=self.sessions.change(initial['token'],'benjamin','my-new-password-123')
        self.assertFalse(fresh['setup_required'])
        self.assertTrue(enabled(self.i))
        self.assertFalse(valid_token(self.i,self.code))
        self.assertNotIn('my-new-password-123',(self.i/'.owner-console.json').read_text())
        self.assertEqual((self.i/'.owner-console.json').stat().st_mode&0o777,0o600)
        with self.assertRaises(AuthError):self.sessions.info(initial['token'])
        with self.assertRaises(AuthError):self.sessions.login('owner',self.code)
        with self.assertRaises(AuthError):self.sessions.info(self.code)
        self.assertEqual(self.sessions.info(fresh['token'],True)['username'],'benjamin')
        self.now+=SESSION_IDLE-1
        self.sessions.info(fresh['token'],True)
        self.now+=SESSION_IDLE
        with self.assertRaises(AuthError):self.sessions.info(fresh['token'])
        token=self.sessions.login('benjamin','my-new-password-123')['token']
        self.sessions.logout(token)
        with self.assertRaises(AuthError):self.sessions.info(token)

    def test_legacy_random_code_migrates_without_reset(self):
        import hashlib,json
        from owner_auth import record
        p=self.i/'.owner-console.json'
        p.write_text(json.dumps({'sha256':hashlib.sha256(self.code.encode()).hexdigest()}))
        self.assertTrue(self.sessions.login('owner',self.code)['setup_required'])
        row=record(self.i)
        self.assertTrue(row['bootstrap']);self.assertNotIn('sha256',row)
        self.assertEqual(len(row['salt']),32)
        self.assertTrue(self.sessions.login('propietario',self.code)['setup_required'])

    def test_spanish_initial_username_only_until_rotation(self):
        from owner_auth import AuthError
        initial=self.sessions.login('propietario',self.code)
        self.assertTrue(initial['setup_required'])
        self.sessions.change(initial['token'],'benjamin','my-new-password-123')
        with self.assertRaises(AuthError):self.sessions.login('propietario','my-new-password-123')
        self.assertFalse(self.sessions.login('benjamin','my-new-password-123')['setup_required'])
    def test_rate_limit_and_credential_change_revokes_other_sessions(self):
        from owner_auth import AuthError
        for _ in range(5):
            with self.assertRaises(AuthError):self.sessions.login('owner','wrong')
        with self.assertRaises(AuthError):self.sessions.login('owner',self.code)
        self.now+=61
        one=self.sessions.login('owner',self.code)['token']
        two=self.sessions.login('owner',self.code)['token']
        new=self.sessions.change(one,'owner','personal-password-123')['token']
        with self.assertRaises(AuthError):self.sessions.info(two)
        with self.assertRaises(AuthError):self.sessions.info(one)
        self.assertFalse(self.sessions.info(new,True)['setup_required'])

    def test_local_reset_invalidates_existing_sessions(self):
        from owner_console import reset_code
        from owner_auth import AuthError
        new=self.sessions.change(self.sessions.login('owner',self.code)['token'],'owner','personal-password-123')['token']
        with patch('owner_console.environment'):
            reset=reset_code(self.i)
        with self.assertRaises(AuthError):self.sessions.info(new)
        with self.assertRaises(AuthError):self.sessions.login('owner','personal-password-123')
        self.assertTrue(self.sessions.login('owner',reset)['setup_required'])

    def test_real_http_handler_requires_session_and_private_origin(self):
        import http.client,http.server,json,threading
        from owner_console import Handler
        server=http.server.ThreadingHTTPServer(('127.0.0.1',0),Handler)
        server.instance=self.i;server.sessions=self.sessions
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        def stop():
            server.shutdown();server.server_close();thread.join()
        self.addCleanup(stop)
        host='192.168.1.214:18093'
        def req(path,data,token=None,origin='https://'+host):
            c=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
            h={'Host':host,'Origin':origin,'X-Jobbi-Owner':'1','Content-Type':'application/json'}
            if token:h['Authorization']='Bearer '+token
            try:
                c.request('POST',path,json.dumps(data),h)
                r=c.getresponse();return r.status,json.loads(r.read())
            finally:c.close()
        with patch('owner_console.operate',return_value={'ok':True}) as operation:
            self.assertEqual(req('/api/action',{'action':'status'},self.code)[0],401)
            login={'action':'login','username':'owner','password':self.code}
            self.assertEqual(req('/api/auth',login,origin='https://evil.test')[0],403)
            status,initial=req('/api/auth',login);self.assertEqual(status,200)
            self.assertEqual(req('/api/action',{'action':'status'},initial['token'])[0],401)
            operation.assert_not_called()
            status,new=req('/api/auth',{'action':'change','username':'owner','password':'new-password-1234'},initial['token'])
            self.assertEqual(status,200)
            self.assertEqual(req('/api/auth',{'action':'session'},new['token'])[0],200)
            self.assertEqual(req('/api/action',{'action':'status'},new['token']),(200,{'ok':True}))
            self.assertEqual(req('/api/auth',{'action':'logout'},new['token'])[0],200)
            self.assertEqual(req('/api/action',{'action':'status'},new['token'])[0],401)
