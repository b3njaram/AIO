import base64,struct,unittest
import provision_ssh_support as m
def pub(n):
    return 'ssh-ed25519 '+base64.b64encode(struct.pack('>I',11)+b'ssh-ed25519'+struct.pack('>I',32)+bytes([n])*32).decode()
class Tests(unittest.TestCase):
    def test_public_key_and_assignment(self):
        agent='a'*32;p={'schema':1,'agent':agent,'relay_client_key':pub(1),'appliance_host_key':pub(2)}
        d={**p,'relay':'relay.example.com','relay_port':2222,'forward_port':22000,'relay_user':'jbr_'+agent[:24],'jump_user':'jbj_'+agent[:24],'support_user':m.USER,'relay_host_key':pub(3),'technician_key':pub(4)}
        self.assertEqual(m.validate_assignment(d,p),d)
        self.assertEqual(m.validate_assignment({**d,'transport':'cloudflare'},p)['transport'],'cloudflare')
        with self.assertRaises(ValueError):m.validate_assignment({**d,'transport':'unknown'},p)
        for change in ({'relay':'-oProxyCommand=bad'},{'relay_user':'root'},{'appliance_host_key':pub(5)},{'forward_port':22}):
            with self.assertRaises(ValueError):m.validate_assignment({**d,**change},p)
        for bad in ('ssh-ed25519 AAAA','command="id" '+pub(1),'ssh-rsa AAAA'):
            with self.assertRaises(ValueError):m.key(bad)

    def test_private_creation_and_final_modes(self):
        import os, tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for mode in (0o600,0o640,0o644,0o750):
                path=root/str(mode)
                m.write(path,'fixture',mode,gid=os.getgid())
                self.assertEqual(path.stat().st_mode & 0o777,mode)
                with self.assertRaises(FileExistsError):m.write(path,'replacement',mode)
            with self.assertRaises(ValueError):m.write(root/'unsafe','fixture',0o777)

    def test_runtime_dropin_is_installed_before_enable(self):
        from unittest.mock import patch, MagicMock
        from pathlib import Path
        from types import SimpleNamespace
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            unit=root/'jobbi-support-listener.service'
            calls=[]
            user=SimpleNamespace(pw_uid=123,pw_gid=123,pw_shell='/usr/sbin/nologin',pw_dir='/nonexistent')
            with patch.object(m,'ROOT',root),patch.object(m,'UNIT',unit), \
                 patch.object(m.pwd,'getpwnam',return_value=user),patch.object(m.os,'getgrouplist',return_value=[123]), \
                 patch.object(m,'write',side_effect=lambda path,data,*a,**k: calls.append(('write',path,data))), \
                 patch.object(m,'write_exact',side_effect=lambda path,data,*a,**k: calls.append(('write_exact',path,data))), \
                 patch.object(m,'directory'),patch.object(m,'wait_listener_ready'),patch.object(m,'run',side_effect=lambda *a: calls.append(a)):
                m.install_listener(pub(4))
            dropin=unit.with_name(unit.name+'.d')/'runtime.conf'
            idx=next(i for i,c in enumerate(calls) if c[:2]==('write_exact',dropin))
            self.assertEqual(calls[idx][2],m.RUNTIME_FIX)
            self.assertIn('ExecStartPre=/usr/bin/install -d -m 0755 -o root -g root /run/sshd',m.RUNTIME_FIX)
            self.assertIn('RestartSec=5s',m.RUNTIME_FIX)
            self.assertLess(idx,calls.index(('/usr/bin/systemctl','enable','--now',unit.name)))

    def test_listener_readiness_retries_until_ssh_banner(self):
        from unittest.mock import patch,MagicMock
        connection=MagicMock();connection.__enter__.return_value=connection
        connection.recv.return_value=b'SSH-2.0-OpenSSH_9.6'
        with patch.object(m,'service_state',return_value='active'),patch.object(m.socket,'create_connection',side_effect=[ConnectionRefusedError(),connection]) as connect,patch.object(m.time,'sleep'):
            m.wait_listener_ready()
            self.assertEqual(connect.call_count,2)
            self.assertEqual(connect.call_args.args[0],('127.0.0.1',m.PORT))
        with patch.object(m,'service_state',return_value='active'),patch.object(m.time,'monotonic',side_effect=[0,20]):
            with self.assertRaises(ValueError):m.wait_listener_ready()

    def test_migration_does_nothing_on_unprovisioned_appliance(self):
        from unittest.mock import patch,MagicMock
        unit=MagicMock()
        unit.exists.return_value=False
        unit.is_symlink.return_value=False
        with patch.object(m,'UNIT',unit),patch.object(m,'install_listener_runtime_fix') as fix,patch.object(m,'run') as run:
            m.migrate_listener_boot()
        fix.assert_not_called()
        run.assert_not_called()

    def test_migration_preserves_consent_and_recovers_failed_boot(self):
        from unittest.mock import patch,MagicMock,call
        from types import SimpleNamespace
        import stat
        unit=MagicMock()
        unit.name='jobbi-support-listener.service'
        unit.lstat.return_value=SimpleNamespace(st_uid=0,st_mode=stat.S_IFREG|0o644)
        unit.read_text.return_value=m.listener_unit()
        standing='jobbi-standing-support.service'
        def state(command,name):
            return states.get((command,name),'')
        states={('is-failed',unit.name):'failed',('is-enabled',unit.name):'enabled',
                ('is-active',unit.name):'failed',('is-enabled',standing):'enabled'}
        with patch.object(m,'UNIT',unit),patch.object(m,'install_listener_runtime_fix',return_value=True), \
             patch.object(m,'service_state',side_effect=state),patch.object(m,'run') as run:
            m.migrate_listener_boot()
            self.assertEqual(run.call_args_list,[call('/usr/bin/systemctl','daemon-reload'),
                call('/usr/bin/systemctl','reset-failed',unit.name,standing),
                call('/usr/bin/systemctl','--no-block','start',unit.name,standing)])
            run.reset_mock()
            states[('is-enabled',standing)]='disabled'
            m.migrate_listener_boot()
            self.assertEqual(run.call_args_list[-1],call('/usr/bin/systemctl','--no-block','start',unit.name))
            run.reset_mock()
            states[('is-enabled',unit.name)]='disabled'
            m.migrate_listener_boot()
            run.assert_called_once_with('/usr/bin/systemctl','daemon-reload')

    def test_migration_respects_already_fixed_and_custom_unit(self):
        from unittest.mock import patch,MagicMock
        from types import SimpleNamespace
        import stat
        unit=MagicMock()
        unit.name='jobbi-support-listener.service'
        unit.lstat.return_value=SimpleNamespace(st_uid=0,st_mode=stat.S_IFREG|0o644)
        unit.read_text.return_value=m.listener_unit()
        with patch.object(m,'UNIT',unit),patch.object(m,'install_listener_runtime_fix',return_value=False) as fix, \
             patch.object(m,'service_state',return_value='active'),patch.object(m,'run') as run:
            m.migrate_listener_boot()
            run.assert_not_called()
            fix.reset_mock()
            unit.read_text.return_value='custom unit'
            with self.assertRaises(ValueError):m.migrate_listener_boot()
            fix.assert_not_called()
