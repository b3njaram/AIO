#!/usr/bin/env python3
"""Real mount lifecycle of a freshly allocated disposable loopback filesystem."""
import json,os,re,subprocess,tempfile
from pathlib import Path
from unittest.mock import patch
import backup_drive_broker as m
def out(*args):return subprocess.check_output(args,text=True,timeout=45).strip()
def run(*args):subprocess.run(args,check=True,timeout=45,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
def main():
    if os.geteuid()!=0 or os.environ.get('GITHUB_ACTIONS')!='true':raise ValueError('Root on disposable CI runner only')
    with tempfile.TemporaryDirectory(prefix='jobbi-backup-mount-') as tmp:
        root=Path(tmp);image=root/'fixture.img';target=root/'mount';state=root/'state';state.mkdir(mode=0o700);target.mkdir(mode=0o700)
        with image.open('xb') as f:f.truncate(256*1024*1024)
        dev=out('losetup','--find','--show',str(image))
        if not re.fullmatch(r'/dev/loop\d+',dev):raise ValueError('Expected new loop device')
        try:
            if Path(out('losetup','--noheadings','--output','BACK-FILE',dev)).resolve()!=image:raise ValueError('Loop backing file mismatch')
            run('mkfs.ext4','-q',dev)
            uuid=out('blkid','-s','UUID','-o','value',dev)
            alias=root/'approved-device';alias.symlink_to(dev)
            ident='a'*64;d={'identity':{'uuid':uuid,'fstype':'ext4','alias':str(alias),'hardware':'CI fixture'},'device':dev,'label':'CI fixture','size':image.stat().st_size}
            cfg={'uid':1000,'gid':1000}
            with patch.object(m,'TARGET',target),patch.object(m,'STATE',state),patch.object(m,'inventory',return_value={ident:d}) as inv:
                # Discovery is injected only in this fixture: the production
                # policy rejects loop devices. Mount and umount are real.
                assert m.reconcile(cfg)=='not_selected'
                assert not m.mounted()
                s=m.response(cfg,{'operation':'approve','id':ident,'consent':True})
                assert s['state']=='mounted' and m.matches(m.mounted(),d)
                assert s['mount']==s['selected_mount']
                p=target/'JobbiSoft-backups';assert p.stat().st_uid==1000 and p.stat().st_mode&0o077==0
                marker=p/'preserved.txt';marker.write_text('customer fixture')
                # Simulate normal shutdown/unmount. Approval remains persisted.
                run('umount',str(target));assert not m.mounted()
                inv.return_value={}
                assert m.reconcile(cfg)=='disconnected' and not m.mounted()
                inv.return_value={ident:d}
                assert m.reconcile(cfg)=='mounted' and marker.read_text()=='customer fixture'
                assert m.response(cfg,{'operation':'eject','consent':True})['state']=='not_selected'
                assert not m.mounted() and not (state/'approved.json').exists()
                assert target.stat().st_mode&0o077==0 and not list(target.iterdir())
                assert m.reconcile(cfg)=='not_selected'
                print('Real ext4 mount, private directory, persisted approval, missing drive, remount, file retention and safe eject passed')
        finally:
            subprocess.run(['umount',str(target)],check=False,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            run('losetup','-d',dev)
if __name__=='__main__':main()
