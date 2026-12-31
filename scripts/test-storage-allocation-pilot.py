"""Real 5 GB loop filesystem and Pi-hole migration, on a disposable CI VM."""
import fcntl,json,os,pwd,subprocess,sys,tempfile,threading,time
from pathlib import Path
import storage_pool as p
import storage_migration as m
from production_cutover import snapshot
ROOT=Path(__file__).resolve().parents[1]
def run(*args,**kw):subprocess.run(args,check=True,**kw)
def out(*args):return subprocess.check_output(args,text=True).strip()
def main():
    if os.environ.get('GITHUB_ACTIONS')!='true' or os.geteuid()!=0 or len(sys.argv)!=2:raise ValueError('Root disposable CI runner only')
    operator=pwd.getpwnam(sys.argv[1])
    if operator.pw_uid==0 or p.STATE.exists() or p.MOUNTS.exists():raise ValueError('Require fresh CI VM and non-root operator')
    with tempfile.TemporaryDirectory(prefix='jobbi-storage-pilot-') as tmp:
        data=Path(tmp);os.chown(data,operator.pw_uid,operator.pw_gid);data.chmod(0o700)
        anchor=data/'laptop-test'
        config={'data':str(data),'docker':out('docker','info','--format','{{.DockerRootDir}}'),'uid':operator.pw_uid,'gid':operator.pw_gid}
        try:
            run('runuser','-u',operator.pw_name,'--','env','GITHUB_ACTIONS=true','/usr/bin/python3',str(ROOT/'scripts/install.py'),'--name','laptop-test','--data-root',str(data),'--apps','monitor,dns','--base-port','18100','--local-dns-port','18120')
            p.ensure()
            q={'operation':'create-volume','id':'builtin','label':'Test 5 GB','folder':'dns','minimum_gb':5,'confirm':True}
            result=p.response(config,q);v=p.layout()['volumes'][result['volume']]
            assert v['allocated']==5_000_000_000
            mount=p.mount_volume(config,v)
            assert p.capacity(mount)['total']<5_000_000_000
            testfile=mount/'oversize'
            try:
                with testfile.open('wb') as f:
                    try:os.posix_fallocate(f.fileno(),0,5_000_000_000)
                    except OSError as e:
                        import errno
                        assert e.errno==errno.ENOSPC,e
                    else:raise AssertionError('The filesystem accepted a file beyond the hard capacity')
            finally:testfile.unlink(missing_ok=True)
            j={'phase':'queued','operation':'assign','id':'test-storage-pilot','request':{'groups':['dns'],'volume':v['id']}}
            j.update(m.plan(config,j['request']))
            original=Path(j['items'][0]['target'])/'jobbi-fixture-marker'
            original.write_text('preserve existing Pi-hole data')
            old={r['service']:(r['id'],out('docker','inspect','--format','{{.State.StartedAt}}',r['id'])) for r in snapshot(anchor)}
            p.save_job(j)
            # Simulate the real request/worker race: hold the owner's lock
            # until the worker reaches it. It must wait, not fail with EAGAIN.
            fd=os.open(anchor/'.owner-operation.lock',os.O_CREAT|os.O_RDWR,0o600);os.fchown(fd,operator.pw_uid,operator.pw_gid);fcntl.flock(fd,fcntl.LOCK_EX)
            timer=threading.Timer(3,lambda:os.close(fd));timer.start()
            try:p.work(config)
            finally:timer.join()
            assert p.job()['phase']=='complete',p.job()
            assert original.read_text()=='preserve existing Pi-hole data'
            layout=p.layout()
            assert layout['retained']
            assert any((Path(r['path'])/'jobbi-fixture-marker').is_file() for r in layout['retained'].values())
            assert all(p.mounted_row(Path(b['target'])) for b in layout['bindings'].values())
            status=p.storage_status(config)
            row=next(x for x in status['volumes'] if x['id']==v['id'])
            assert row['connected'] and row['total']==5_000_000_000 and row['used']+row['free']==row['total']
            for service in ('dashboard','uptime-kuma'):
                ident,started=old[service]
                assert out('docker','inspect','--format','{{.State.StartedAt}}',ident)==started
            p.boot(config)
            print('PASS: real enforced 5 GB allocation, lock contention, verified Pi-hole migration, originals retained, unrelated containers untouched')
        finally:
            ids=out('docker','ps','-aq','--filter','label=com.docker.compose.project=jobbi-laptop-test').split()
            if ids:subprocess.run(['docker','rm','-f',*ids],check=False)
            if p.STATE.exists():
                for binding in p.layout()['bindings'].values():subprocess.run(['umount',binding['target']],check=False)
                for volume in p.layout()['volumes'].values():subprocess.run(['umount',str(p.volume_mount(volume))],check=False)
if __name__=='__main__':main()
