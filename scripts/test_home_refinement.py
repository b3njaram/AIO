import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import owner_management as management
import ssh_support
class RoleTests(unittest.TestCase):
    def test_native_admin_and_invalid_roles(self):
        q={'app':'files','action':'create','username':'fixture','password':'fixture-secret','consent':True,'role':'admin'}
        with patch.object(management,'installed',return_value={'files'}),patch.object(management,'call',return_value='') as call:
            self.assertTrue(management.account(Path('/fixture'),q)['ok'])
            self.assertIn('--group=admin',call.call_args.args[1][-3])
            self.assertNotIn(q['password'],str(call.call_args.args[1]))
            with self.assertRaises(ValueError):management.account(Path('/fixture'),{**q,'role':'superuser'})
        with patch.object(management,'installed',return_value={'movies'}),patch.object(management,'movie',return_value={'ok':True}) as movie:
            management.account(Path('/fixture'),{**q,'app':'movies'})
            self.assertEqual(movie.call_args.args[1]['role'],'admin')
class FleetConsentTests(unittest.TestCase):
    def test_poll_does_not_treat_health_enrollment_as_consent(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(ssh_support.fleet_agent,'identity'),patch('fleet_maintenance.enrolled_identity',return_value='new'),patch.object(ssh_support,'private_read',return_value={'identity':'old'}),patch.object(ssh_support,'guided_status') as status:
            ssh_support.poll_authorized(Path(tmp))
            status.assert_not_called()
    def test_authorized_poll_uses_verified_assignment_digest(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(ssh_support.fleet_agent,'identity'),patch('fleet_maintenance.enrolled_identity',return_value='enrolled'),patch.object(ssh_support,'private_read',return_value={'identity':'enrolled'}),patch('standing_support.enabled',return_value=False),patch.object(ssh_support,'unit_active',return_value=False),patch.object(ssh_support,'guided_status',return_value={'phase':'assigned','request':'fixture','digest':'a'*64}),patch.object(ssh_support,'guided') as guided,patch.object(ssh_support,'configured',return_value={'transport':'cloudflare'}),patch('backup_drive_client.call') as broker,patch.object(ssh_support,'audit'):
            ssh_support.poll_authorized(Path(tmp))
            guided.assert_called_once_with(Path(tmp),{'action':'guided-apply','request':'fixture','digest':'a'*64,'consent':True})
            broker.assert_called_once_with({'operation':'ssh-standing-enable','consent':True})
if __name__=='__main__':unittest.main()
