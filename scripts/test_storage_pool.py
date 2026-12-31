"""Disposable fixtures only; no real disk formatting or Docker operations."""
import json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import storage_pool as p
import storage_migration as m
import storage_client as c

def disk(name,fs='',uuid='',parents=(),children=(),mounts=(),kind='disk',serial=None,ro=False):
    return {'name':name,'kname':name,'type':kind,'size':10**9,'fstype':fs,'uuid':uuid,'label':'Test',
            'parents':set(parents),'children':set(children),'mountpoints':list(mounts),'ro':ro,
            'serial':serial or name,'model':'Fixture','wwn':None,'rota':False}
class DriveTests(unittest.TestCase):
    def setUp(self):
        self.n={'/dev/sda':disk('/dev/sda','ext4','11111111',mounts=['/']),
                '/dev/sdb':disk('/dev/sdb'),'/dev/sdc':disk('/dev/sdc','ext4','22222222'),
                '/dev/sdd':disk('/dev/sdd','crypto_LUKS','33333333'),
                '/dev/sde':disk('/dev/sde','ext4','44444444',mounts=['/other']),
                '/dev/sdf':disk('/dev/sdf',children=['/dev/sdf1']),
                '/dev/sdf1':disk('/dev/sdf1','xfs','55555555',parents=['/dev/sdf'],kind='part')}
        self.a={x:['/dev/disk/by-id/'+Path(x).name] for x in self.n}
        self.s={'volumes':{},'bindings':{},'retained':{}}
    def choices(self):
        return {d['device']:d for d in p.choices(self.n,self.a,{'/dev/sda'},self.s).values()}
    def test_physical_grouping_keeps_partition_and_lvm_under_real_disk(self):
        self.n['/dev/sdf1']['children'].add('/dev/dm-0')
        self.n['/dev/dm-0']=disk('/dev/dm-0','ext4','66666666',parents=['/dev/sdf1'],kind='lvm')
        actions=list(self.choices().values())
        grouped=p.physical_drives(self.n,self.a,{'/dev/sda'},actions)
        self.assertEqual(len(grouped),6)
        self.assertEqual(len({g['id'] for g in grouped}),6)
        g=next(g for g in grouped if g['device']=='/dev/sdf')
        self.assertEqual(g['size'],self.n['/dev/sdf']['size'])
        self.assertEqual({v['device'] for v in g['volumes']},{'/dev/sdf1','/dev/dm-0'})
        self.assertIsNone(next(v for v in g['volumes'] if v['kind']=='lvm')['action_id'])
        self.assertTrue(next(g for g in grouped if g['device']=='/dev/sda')['protected'])

    def test_protected_mounted_encrypted_partition(self):
        d=self.choices()
        for k in ('/dev/sda','/dev/sdd','/dev/sde','/dev/sdf'):
            self.assertFalse(d[k]['can_format']);self.assertFalse(d[k]['can_attach'])
        self.assertTrue(d['/dev/sdb']['can_format']);self.assertFalse(d['/dev/sdb']['can_attach'])
        self.assertTrue(d['/dev/sdc']['can_attach']);self.assertTrue(d['/dev/sdf1']['can_attach'])
        self.assertTrue(d['/dev/sdc']['can_inspect'])
    def test_duplicate_uuid_cannot_attach(self):
        self.n['/dev/sdb']['uuid']='22222222'
        self.assertFalse(self.choices()['/dev/sdc']['can_attach'])
    def test_format_confirmation_and_signature(self):
        d=self.choices()['/dev/sdb']
        with patch.object(p,'selected',return_value=d),patch.object(p,'signatures',return_value=[{'type':'gpt'}]),patch.object(p,'run') as run:
            with self.assertRaises(ValueError):p.format_disk({}, {'id':d['id'],'confirm':'wrong'})
            with self.assertRaises(ValueError):p.format_disk({}, {'id':d['id'],'confirm':'ERASE '+d['id'][-8:]})
            run.assert_not_called()
    def test_retained_disk_not_ejected(self):
        with patch.object(p,'layout',return_value={'volumes':{'a':{'id':'a'}},'bindings':{},'retained':{'r':{'volume':'a'}}}):
            with self.assertRaisesRegex(ValueError,'retained'):p.detach({},'a',True)
    def test_readonly_preview_lists_symlink_without_follow(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/'folder').mkdir();(root/'file').write_bytes(b'abc');(root/'link').symlink_to('/etc/shadow')
            rows={x['name']:x for x in p.preview_entries(root)['entries']}
            self.assertEqual(rows['link']['type'],'symlink');self.assertEqual(rows['file']['bytes'],3)
            self.assertEqual(p.preview_entries(root,['folder'])['entries'],[])
            with self.assertRaises(ValueError):p.preview_entries(root,['..'])
            with self.assertRaises(OSError):p.preview_entries(root,['link'])
    def test_named_volume_parameters_and_no_format(self):
        q={'id':'a'*64,'label':'Music','folder':'music','minimum_gb':5}
        self.assertEqual(p.volume_parameters(q),('Music','music',5*10**9))
        for folder in ('../etc','/etc','a/b','..','', 'a space'):
            with self.assertRaises(ValueError):p.volume_parameters({**q,'folder':folder})
        for cap in (0,-1,1.5,True):
            with self.assertRaises(ValueError):p.volume_parameters({**q,'minimum_gb':cap})
        with patch.object(p,'create_allocation',return_value={'accepted':True}) as allocate:
            p.create_volume({},q)
            allocate.assert_called_once_with({},q['id'],'Music','music',5*10**9)
    def test_builtin_allocation_only_formats_new_regular_file(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp)/'.jobbi-storage-volumes';root=Path('/srv/data/.jobbi-storage-volumes')
            row={'uuid':'11111111','fstype':'ext4'}
            q={'id':'builtin','label':'Music','folder':'music','minimum_gb':5}
            with patch.object(p,'builtin_info',return_value=(base,root,row)),patch.object(p,'layout',return_value=self.s),patch.object(p,'capacity',return_value={'free':6*10**9}),patch.object(p,'directory',side_effect=lambda path:path.mkdir(exist_ok=True)),patch.object(p,'save_layout'),patch.object(p,'mount_volume'),patch.object(p,'allocation_file'),patch.object(p.os,'posix_fallocate') as reserve,patch.object(p,'run') as run,patch.object(p,'format_disk') as fmt:
                result=p.create_volume({'data':temp},q)
                v=self.s['volumes'][result['volume']]
                self.assertEqual(v['kind'],'allocated')
                self.assertEqual(v['allocated'],5*10**9)
                self.assertTrue((base/(v['id']+'.ext4')).is_file())
                self.assertEqual(reserve.call_args.args[1:],(0,5*10**9))
                self.assertEqual(run.call_args.args[-1],str(base/(v['id']+'.ext4')))
                fmt.assert_not_called()
                with self.assertRaisesRegex(ValueError,'new folder'):p.create_volume({'data':temp},q)
                with self.assertRaisesRegex(ValueError,'free space'):p.create_volume({'data':temp},{**q,'minimum_gb':7})
                with self.assertRaisesRegex(ValueError,'cannot be ejected'):p.detach({},v['id'],True)
    def test_existing_allocation_file_never_overwritten(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp)/'.jobbi-storage-volumes';base.mkdir()
            q={'id':'builtin','label':'Music','folder':'music','minimum_gb':5}
            row={'uuid':'11111111','fstype':'ext4'}
            ident=p.path_id({'kind':'allocated','backing':'builtin','uuid':row['uuid'],'folder':'music'})
            existing=base/(ident+'.ext4');existing.write_text('preserve')
            with patch.object(p,'builtin_info',return_value=(base,Path('/data'),row)),patch.object(p,'layout',return_value=self.s),patch.object(p,'capacity',return_value={'free':6*10**9}),patch.object(p,'directory'),patch.object(p,'run') as run:
                with self.assertRaises(FileExistsError):p.create_volume({'data':temp},q)
                self.assertEqual(existing.read_text(),'preserve');run.assert_not_called()
class MigrationTests(unittest.TestCase):
    def test_real_copy_hash_and_original_retained(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);src=root/'original';src.mkdir();(src/'song').write_bytes(b'hello');os.link(src/'song',src/'same');(src/'relative').symlink_to('song')
            os.setxattr(src/'song','user.jobbi_test',b'value')
            dest=root/'destination'
            with patch.object(m,'no_nested_mounts'),patch.object(p,'mounted_row',return_value=None):
                m.copy_verified(src,dest)
            self.assertEqual(m.tree_digest(src),m.tree_digest(dest))
            self.assertEqual((dest/'song').stat().st_ino,(dest/'same').stat().st_ino)
            (dest/'song').write_bytes(b'changed')
            self.assertNotEqual(m.tree_digest(src),m.tree_digest(dest));self.assertEqual((src/'song').read_bytes(),b'hello')
    def test_shared_groups_must_move_together(self):
        t={'key':'k','name':'data-music','project':'jobbi-laptop-test','target':'/data/music','groups':['music','soulseek']}
        with patch.object(p,'layout',return_value={'volumes':{'v':{}},'bindings':{}}),patch.object(p,'active',return_value=Path('/data/laptop-test')),patch.object(m,'targets',return_value={'k':t}):
            with self.assertRaisesRegex(ValueError,'share storage'):m.plan({}, {'groups':['music'],'volume':'v'})
            j=m.plan({}, {'groups':['music','soulseek'],'volume':'v'})
            self.assertEqual(len(j['items']),1)
    def test_switch_retries_keep_original(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);src=root/'target';src.mkdir();(src/'file').write_text('original');dst=root/'new';dst.mkdir();(dst/'file').write_text('copy');old=root/'retained'
            s={'volumes':{'v':{}},'bindings':{},'retained':{}}
            j={'id':'job','phase':'switching','items':[{'key':'k','target':str(src),'dest':str(dst),'old':None,'volume':'v','inode':dst.stat().st_ino,'retained':str(old),'project':'jobbi-test','name':'data-music','groups':['music']}]}
            # Simulate persistent mount table and root journal, not real mounts.
            with patch.object(p,'layout',return_value=s),patch.object(p,'mount_volume'),patch.object(p,'mounted_row',return_value=None),patch.object(m,'bind'),patch.object(p,'save_layout'),patch.object(p,'save_job'):
                m.switch({},j);j['phase']='switching';m.switch({},j)
            self.assertEqual((old/'file').read_text(),'original');self.assertEqual(len(s['retained']),1)
            self.assertEqual(j['phase'],'restart')
    def test_missing_assigned_mount_blocks_boot(self):
        with patch.object(p,'locked') as lock,patch.object(p,'layout',return_value={'volumes':{'v':{}},'bindings':{'k':{'key':'k','volume':'v'}},'retained':{}}),patch.object(p,'job',return_value={'phase':'idle'}),patch.object(m,'bind',side_effect=ValueError('missing')):
            with self.assertRaisesRegex(ValueError,'missing'):p.boot({})
    def test_guard_checks_uuid_and_fsroot(self):
        s={'phase':'complete','bindings':[{'project':'jobbi-test','target':'/a','uuid':'u','source':'/mnt/jobbi-storage/volume-id/JobbiSoft-data/job/key'}]}
        with patch.object(c,'state',return_value=s),patch.object(c.subprocess,'check_output',return_value=json.dumps({'filesystems':[{'uuid':'u','fsroot':'/JobbiSoft-data/job/key'}]})):
            c.guard(Path('/srv/test'))
        with patch.object(c,'state',return_value=s),patch.object(c.subprocess,'check_output',return_value=json.dumps({'filesystems':[{'uuid':'bad','fsroot':'/JobbiSoft-data/job/key'}]})):
            with self.assertRaises(ValueError):c.guard(Path('/srv/test'))
    def test_guard_checks_custom_folder(self):
        source='/mnt/jobbi-storage/volume-id/JobbiSoft-data/music/job/key'
        st={'phase':'complete','bindings':[{'project':'jobbi-test','target':'/a','uuid':'u','source':source}]}
        with patch.object(c,'state',return_value=st),patch.object(c.subprocess,'check_output',return_value=json.dumps({'filesystems':[{'uuid':'u','fsroot':'/JobbiSoft-data/music/job/key'}]})):
            c.guard(Path('/srv/test'))
        with patch.object(c,'state',return_value=st),patch.object(c.subprocess,'check_output',return_value=json.dumps({'filesystems':[{'uuid':'u','fsroot':'/JobbiSoft-data/job/key'}]})):
            with self.assertRaises(ValueError):c.guard(Path('/srv/test'))
    def test_guard_checks_builtin_mount_root(self):
        s={'phase':'complete','bindings':[{'project':'jobbi-test','target':'/a','uuid':'u','mount_root':'/data/.jobbi-storage-volumes/id','source':'/mnt/jobbi-storage/volume-id/JobbiSoft-data/music/job/key'}]}
        with patch.object(c,'state',return_value=s),patch.object(c.subprocess,'check_output',return_value=json.dumps({'filesystems':[{'uuid':'u','fsroot':'/data/.jobbi-storage-volumes/id/JobbiSoft-data/music/job/key'}]})):
            c.guard(Path('/srv/test'))
        with patch.object(c,'state',return_value=s),patch.object(c.subprocess,'check_output',return_value=json.dumps({'filesystems':[{'uuid':'u','fsroot':'/JobbiSoft-data/music/job/key'}]})):
            with self.assertRaises(ValueError):c.guard(Path('/srv/test'))
if __name__=='__main__':unittest.main()
