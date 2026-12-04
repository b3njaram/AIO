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
