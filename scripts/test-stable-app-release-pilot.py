"""Qualify real Music and StreamHub candidate images on a disposable CI VM."""
import json,os,subprocess,sys,tempfile,time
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
        anchor=data/'source'
        try:
            run(sys.executable,str(ROOT/'scripts/install.py'),'--name','source','--data-root',str(data),'--apps',app,'--base-port','18100')
            cutover.ready(anchor)
            marker=anchor/'data/customer-marker';marker.write_text('retained customer data')
            before=json.loads((anchor/'image-inventory.json').read_text())['services']
            assert r.plan(anchor,manifest,app,running_only=True)['state']=='available'
            # Replace only the unpublished feed and independent-drive eligibility
            # on this disposable VM. Real digest pulls, backups, cutover, health
            # and rollback remain active.
            with patch.object(r,'fetch_manifest',return_value=manifest),patch.object(r,'preflight'),patch.object(owner,'destination',return_value=backup),patch.object(center,'stable_vendor_candidates',return_value=({},False)):
                request={'operation':'updates','request':{'action':'update-group','group':app,'consent':True}}
                assert owner.request(anchor,request)['running']
                deadline=time.monotonic()+2700
                while time.monotonic()<deadline:
                    state=owner.request(anchor,{'operation':'updates','request':{'action':'status'}})
                    if not state['running']:break
                    time.sleep(3)
                assert state['state'] in ('complete','complete_with_remaining') and not state['running'],state
            target=resolve(anchor)
            assert target!=anchor and (target/'data/customer-marker').read_text()==marker.read_text()
            installed=json.loads((target/'release.json').read_text())
            assert r.plan(target,manifest,app,running_only=True)['state']=='current'
            for service in before:
                if r.installed_tag(installed,service)==manifest['tag']:
                    actual=json.loads((target/'image-inventory.json').read_text())['services'][service]['id']
                    assert actual==output('docker','image','inspect','--format','{{.Id}}',manifest['images'][service])
            assert any(r.installed_tag(installed,service)==manifest['tag'] for service in before)
            cutover.ready(target)
            cutover.rollback(anchor,True)
            assert resolve(anchor)==anchor and marker.read_text()=='retained customer data'
            assert json.loads((anchor/'image-inventory.json').read_text())['services']==before
            cutover.ready(anchor)
        finally:
            for i in data.iterdir():
                ids=output('docker','ps','-aq','--filter','label=com.docker.compose.project=jobbi-'+i.name).split()
                if ids:subprocess.run(['docker','rm','-f',*ids],check=False)
if __name__=='__main__':
    if os.environ.get('GITHUB_ACTIONS')!='true':raise ValueError('Disposable CI only')
    manifest=json.loads(Path(sys.argv[1]).read_text())
    r.validate_manifest(manifest,manifest['tag'])
    test(manifest,'music');test(manifest,'movies')
