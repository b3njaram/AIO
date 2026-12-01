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
