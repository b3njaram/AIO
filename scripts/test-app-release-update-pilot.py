"""End-to-end real Docker update with a disposable local registry and test data."""
import json,os,re,subprocess,sys,tempfile,time,urllib.request
from pathlib import Path
from unittest.mock import patch
import release_updates as m
import production_cutover as c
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
            run('docker','build','-t','jobbi-update-fixture-dashboard','-',input=('FROM '+refs['dashboard']+'\nLABEL org.jobbi.update.fixture="new-version"\n').encode())
            images={'dashboard':push('jobbi-update-fixture-dashboard','127.0.0.1:15000/dashboard'),'uptime-kuma':push(refs['uptime-kuma'],'127.0.0.1:15000/uptime-kuma')}
            manifest={'schema':1,'tag':'jobbi-home-v1.2.3','compatible':[m.contract(json.loads((source/'release.json').read_text()))],'images':images}
            # Production never accepts a localhost registry. This isolated
            # fixture substitutes only the trusted feed/disk checks.
            with patch.object(m,'DIGEST',re.compile(r'127\.0\.0\.1:15000/[a-z-]+@sha256:[a-f0-9]{64}')),patch.object(m,'preflight'):
                assert m.plan(source,manifest)['state']=='available'
                result=m.apply(source,backup,manifest['tag'],True,manifest=manifest,group='home')
            assert result['state']=='complete'
            target=resolve(source)
            assert target!=source and (target/'data/customer-marker').read_text()=='must survive new release'
            updated=json.loads((target/'release.json').read_text())
            assert updated['app_image_releases']['dashboard']==manifest['tag'] and 'image_release' not in updated
            assert not any(x['running'] for x in c.snapshot(source))
            assert all(x['restart']=='no' for x in c.snapshot(source))
            inventory=json.loads((target/'image-inventory.json').read_text())['services']
            assert inventory['dashboard']['id']!=old
            ping('http://127.0.0.1:18100/healthz')
            assert m.plan(target,manifest,'home')['state']=='current'
            assert m.plan(target,manifest,'monitor')['state']=='available'
            assert inventory['uptime-kuma']['id']==out('docker','image','inspect','--format','{{.Id}}',refs['uptime-kuma'])
            c.rollback(source,True)
            assert resolve(source)==source and (source/'data/customer-marker').read_text()=='must survive new release'
            ping('http://127.0.0.1:18100/healthz')
            print('New digest installed, data and production port retained, previous image restored by rollback')
        finally:
            for i in data.iterdir():
                ids=out('docker','ps','-aq','--filter','label=com.docker.compose.project=jobbi-'+i.name).splitlines()
                if ids:subprocess.run(['docker','rm','-f',*ids],check=False)
            subprocess.run(['docker','rm','-f','jobbi-update-registry'],check=False)
if __name__=='__main__':main()
