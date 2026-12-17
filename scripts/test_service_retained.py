import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import service_retained as retained
import service_disabled as disabled
import service_lifecycle as life


class RetainedTests(unittest.TestCase):
    def test_retained_record_requires_disabled_group_and_exact_images(self):
        with tempfile.TemporaryDirectory() as tmp:
            i = Path(tmp)
            state = {'monitor': {'uptime-kuma': retained.retained_row('sha256:'+'a'*64)}}
            retained.write(i, state)
            with self.assertRaises(ValueError):
                retained.read(i)
            disabled.write(i, {'monitor'})
            self.assertEqual(retained.read(i), state)
            self.assertEqual((i / retained.NAME).stat().st_mode & 0o777, 0o600)
            retained.write(i, {})
            self.assertEqual(retained.read(i), {})

    def test_uninstall_keeps_record_and_only_removes_selected_group(self):
        i = Path('/unused')
        before = {'dashboard': {'running': True, 'id':'a'*64}, 'uptime-kuma': {'running':False,'id':'b'*64}}
        with patch.object(life,'disabled',return_value={'monitor'}), patch.object(life,'rows',return_value=before), \
             patch.object(life,'definitions',return_value={}), patch.object(retained,'read',return_value={}), \
             patch.object(retained,'image_id',return_value='sha256:'+'a'*64), patch.object(retained,'verify_storage'), \
             patch.object(retained,'write') as write, patch.object(retained,'remove_stopped') as remove:
            self.assertEqual(life.uninstall(i,'monitor',{'apps':[]})['state'],'uninstalled')
        write.assert_called_once_with(i,{'monitor':{'uptime-kuma':retained.retained_row('sha256:'+'a'*64)}})
        remove.assert_called_once_with(i,{'uptime-kuma'})

    def test_removal_never_requests_volume_deletion(self):
        i=Path('/unused')
        before=[{'service':'dashboard','running':True,'id':'a'*64},{'service':'uptime-kuma','running':False,'id':'b'*64}]
        with patch.object(retained,'rows',return_value={'uptime-kuma':retained.retained_row('sha256:'+'a'*64)}), \
             patch('production_cutover.snapshot',side_effect=[before,before[:1]]), patch.object(retained,'image_id',return_value='sha256:'+'a'*64), \
             patch.object(retained,'verify_storage'), patch.object(retained.subprocess,'run') as execute:
            retained.remove_stopped(i)
        self.assertEqual(execute.call_args.args[0][-3:], ['rm','-f','uptime-kuma'])

    def test_failed_first_removal_attempts_exact_reinstall(self):
        i=Path('/unused')
        before={'uptime-kuma':{'running':False,'id':'b'*64}}
        with patch.object(life,'disabled',return_value={'monitor'}), patch.object(life,'rows',return_value=before), patch.object(life,'env',return_value={}), patch.object(life,'definitions',return_value={}), patch.object(retained,'read',return_value={}), patch.object(retained,'image_id',return_value='sha256:'+'a'*64), patch.object(retained,'verify_storage'), patch.object(retained,'write'), patch.object(retained,'remove_stopped',side_effect=ValueError('simulated partial removal')), patch.object(life,'reinstall') as rollback:
            with self.assertRaises(ValueError):
                life.uninstall(i,'monitor',{'apps':[]})
        rollback.assert_called_once_with(i,'monitor',{}, {'apps':[]},{'uptime-kuma'})
