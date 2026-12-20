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
    def test_cloudflare_proxy(self):
        c=m.validate({**self.config(),'transport':'cloudflare'})
        with patch.object(m,'files',return_value=(Path('/private/key'),Path('/private/known'))),patch.object(Path,'is_file',return_value=True):
            args=m.command(Path('/private'),c)
            self.assertIn('ProxyCommand=/usr/bin/cloudflared access ssh --hostname relay.example.com',args)
            self.assertIn('StrictHostKeyChecking=yes',args)
            self.assertIn('127.0.0.1:23456:127.0.0.1:17995',args)
        with patch.object(m,'files',return_value=(Path('/private/key'),Path('/private/known'))),patch.object(Path,'is_file',return_value=False):
            with self.assertRaises(ValueError):m.command(Path('/private'),c)
        with self.assertRaises(ValueError):m.validate({**self.config(),'transport':'arbitrary-command'})
    def test_reject_bad_config(self):
        for key,value in [('relay','-oProxyCommand=bad'),('relay_user','root'),('support_user','root'),('forward_port',22),('relay_port',True)]:
            with self.subTest(key=key),self.assertRaises(ValueError):m.validate({**self.config(),key:value})
    def test_no_grant_without_consent(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d,patch.object(m.fleet_agent,'identity'),patch.object(m,'configured',return_value=self.config()),patch.object(m.subprocess,'run') as run:
            with self.assertRaises(ValueError):m.operate(Path(d),{'action':'start','minutes':30,'consent':False})
            run.assert_not_called()

    def test_stop_local_even_when_reporting_unavailable(self):
        import tempfile,http.client
        with tempfile.TemporaryDirectory() as d,patch.object(m.fleet_agent,'identity'),patch.object(m,'configured',return_value=self.config()),patch.object(m,'stop_unit') as stop,patch.object(m,'report',side_effect=http.client.HTTPException),patch.object(m,'unit_active',return_value=False):
            self.assertEqual(m.operate(Path(d),{'action':'stop'})['state'],'ready');stop.assert_called_once()
    def test_receiver_failure_stops_worker(self):
        import tempfile,socket
        from unittest.mock import MagicMock
        conn=MagicMock();conn.__enter__.return_value.recv.return_value=b'SSH-2.0-fixture'
        with tempfile.TemporaryDirectory() as d,patch.object(m.fleet_agent,'identity'),patch.object(m,'configured',return_value=self.config()),patch.object(m.fleet_agent,'read',return_value={'state':'enabled'}),patch.object(m,'unit_active',side_effect=[False,True]),patch.object(socket,'create_connection',return_value=conn),patch.object(m,'command',return_value=['ssh']),patch.object(m.subprocess,'run') as run,patch.object(m,'stop_unit') as stop,patch.object(m,'report',side_effect=ValueError('receiver rejected')):
            with self.assertRaises(ValueError):m.operate(Path(d),{'action':'start','minutes':30,'consent':True})
            self.assertIn('--property=RuntimeMaxSec=1800s',run.call_args.args[0]);stop.assert_called_once();self.assertFalse((Path(d)/m.STATE).exists())


    def test_reconnect_reuses_standing_grant_only(self):
        import tempfile,standing_support,backup_drive_client
        with tempfile.TemporaryDirectory() as d,patch.object(m.fleet_agent,'identity'),patch.object(m,'configured',return_value=self.config()),patch.object(standing_support,'enabled',return_value=False),patch.object(backup_drive_client,'call') as call:
            with self.assertRaisesRegex(ValueError,'Standing authorization'):m.operate(Path(d),{'action':'standing-reconnect','consent':True})
            call.assert_not_called()
        with tempfile.TemporaryDirectory() as d,patch.object(m.fleet_agent,'identity'),patch.object(m,'configured',return_value=self.config()),patch.object(standing_support,'enabled',return_value=True),patch.object(backup_drive_client,'call') as call,patch.object(m,'state',return_value={'state':'standing'}):
            self.assertEqual(m.operate(Path(d),{'action':'standing-reconnect','consent':True})['state'],'standing')
            call.assert_called_once_with({'operation':'ssh-standing-reconnect','consent':True})
