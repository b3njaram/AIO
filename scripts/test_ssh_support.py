import unittest
from unittest.mock import patch
from pathlib import Path
import ssh_support as m
class Tests(unittest.TestCase):
    def config(self):return {'relay':'relay.example.com','relay_user':'device_a','relay_port':22,'forward_port':23456,'support_user':'support'}
    def test_config_and_tunnel_scope(self):
        c=m.validate(self.config())
        with patch.object(m,'files',return_value=(Path('/private/key'),Path('/private/known'))):
            args=m.command(Path('/private'),c)
        self.assertIn('127.0.0.1:23456:127.0.0.1:17995',args)
        self.assertIn('StrictHostKeyChecking=yes',args)
        self.assertIn('ExitOnForwardFailure=yes',args)
        self.assertIn('-N',args)
        self.assertNotIn('0.0.0.0:23456:127.0.0.1:17995',args)
    def test_reject_bad_config(self):
        for key,value in [('relay','-oProxyCommand=bad'),('relay_user','root'),('support_user','root'),('forward_port',22),('relay_port',True)]:
            with self.subTest(key=key),self.assertRaises(ValueError):m.validate({**self.config(),key:value})
    def test_no_grant_without_consent(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d,patch.object(m.fleet_agent,'identity'),patch.object(m,'configured',return_value=self.config()),patch.object(m.subprocess,'run') as run:
            with self.assertRaises(ValueError):m.operate(Path(d),{'action':'start','minutes':30,'consent':False})
            run.assert_not_called()
