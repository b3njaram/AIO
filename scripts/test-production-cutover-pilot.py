"""Disposable real-Docker monitor cutover and rollback; never a customer host."""
import json,os,subprocess,sys,tempfile,time,urllib.request
from pathlib import Path
from production_cutover import record_candidate,promote,rollback,snapshot,HOLD
from active_instance import resolve
from service_disabled import read as disabled
ROOT=Path(__file__).resolve().parents[1]
def run(*cmd):subprocess.run(cmd,check=True)
def ping(port):
    for _ in range(30):
        try:
            with urllib.request.urlopen('http://127.0.0.1:'+str(port)+'/healthz',timeout=3) as r:
                if r.status==200:return
        except OSError:time.sleep(2)
    raise ValueError('Launcher unavailable')
def main():
    if os.environ.get('GITHUB_ACTIONS')!='true':raise ValueError('Disposable CI host only')
    with tempfile.TemporaryDirectory(prefix='jobbi-cutover-') as tmp:
        p=Path(tmp);data=p/'data';data.mkdir();b=p/'backups';b.mkdir()
        s=data/'source';t=data/'recovered-demo'
        try:
            run(sys.executable,str(ROOT/'scripts/install.py'),'--name','source','--data-root',str(data),'--apps','monitor','--base-port','18100')
            ping(18100)
            from owner_management import handle
            handle(s,{'action':'retire-service','group':'monitor','consent':True})
            assert disabled(s)=={'monitor'}
            assert not next(x for x in snapshot(s) if x['service']=='uptime-kuma')['running']
            (s/'data/restore-marker').write_text('archived')
            run('bash',str(ROOT/'scripts/backup.sh'),str(s),str(b),'--all-images')
            archive=next(b.iterdir())
            (s/'data/restore-marker').write_text('post-backup')
            run(sys.executable,str(ROOT/'scripts/restore.py'),str(archive),'--require-exact-images','--data-root',str(data),'--name',t.name,'--base-port','19080')
            assert disabled(t)=={'monitor'}
            assert not next(x for x in snapshot(t) if x['service']=='uptime-kuma')['running']
            record_candidate(s,t,archive)
            assert not any(x['running'] for x in snapshot(t))
            promote(s,s,t.name,b,True)
            assert resolve(s)==t and (s/HOLD).is_file()
            assert not any(x['running'] for x in snapshot(s))
            assert disabled(s)=={'monitor'}
            assert not next(x for x in snapshot(t) if x['service']=='uptime-kuma')['running']
            assert all(x['restart']=='no' for x in snapshot(s))
            assert (t/'data/restore-marker').read_text()=='archived'
            assert (s/'data/restore-marker').read_text()=='post-backup'
            ping(18100)
            with urllib.request.urlopen('http://127.0.0.1:18100/api/config') as r:assert json.load(r)['name'].endswith('source')
            # The previous project remains physically present and rollback retains both copies.
            rollback(s,True)
            assert resolve(s)==s and not (s/HOLD).exists()
            assert not any(x['running'] for x in snapshot(t))
            assert (s/'data/restore-marker').read_text()=='post-backup'
            ping(18100)
            print('Exact-image cutover, same endpoint, preserved data, retained rollback passed')
        finally:
            for i in (s,t):
                ids=subprocess.check_output(['docker','ps','-aq','--filter','label=com.docker.compose.project=jobbi-'+i.name],text=True).split()
                if ids:subprocess.run(['docker','rm','-f',*ids],check=False)
            # CI runner is disposable; no unrelated container/volume deletion.
if __name__=='__main__':main()
