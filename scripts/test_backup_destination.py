import importlib.util, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('health_snapshot',Path(__file__).with_name('health-snapshot.py'));m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class BackupDestinationTests(unittest.TestCase):
    def test_unconfigured_or_same_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);b=p/'backup';b.mkdir()
            self.assertEqual(m.backup_destination(p,None,None),{'state':'not_configured'})
            self.assertEqual(m.backup_destination(p,b,'a'*64)['state'],'mount_unavailable')
    def test_changed_mount_not_available(self):
        from unittest.mock import Mock
        i=Mock();d=Mock();i.stat.return_value.st_dev=1;d.stat.return_value.st_dev=2;d.name='USB';d.is_dir.return_value=True
        with patch.object(m,'mount_identity',return_value='other'):
            self.assertEqual(m.backup_destination(i,d,'a'*64)['state'],'mount_unavailable')
        with patch.object(m,'mount_identity',return_value='a'*64),patch('shutil.disk_usage',return_value=Mock(total=100,free=60)):
            self.assertEqual(m.backup_destination(i,d,'a'*64),{'state':'available','label':'USB','identity':'a'*12,'total_bytes':100,'free_bytes':60})
