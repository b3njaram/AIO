"""End-to-end real Docker update with a disposable local registry and test data."""
import json,os,re,subprocess,sys,tempfile,time,urllib.request
from pathlib import Path
from unittest.mock import patch
import release_updates as m
import production_cutover as c
from service_disabled import read as disabled
from active_instance import resolve
ROOT=Path(__file__).resolve().parents[1]
def run(*args,**kwargs):subprocess.run(args,check=True,**kwargs)
def out(*args):return subprocess.check_output(args,text=True).strip()
def ping(url):
    for _ in range(35):
        try:
            with urllib.request.urlopen(url,timeout=3) as response:
                if response.status==200:return
        except OSError:time.sleep(2)
    raise ValueError('Fixture not ready')
def push(image,repo):
    tag=repo+':fixture'
    run('docker','tag',image,tag);run('docker','push',tag)
    return next(d for d in json.loads(out('docker','image','inspect','--format','{{json .RepoDigests}}',tag)) if d.startswith(repo+'@'))
def main():
    if os.environ.get('GITHUB_ACTIONS')!='true':raise ValueError('Disposable CI runner only')
    upstream='--upstream' in sys.argv
    with tempfile.TemporaryDirectory(prefix='jobbi-update-') as tmp:
        parent=Path(tmp);data=parent/'data';backup=parent/'backups';data.mkdir();backup.mkdir()
        source=data/'source'
        try:
            run('docker','run','-d','--name','jobbi-update-registry','-p','127.0.0.1:15000:5000','registry:2')
            ping('http://127.0.0.1:15000/v2/')
            run(sys.executable,str(ROOT/'scripts/install.py'),'--name','source','--data-root',str(data),'--apps','monitor','--base-port','18100')
            c.ready(source)
            (source/'data/customer-marker').write_text('must survive new release')
            rows=c.snapshot(source)
            refs={x['service']:out('docker','inspect','--format','{{.Config.Image}}',x['id']) for x in rows}
            old=out('docker','image','inspect','--format','{{.Id}}',refs['dashboard'])
            old_monitor=out('docker','image','inspect','--format','{{.Id}}',refs['uptime-kuma'])
            if upstream:run('docker','build','-t','jobbi-update-fixture-monitor','-',input=('FROM '+refs['uptime-kuma']+'\nLABEL org.jobbi.update.fixture="vendor-version"\n').encode())
            run('docker','build','-t','jobbi-update-fixture-dashboard','-',input=('FROM '+refs['dashboard']+'\nLABEL org.jobbi.update.fixture="new-version"\n').encode())
            images={'dashboard':push('jobbi-update-fixture-dashboard','127.0.0.1:15000/dashboard'),'uptime-kuma':push('jobbi-update-fixture-monitor' if upstream else refs['uptime-kuma'],'127.0.0.1:15000/uptime-kuma')}
            manifest={'schema':1,'tag':'jobbi-home-v1.2.3','compatible':[m.contract(json.loads((source/'release.json').read_text()))],'images':images}
            if not upstream:
                from owner_management import handle
                handle(source,{'action':'retire-service','group':'monitor','consent':True})
                assert not next(r for r in c.snapshot(source) if r['service']=='uptime-kuma')['running']
            # Production never accepts a localhost registry. This isolated
            # fixture substitutes only the trusted feed/disk checks.
            with patch.object(m,'DIGEST',re.compile(r'127\.0\.0\.1:15000/[a-z-]+@sha256:[a-f0-9]{64}')),patch.object(m,'preflight'):
                plan=m.plan(source,manifest)
                assert plan['state']=='available',(
                    f"Expected an available verified release plan, got {plan!r}; "
                    f"runtime={c.snapshot(source)!r}; disabled={sorted(disabled(source))!r}")
                if upstream:
                    # Only substitute the registry allowlist and remote discovery;
                    # real pull by digest, backup, staging, cutover and rollback.
                    with patch.object(m,'VENDOR_IMAGES',{'monitor':{'uptime-kuma':'127.0.0.1:15000/uptime-kuma:fixture'}}),patch.object(m,'remote_vendor_ref',return_value=images['uptime-kuma']),patch.object(m,'fetch_manifest',side_effect=AssertionError('JobbiSoft feed must not be used')):
                        result=m.apply(source,backup,'upstream',True,group='monitor',upstream=True)
                else:result=m.apply(source,backup,manifest['tag'],True,manifest=manifest,group='home')
            assert result['state']=='complete'
            target=resolve(source)
            assert target!=source and (target/'data/customer-marker').read_text()=='must survive new release'
            updated=json.loads((target/'release.json').read_text())
            if upstream:assert updated['upstream_image_refs']=={'uptime-kuma':images['uptime-kuma']} and 'image_release' not in updated
            else:assert updated['app_image_releases']['dashboard']==manifest['tag'] and 'image_release' not in updated
            assert not any(x['running'] for x in c.snapshot(source))
            assert all(x['restart']=='no' for x in c.snapshot(source))
            if not upstream:
                from service_disabled import read as disabled
                assert disabled(target)=={'monitor'}
                assert not next(r for r in c.snapshot(target) if r['service']=='uptime-kuma')['running']
            inventory=json.loads((target/'image-inventory.json').read_text())['services']
            if upstream:
                assert inventory['dashboard']['id']==old
                assert inventory['uptime-kuma']['id']!=old_monitor
                assert m.plan(target,manifest,'monitor')['state']=='available'
            else:
                assert inventory['dashboard']['id']!=old
                assert m.plan(target,manifest,'home')['state']=='current'
                assert m.plan(target,manifest,'monitor')['state']=='available'
                assert inventory['uptime-kuma']['id']==old_monitor
            ping('http://127.0.0.1:18100/healthz')
            c.rollback(source,True)
            assert resolve(source)==source and (source/'data/customer-marker').read_text()=='must survive new release'
            assert json.loads((source/'image-inventory.json').read_text())['services']['uptime-kuma']['id']==old_monitor
            ping('http://127.0.0.1:18100/healthz')
            if not upstream:assert not next(r for r in c.snapshot(source) if r['service']=='uptime-kuma')['running']
            print('New digest installed, data and production port retained, previous image restored by rollback')
        finally:
            for i in data.iterdir():
                ids=out('docker','ps','-aq','--filter','label=com.docker.compose.project=jobbi-'+i.name).splitlines()
                if ids:subprocess.run(['docker','rm','-f',*ids],check=False)
            subprocess.run(['docker','rm','-f','jobbi-update-registry'],check=False)
if __name__=='__main__':main()
