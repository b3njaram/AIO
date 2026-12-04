import base64,struct,unittest
import provision_ssh_support as m
def pub(n):
    return 'ssh-ed25519 '+base64.b64encode(struct.pack('>I',11)+b'ssh-ed25519'+struct.pack('>I',32)+bytes([n])*32).decode()
class Tests(unittest.TestCase):
    def test_public_key_and_assignment(self):
        agent='a'*32;p={'schema':1,'agent':agent,'relay_client_key':pub(1),'appliance_host_key':pub(2)}
        d={**p,'relay':'relay.example.com','relay_port':2222,'forward_port':22000,'relay_user':'jbr_'+agent[:24],'jump_user':'jbj_'+agent[:24],'support_user':m.USER,'relay_host_key':pub(3),'technician_key':pub(4)}
        self.assertEqual(m.validate_assignment(d,p),d)
        for change in ({'relay':'-oProxyCommand=bad'},{'relay_user':'root'},{'appliance_host_key':pub(5)},{'forward_port':22}):
            with self.assertRaises(ValueError):m.validate_assignment({**d,**change},p)
        for bad in ('ssh-ed25519 AAAA','command="id" '+pub(1),'ssh-rsa AAAA'):
            with self.assertRaises(ValueError):m.key(bad)
