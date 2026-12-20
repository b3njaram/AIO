import importlib.util,unittest
from pathlib import Path
spec=importlib.util.spec_from_file_location('repair',Path(__file__).with_name('repair-owner-access.py'))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class Tests(unittest.TestCase):
    def test_only_adds_owner_route_and_preserves_pairing(self):
        addr='192.168.1.166';client='192.168.1.20'
        before=m.gateway.config(addr,client,{'dns'},False,True)
        after=m.add_owner_route(before,addr,client)
        self.assertIn('listen '+addr+':18093 ssl;',after)
        self.assertIn('proxy_pass http://127.0.0.1:18093;',after)
        self.assertEqual(after.count('allow '+client+';'),before.count('allow '+client+';')+1)
        self.assertEqual(after.count('deny all;'),before.count('deny all;')+1)
        self.assertTrue(after.startswith(before.rstrip()[:-1]))
        self.assertEqual(m.add_owner_route(after,addr,client),after)
    def test_rejects_changed_pairing_or_conflicting_owner_route(self):
        before=m.gateway.config('192.168.1.166','192.168.1.20')
        with self.assertRaises(ValueError):m.add_owner_route(before,'192.168.1.166','192.168.1.21')
        with self.assertRaises(ValueError):m.add_owner_route(before.replace('18081','18093'),'192.168.1.166','192.168.1.20')
