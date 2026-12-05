import unittest
from unittest.mock import patch
import standing_support as m
from test_provision_ssh_support import pub

class Tests(unittest.TestCase):
    def test_policy_requires_existing_diagnostic_listener(self):
        original='PermitRootLogin no\nPasswordAuthentication no\nListenAddress 127.0.0.1\nPermitTTY no\nForceCommand '+str(m.ROOT/'report.sh')+'\nAllowTcpForwarding no\n'
        cfg,keys=m.replace_policy(original,'restrict '+pub(1)+'\n')
        self.assertIn('PermitRootLogin no\n',cfg)
        self.assertIn('ListenAddress 127.0.0.1\n',cfg)
        self.assertIn('PasswordAuthentication no\n',cfg)
        self.assertIn('AllowTcpForwarding no\n',cfg)
        self.assertIn('PermitTTY yes\n',cfg)
        self.assertNotIn('ForceCommand',cfg)
        self.assertEqual(keys,'restrict,pty '+pub(1)+'\n')
        with self.assertRaises(ValueError):m.replace_policy(cfg,keys)
        with self.assertRaises(ValueError):m.replace_policy(original,'restrict '+pub(1)+'\nrestrict '+pub(2))
    def test_root_worker_refused(self):
        with patch.object(m.os,'geteuid',return_value=0):
            with self.assertRaises(ValueError):m.worker()
