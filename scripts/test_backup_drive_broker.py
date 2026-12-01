import unittest
from backup_drive_broker import select_devices
def node(kind,**kw):
    return {'type':kind,'size':1000000000,'parents':set(),'children':set(),'mountpoints':[],'ro':False,**kw}
class Tests(unittest.TestCase):
    def setUp(self):
        self.disk='/dev/sdb';self.part='/dev/sdb1'
        self.nodes={self.disk:node('disk',serial='serial-one',children={self.part}),self.part:node('part',parents={self.disk},fstype='ext4',uuid='12345678-abcd')}
        self.alias={self.part:['/dev/disk/by-id/usb-drive-123-part1']}
    def choose(self,protected=(),registered=()):
        return select_devices(self.nodes,self.alias,set(protected),registered)
    def test_eligible_and_stable_identity(self):
        original=self.choose();self.assertEqual(len(original),1)
        self.assertEqual(next(iter(original.values()))['identity']['uuid'],'12345678-abcd')
        self.nodes[self.disk]['serial']='serial-two'
        self.assertNotEqual(set(original),set(self.choose()))
    def test_protect_disk_ancestry_and_fstab(self):
        self.assertFalse(self.choose([self.disk]))
        self.assertFalse(self.choose(registered=[self.part]))
        self.nodes[self.part]['mountpoints']=['/boot']
        self.assertFalse(self.choose())
    def test_reject_duplicate_uuid_and_active_sibling(self):
        self.nodes['/dev/sdc']=node('disk',uuid='12345678-abcd')
        self.assertFalse(self.choose());del self.nodes['/dev/sdc']
        self.nodes['/dev/sdb2']=node('part',parents={self.disk},fstype='swap')
        self.assertFalse(self.choose())
    def test_unsupported_or_no_hardware_identity(self):
        for fs in ('ntfs','btrfs','crypto_LUKS',None):
            self.nodes[self.part]['fstype']=fs;self.assertFalse(self.choose())
        self.nodes[self.part]['fstype']='ext4';self.nodes[self.disk]['serial']=''
        self.assertFalse(self.choose())
    def test_managed_mount_is_allowed_not_other_mount(self):
        self.nodes[self.part]['mountpoints']=['/mnt/jobbi-managed-backup']
        self.assertTrue(self.choose())
        self.nodes[self.part]['mountpoints'].append('/other')
        self.assertFalse(self.choose())

from unittest.mock import patch,Mock
from pathlib import Path
import tempfile
import backup_drive_broker as broker
class MountTests(unittest.TestCase):
    def fixture(self):
        identity={'alias':'/dev/disk/by-id/usb-approved-part1','uuid':'12345678-abcd','fstype':'ext4','hardware':'serial'}
        return {'id':'a'*64,'identity':identity,'stale':False},{'identity':identity,'device':'/dev/sdb1','size':1234,'label':'USB'}
    def test_no_automatic_mount_for_unapproved_disk(self):
        with patch.object(broker,'state',return_value=None),patch.object(broker,'mounted',return_value=None),patch.object(broker,'run') as run:
            self.assertEqual(broker.reconcile({}),'not_selected');run.assert_not_called()
    def test_remount_approved_and_refuse_identity_change(self):
        approved,d=self.fixture()
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'mnt';p.mkdir(mode=0o700)
            with patch.object(broker,'TARGET',p),patch.object(broker,'state',return_value=approved),patch.object(broker,'mounted',side_effect=[None,{}]),patch.object(broker,'inventory',return_value={approved['id']:d}),patch.object(broker,'secure_dir'),patch.object(broker,'matches',return_value=True),patch.object(broker,'private_backup_directory'),patch.object(broker,'run') as run:
                self.assertEqual(broker.reconcile({}),'mounted')
                self.assertEqual(run.call_args.args,('/usr/bin/mount','-t','ext4','-o','rw,nodev,nosuid,noexec',approved['identity']['alias'],str(p)))
        with patch.object(broker,'state',return_value=approved),patch.object(broker,'mounted',return_value=None),patch.object(broker,'inventory',return_value={}),patch.object(broker,'run') as run:
            self.assertEqual(broker.reconcile({}),'disconnected');run.assert_not_called()
    def test_disconnected_mounted_drive_requires_review(self):
        approved,d=self.fixture()
        with patch.object(broker,'state',return_value=approved),patch.object(broker,'mounted',return_value={'target':'fixture'}),patch.object(broker,'inventory',return_value={}),patch.object(broker,'store') as store,patch.object(broker,'run') as run:
            self.assertEqual(broker.reconcile({}),'review');self.assertTrue(store.call_args.args[0]['stale']);run.assert_not_called()
    def test_no_switch_without_eject_and_no_arbitrary_operation(self):
        approved,d=self.fixture()
        with patch.object(broker,'state',return_value=approved),patch.object(broker,'inventory',return_value={'b'*64:d}),patch.object(broker,'run') as run:
            with self.assertRaises(ValueError):broker.response({}, {'operation':'approve','id':'b'*64,'consent':True})
            with self.assertRaises(ValueError):broker.response({}, {'operation':'mount','device':'/dev/sda'})
            run.assert_not_called()
