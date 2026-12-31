"""Select published stable source releases and backfill exact reviewed commits.

Run only inside the serialized application release workflow. A mobile
prerelease, mutable HEAD, or failed check never becomes an appliance release.
"""
import hashlib,json,os,re,subprocess,sys
from pathlib import Path
from release_updates import version
from stable_app_sources import REPOSITORIES,BACKFILL,BASE,stable,resolve
def gh(*args):return subprocess.check_output(['gh',*args],text=True,timeout=120)
def releases(repo):
    return json.loads(gh('api','--paginate','--slurp','repos/b3njaram/'+repo+'/releases?per_page=100'))
def main():
    if os.environ.get('GITHUB_ACTIONS')!='true':raise ValueError('CI only')
    out=Path(sys.argv[1]);out.mkdir(exist_ok=True)
    provenance={};pins={}
    for key,repo in REPOSITORIES.items():
        selected=stable(releases(repo));tag=selected['tag_name'] if selected else None
        sha=resolve(repo,tag) if tag else BACKFILL[key]
        provenance[key]={'repository':repo,'tag':tag,'commit':sha}
        pins[key]=sha
    rows=[r for page in releases('AIO') for r in page]
    tags=[]
    for r in rows:
        try:tags.append((version(r['tag_name']),r))
        except ValueError:continue
    published=[(v,r) for v,r in tags if not r['draft'] and not r['prerelease']]
    current=max(published,key=lambda pair:pair[0],default=None)
    revision=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()
    reviewed=sorted({BASE,revision,"c948ef8a3e5f48ac22989b1a504bc05a92ecf422"})
    if current:
        # Carry forward an already qualified exact contract, not every commit
        # in the repository. Do not publish an update which drops installed bases.
        tag=current[1]['tag_name']
        manifest_path=out/'previous.json'
        subprocess.run(['gh','release','download',tag,'--pattern','jobbi-update.json','--output',str(manifest_path)],check=True)
        oldmanifest=json.loads(manifest_path.read_text())
        reviewed=sorted(set(reviewed)|{c['aio_commit'] for c in oldmanifest['compatible']})
        assets={a['name'] for a in current[1]['assets']}
        if 'jobbi-sources.json' in assets:
            prev=out/'previous-sources.json'
            subprocess.run(['gh','release','download',tag,'--pattern','jobbi-sources.json','--output',str(prev)],check=True)
            old=json.loads(prev.read_text())
            for key,value in old.items():
                before=value.get('tag');after=provenance[key]['tag']
                if before and (not after or tuple(map(int,after.removeprefix('v').split('.')))<tuple(map(int,before.removeprefix('v').split('.')))):
                    raise ValueError('Stable source release disappeared or regressed')
                if before and before==after and value['commit']!=provenance[key]['commit']:
                    raise ValueError('Previously published stable tag was moved')
            if old==provenance and revision in {c['aio_commit'] for c in oldmanifest['compatible']}:
                print('No new source release or compatibility revision');return
    major,minor,patch=max((v for v,r in tags),default=(1,0,0))
    next_tag=f'jobbi-home-v{major}.{minor}.{patch+1}'
    (out/'pins.json').write_text(json.dumps(pins))
    (out/'jobbi-sources.json').write_text(json.dumps(provenance,sort_keys=True,indent=2)+'\n')
    with open(os.environ['GITHUB_OUTPUT'],'a') as f:f.write(f'tag={next_tag}\ncommits={",".join(reviewed)}\n')
if __name__=='__main__':main()
