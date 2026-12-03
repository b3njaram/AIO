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
