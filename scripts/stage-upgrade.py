#!/usr/bin/env python3
"""Prepare a stopped side-by-side upgrade from a fresh independent cold backup."""
import argparse
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys

from install import PINS
from customer_patches import VERSION, migrate, apply
from provisioning_retry import run_network
from private_origins import atomic_write
from restore import verified_archives
from task_storage import initialize as initialize_task_storage
from music_stats_storage import initialize as initialize_music_stats

ROOT=Path(__file__).resolve().parents[1]
PREVIOUS_MUSIC_PIN='aa8c8083e33ce24236c38558c71a556e4910299f'
PREVIOUS_MOVIES_PIN='13d6790c7aedac82930e1f09d372a4c72d84c6e0'
PREVIOUS_PINS={'navidrome':{PREVIOUS_MUSIC_PIN,'b3b335ce46be42b0721aa72c262ced4b503adc6a'},'movies':{PREVIOUS_MOVIES_PIN,'a11d9f63f0b5384434a774e8aa0039e6e07670bf','d92fa62a3acffafa952a8af56b614a05571e1079'}}

def compatible_pins(pins,version):
    return all(PINS.get(k)==v or (k in PREVIOUS_PINS and v in PREVIOUS_PINS[k] and version==8)
               for k,v in pins.items())

def migrate_sources(target,release):
    pins=dict(release['source_pins'])
    previous=release['customer_patch_version']
    if not compatible_pins(pins,previous):raise ValueError('Unreviewed source migration')
    updated=set()
    for repo,old in PREVIOUS_PINS.items():
        if pins.get(repo) not in old:continue
        source=target/'sources'/repo
        # Only the stopped restored candidate, never the live source.
        oldmask=os.umask(0o022)
        try:
            run_network(['git','-C',str(source),'fetch','--depth=1','origin',PINS[repo]],phase='Fetching reviewed '+repo+' upgrade')
            subprocess.run(['git','-C',str(source),'checkout','--detach','--force','FETCH_HEAD'],check=True)
            if subprocess.check_output(['git','-C',str(source),'rev-parse','HEAD'],text=True).strip()!=PINS[repo]:
                raise ValueError('New source identity mismatch')
            apply(target,repo)
        finally:os.umask(oldmask)
        pins[repo]=PINS[repo]
        updated.add(repo)
    migrate(target,{k:v for k,v in pins.items() if k not in updated},previous)
    release['source_pins']=pins
    release['customer_patch_version']=VERSION
    # Generate only on this stopped candidate. No plaintext secret in logs.
    path=target/'.env'
    env=dict(x.split('=',1) for x in path.read_text().splitlines() if '=' in x)
    if not re.fullmatch('[a-f0-9]{64}',env.get('MUSIC_QUARANTINE_SECRET','')):
        env['MUSIC_QUARANTINE_SECRET']=secrets.token_hex(32)
        atomic_write(path,''.join(k+'='+v+'\n' for k,v in env.items()).encode(),0o600)



def git(*args):
    return subprocess.check_output(['git','-C',str(ROOT),*args])


def check_release(instance,old,new):
    if not all(re.fullmatch('[a-f0-9]{40}',sha) for sha in (old,new)) or old==new:
        raise ValueError('Specify two distinct full Git commit IDs')
    if git('rev-parse','HEAD').decode().strip()!=new or git('status','--porcelain').strip():
        raise ValueError('Use a clean checkout of the requested target revision')
    subprocess.run(['git','-C',str(ROOT),'merge-base','--is-ancestor',old,new],check=True)
    release=json.loads((instance/'release.json').read_text())
    if release['aio_commit']!=old:
        raise ValueError('Installed release differs from expected source')
    if release['customer_patch_version'] not in (2,3,4,5,6,7,VERSION) or not compatible_pins(release['source_pins'],release['customer_patch_version']):
        raise ValueError('This transition requires a reviewed source migration')
    frozen=instance/'deployment'
    names=git('ls-tree','-r','--name-only',old,'deploy').decode().splitlines()
    expected={name.removeprefix('deploy/') for name in names}
    actual={str(p.relative_to(frozen)) for p in frozen.rglob('*') if not p.is_dir()}
    if actual-{'recovery-images.json'}!=expected:
        raise ValueError('Review locally customized deployment before upgrading')
    for name in names:
        p=frozen/name.removeprefix('deploy/')
        if p.is_symlink() or p.read_bytes()!=git('show',old+':'+name):
            raise ValueError('Frozen service configuration differs from recorded release')
    return release


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('instance',type=Path)
    p.add_argument('backup_root',type=Path)
    p.add_argument('--from-commit',required=True)
    p.add_argument('--to-commit',required=True)
    p.add_argument('--name',required=True)
    p.add_argument('--base-port',type=int,required=True)
    p.add_argument('--minimum-free-gib',type=int,default=50)
    p.add_argument('--prepare',action='store_true',help='Approve cold backup downtime and creation of a separate stopped upgrade')
    p.add_argument('--hold-source',action='store_true',help='Keep original stopped after final verified backup; approved maintenance window only')
    a=p.parse_args()
    i=a.instance.resolve()
    if any((i/n).exists() or (i/n).is_symlink() for n in ('.pilot-dns-native-pending','deployment/pilot-media.json','deployment/pilot-network.json','data/pilot-media','data/pilot-pihole')):p.error('Optional-service backup/restore qualification required before update; source unchanged')
    if (i/'.service-uninstalled.json').exists():p.error('Reinstall retained applications in stopped state before staging a reviewed schema migration; original unchanged')
    backup=a.backup_root.resolve()
    if not re.fullmatch('[a-z0-9][a-z0-9-]{0,35}',a.name) or not 1024<=a.base_port<=65524:
        p.error('Invalid candidate name or port range')
    target=i.parent/a.name
    if target.exists() or target.is_symlink():p.error('A new candidate instance is required')
    if not backup.is_dir() or backup.stat().st_dev==i.stat().st_dev or backup in i.parents or i in backup.parents:
        p.error('Mount a separate backup filesystem')
    if a.minimum_free_gib<1 or shutil.disk_usage(backup).free<a.minimum_free_gib*1024**3:
        p.error('Insufficient independent backup capacity')
    release=check_release(i,a.from_commit,a.to_commit)
    env=dict(x.split('=',1) for x in (i/'.env').read_text().splitlines() if '=' in x)
    if 'photos' in env.get('COMPOSE_PROFILES','').split(',') and 'immich-queue:/data' not in (i/'deployment/compose.yaml').read_text():
        p.error('Legacy photo queue storage requires a reviewed migration before staging; retain the original volumes')
    if env['INSTANCE_DIR']!=str(i) or env['BIND_IP']!='127.0.0.1':
        p.error('Only dedicated loopback instances support staged upgrades')
    if a.hold_source and any((i/n).exists() for n in ('.private-serve.json','.backup-running-services','.upgrade-hold.json')):p.error('Disable source private routes and reconcile existing backup or upgrade first')
    if a.hold_source and any(x.get('url') for x in json.loads((i/'dashboard.json').read_text())['apps']):p.error('Restore source local origins before final hold')
    if not a.prepare:
        print('Preflight passed. --prepare cold-backs up the source, verifies exact recovery, and prepares a stopped candidate at',target)
        return
    os.umask(0o077)
    # Use the path reported by this invocation. Concurrent operator backups can
    # never cause selection of a different customer's archive.
    result=subprocess.run(['bash',str(ROOT/'scripts/backup.sh'),str(i),str(backup),*(['--hold-for-upgrade'] if a.hold_source else [])],check=True,stdout=subprocess.PIPE,text=True)
    completed=[s.removeprefix('Backup: ').split(' (',1)[0] for s in result.stdout.splitlines() if s.startswith('Backup: ')]
    if len(completed)!=1:raise ValueError('Backup did not report one completed archive')
    snapshot=Path(completed[0])
    if snapshot.parent!=backup or not snapshot.name.startswith(env['COMPOSE_PROJECT_NAME']+'-'):
        raise ValueError('Unexpected backup identity')
    verified_archives(snapshot)
    subprocess.run([sys.executable,str(ROOT/'scripts/restore.py'),str(snapshot),'--require-exact-images','--name',a.name,'--data-root',str(i.parent),'--base-port',str(a.base_port)],check=True)
    migrate_sources(target,release)
    # Prior deployment, pre-upgrade data, and original running services are retained.
    if (target/'deployment.previous').exists():raise ValueError('Unexpected staged configuration')
    candidate=target/'deployment.next'
    shutil.copytree(ROOT/'deploy',candidate)
    (target/'deployment').rename(target/'deployment.previous')
    candidate.rename(target/'deployment')
    ctl=['bash',str(ROOT/'scripts/ctl.sh'),str(target)]
    subprocess.run([*ctl,'config','--quiet'],check=True)
    subprocess.run([*ctl,'create','--build','--force-recreate'],check=True)
    initialize_task_storage(target)
    initialize_music_stats(target)
    release['aio_commit']=a.to_commit
    (target/'release.json').write_text(json.dumps(release,indent=2)+'\n')
    (target/'upgrade.json').write_text(json.dumps({'source':str(i),'backup':str(snapshot),'from':a.from_commit,'to':a.to_commit,'state':'stopped-awaiting-validation','source_held':a.hold_source},indent=2)+'\n')
    print('Prepared stopped candidate:',target)
    print('Review outbound integrations and origin settings before isolated testing. Original remains authoritative until explicitly accepting a validated cutover.')
    print('To abandon a trial after starting it, stop the candidate with ctl.sh. Retain both data sets. Reconcile any post-cutover writes manually.')


if __name__=='__main__':
    try:main()
    except (OSError,ValueError,KeyError,subprocess.CalledProcessError) as e:sys.exit('Upgrade stopped: '+str(e))

