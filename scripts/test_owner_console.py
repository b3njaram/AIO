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
