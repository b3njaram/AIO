"""Qualify real Music and StreamHub candidate images on a disposable CI VM."""
import json,os,subprocess,sys,tempfile,time,traceback
from pathlib import Path
from unittest.mock import patch
import release_updates as r
import owner_recovery as owner
import update_center as center
import production_cutover as cutover
from active_instance import resolve
ROOT=Path(__file__).resolve().parents[1]
def run(*args,**kwargs):subprocess.run(args,check=True,**kwargs)
def output(*args):return subprocess.check_output(args,text=True).strip()
def test(manifest,app):
    with tempfile.TemporaryDirectory(prefix='jobbi-stable-'+app+'-') as tmp:
        base=Path(tmp);data=base/'data';backup=base/'backup';data.mkdir();backup.mkdir()
        anchor=data/('stable-'+app)
        try:
            run(sys.executable,str(ROOT/'scripts/install.py'),'--name',anchor.name,'--data-root',str(data),'--apps',app,'--base-port','18100')
            cutover.ready(anchor)
            marker=anchor/'data/customer-marker';marker.write_text('retained customer data')
            # A fresh online installation does not yet have a persisted inventory.
            # Capture the real Docker identities before the first update.
            run(sys.executable,str(ROOT/'scripts/release-inventory.py'),str(anchor),'--record')
            before=json.loads((anchor/'image-inventory.json').read_text())['services']
            plan=r.plan(anchor,manifest,app,running_only=True)
            assert plan['state']=='available',plan
            expected=set(plan['services'])
            assert {'jobbi-music','navidrome'}<=expected if app=='music' else {'backend','frontend'}<=expected
            original_update=center.update_all
            def diagnosed_update(*args,**kwargs):
                try:return original_update(*args,**kwargs)
                except BaseException:
                    traceback.print_exc()
                    raise
            # Replace only the unpublished feed and independent-drive eligibility
            # on this disposable VM. Real digest pulls, backups, cutover, health
            # and rollback remain active.
            with patch.object(r,'fetch_manifest',return_value=manifest),patch.object(r,'preflight'),patch.object(owner,'destination',return_value=backup),patch.object(center,'stable_vendor_candidates',return_value=({},False)),patch.object(center,'update_all',side_effect=diagnosed_update):
                request={'operation':'updates','request':{'action':'update-group','group':app,'consent':True}}
                assert owner.request(anchor,request)['running']
                deadline=time.monotonic()+2700
                last=None
                while time.monotonic()<deadline:
                    state=owner.request(anchor,{'operation':'updates','request':{'action':'status'}})
                    if state!=last:
                        print(app,state,flush=True);last=state
                    if not state['running']:break
                    time.sleep(3)
                assert state['state'] in ('complete','complete_with_remaining') and not state['running'],state
            target=resolve(anchor)
            assert target!=anchor and (target/'data/customer-marker').read_text()==marker.read_text()
            installed=json.loads((target/'release.json').read_text())
            assert r.plan(target,manifest,app,running_only=True)['state']=='current'
            inventory=json.loads((target/'image-inventory.json').read_text())['services']
            assert set(inventory)==set(before)
            for service in before:
                if service in expected:
                    assert r.installed_tag(installed,service)==manifest['tag'],service
                    assert inventory[service]['id']==output('docker','image','inspect','--format','{{.Id}}',manifest['images'][service]),service
                else:
                    assert inventory[service]['id']==before[service]['id'],service
            cutover.ready(target)
            cutover.rollback(anchor,True)
            assert resolve(anchor)==anchor and marker.read_text()=='retained customer data'
            cutover.compare(anchor)
            actual=json.loads((anchor/'image-inventory.json').read_text())['services']
            assert {k:v['id'] for k,v in actual.items()}=={k:v['id'] for k,v in before.items()}
            cutover.ready(anchor)
            print(app+': one-click update, immutable image identities, customer data, service health and rollback verified',flush=True)
        finally:
            for i in data.iterdir():
                ids=output('docker','ps','-aq','--filter','label=com.docker.compose.project=jobbi-'+i.name).split()
                if ids:subprocess.run(['docker','rm','-f',*ids],check=False)
                for resource in ('volume','network'):
                    items=output('docker',resource,'ls','-q','--filter','label=com.docker.compose.project=jobbi-'+i.name).split()
                    if items:subprocess.run(['docker',resource,'rm',*items],check=False)
if __name__=='__main__':
    if os.environ.get('GITHUB_ACTIONS')!='true':raise ValueError('Disposable CI only')
    manifest=json.loads(Path(sys.argv[1]).read_text())
    r.validate_manifest(manifest,manifest['tag'])
    test(manifest,'music');test(manifest,'movies')
