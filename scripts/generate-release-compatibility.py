#!/usr/bin/env python3
"""Derive exact installed contracts from explicitly reviewed base commits."""
import argparse,ast,itertools,json,re,subprocess
from pathlib import Path
from release_updates import version,validate_manifest
ROOT=Path(__file__).resolve().parents[1]
def literal(source,name):
    found=[]
    for n in ast.parse(source).body:
        if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id==name for t in n.targets):found.append(ast.literal_eval(n.value))
    if len(found)!=1:raise ValueError('Expected one literal '+name)
    return found[0]
def contracts(commit):
    if not re.fullmatch('[a-f0-9]{40}',commit):raise ValueError('Full reviewed base SHA required')
    def show(name):return subprocess.check_output(['git','-C',str(ROOT),'show',commit+':'+name],text=True)
    if subprocess.check_output(['git','-C',str(ROOT),'rev-parse',commit+'^{commit}'],text=True).strip()!=commit:raise ValueError('Commit identity mismatch')
    pins=literal(show('scripts/install.py'),'PINS')
    patch=literal(show('scripts/customer_patches.py'),'VERSION')
    if set(pins)!={'navidrome','movies'}:raise ValueError('Review unsupported source selection')
    return [{'aio_commit':commit,'customer_patch_version':patch,'source_pins':{k:pins[k] for k in keys}} for n in range(3) for keys in itertools.combinations(sorted(pins),n)]
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--tag',required=True);p.add_argument('--commits',required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    version(a.tag);commits=[x.strip() for x in a.commits.split(',')]
    if not 1<=len(commits)<=25 or len(set(commits))!=len(commits):raise ValueError('Select 1-25 distinct reviewed commits')
    result=[entry for commit in commits for entry in contracts(commit)]
    validate_manifest({'schema':1,'tag':a.tag,'compatible':result,'images':{'dashboard':'ghcr.io/b3njaram/jobbi-home-dashboard@sha256:'+'a'*64}},a.tag)
    a.output.write_text(json.dumps(result,indent=2)+'\n')
if __name__=='__main__':main()
