import unittest, subprocess
from types import SimpleNamespace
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


    def test_stop_drains_logind_scope_before_restarting(self):
        calls=[]
        account=SimpleNamespace(pw_uid=987,pw_dir='/nonexistent',pw_shell='/bin/bash')
        listing=iter(['987 jobbi-support\n1000 owner\n','987 jobbi-support\n','1000 owner\n'])
        def run(args,**kwargs):
            calls.append(args)
            out=next(listing) if args[1]=='list-users' else None
            return subprocess.CompletedProcess(args,0,stdout=out)
        with patch.object(m.pwd,'getpwnam',return_value=account),patch.object(m,'system') as system,patch.object(m.subprocess,'run',side_effect=run),patch.object(m.time,'sleep'):
            m.stop_support_sessions()
        system.assert_called_once_with('stop',m.LISTENER.name)
        self.assertIn(['/usr/bin/loginctl','terminate-user','987'],calls)
        self.assertIn(['/usr/bin/pkill','-KILL','-u','987'],calls)
        self.assertEqual(calls[-1][1],'list-users')

    def test_stop_refuses_root_account(self):
        account=SimpleNamespace(pw_uid=0,pw_dir='/nonexistent',pw_shell='/bin/bash')
        with patch.object(m.pwd,'getpwnam',return_value=account),patch.object(m,'system') as system:
            with self.assertRaises(ValueError):m.stop_support_sessions()
        system.assert_not_called()

    def test_stop_fails_closed_when_scope_does_not_drain(self):
        account=SimpleNamespace(pw_uid=987,pw_dir='/nonexistent',pw_shell='/bin/bash')
        def run(args,**kwargs):
            return subprocess.CompletedProcess(args,0,stdout='987 jobbi-support\n')
        with patch.object(m.pwd,'getpwnam',return_value=account),patch.object(m,'system') as system,patch.object(m.subprocess,'run',side_effect=run),patch.object(m.time,'monotonic',side_effect=[0,36]):
            with self.assertRaisesRegex(ValueError,'did not drain'):
                m.stop_support_sessions()
        system.assert_called_once_with('stop',m.LISTENER.name)


    def test_reconnect_requires_existing_consent_and_fixed_units(self):
        with patch.object(m.os,'geteuid',return_value=0),patch.object(m,'enabled',return_value=False),patch.object(m,'system') as system:
            with self.assertRaises(ValueError):m.reconnect()
            system.assert_not_called()
        with patch.object(m.os,'geteuid',return_value=0),patch.object(m,'enabled',return_value=True),patch.object(m,'secure'),patch.object(m,'system') as system:
            m.reconnect()
            self.assertEqual([x.args for x in system.call_args_list],[('reset-failed',m.UNIT.name,m.LISTENER.name),('--no-block','restart',m.UNIT.name)])
