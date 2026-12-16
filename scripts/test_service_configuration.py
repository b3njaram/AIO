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
