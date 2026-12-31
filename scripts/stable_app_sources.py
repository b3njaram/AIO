"""Stable source selection; preview releases never qualify."""
import re,subprocess
REPOSITORIES={'navidrome':'jobbi-music','movies':'movies'}
BACKFILL={'navidrome':'3c9546248a480c65f194d1ea4efb55af750204bd','movies':'c69bc563008629c8858392d2ac518a7f2dca8f1a'}
BASE='5b6d4c3405188b2c524cb6079c382dea36151060'
def stable(pages):
    rows=[r for page in pages for r in page if r.get('draft') is False and r.get('prerelease') is False and re.fullmatch(r'v?\d+\.\d+\.\d+',r.get('tag_name',''))]
    return max(rows,key=lambda r:tuple(map(int,r['tag_name'].removeprefix('v').split('.'))),default=None)
def resolve(repo,tag):
    url='https://github.com/b3njaram/'+repo+'.git'
    result=subprocess.check_output(['git','ls-remote','--tags',url,'refs/tags/'+tag,'refs/tags/'+tag+'^{}'],text=True,timeout=90)
    refs={ref:sha for sha,ref in (line.split() for line in result.splitlines())}
    sha=refs.get('refs/tags/'+tag+'^{}') or refs.get('refs/tags/'+tag)
    if not sha or not re.fullmatch('[a-f0-9]{40}',sha):raise ValueError('Stable source tag cannot be resolved')
    return sha
