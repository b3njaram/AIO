#!/usr/bin/env python3
"""Publish a minimal read-only, instance-local health snapshot. No secrets, paths or disk serials."""
import argparse,datetime as dt,json,os,re,subprocess,sys,tempfile
from pathlib import Path
from diagnostics import inspect
from backup_mount import mount_identity
from storage_manager import snapshot as storage_snapshot
from maintenance_alerts import alerts
from power_management import snapshot as power_snapshot
ROOT=Path(__file__).resolve().parents[1]
def now():return dt.datetime.now(dt.timezone.utc)
def update_status(release,check=False):
    if not check:return {'state':'not_checked'}
    try:
        r=subprocess.run(['git','ls-remote','--tags','https://github.com/b3njaram/AIO.git','refs/tags/jobbi-home-v*'],capture_output=True,text=True,timeout=20,check=True)
        tags={}
        for line in r.stdout.splitlines():
            sha,_,tag=line.partition('\t')
            m=re.fullmatch(r'refs/tags/(jobbi-home-v(\d+)\.(\d+)\.(\d+))(\^\{\})?',tag)
            if m and re.fullmatch('[0-9a-f]{40}',sha):
                version=tuple(map(int,m.group(2,3,4)))
                if m[5] or version not in tags:
                    tags[version]=(m[1],sha)
        if not tags:return {'state':'no_approved_release'}
        tag,sha=tags[max(tags)]
        return {'state':'current' if sha==release.get('aio_commit') else 'review_available','release':tag}
    except (OSError,subprocess.SubprocessError,ValueError):return {'state':'unknown'}
def backup_destination(instance,dest,expected):
    # Local owner dashboard only; share-health exports an explicit allowlist.
    if dest is None:return {'state':'not_configured'}
    result={'state':'mount_unavailable','label':dest.name or 'filesystem root'}
    try:
        if not dest.is_dir() or instance.stat().st_dev==dest.stat().st_dev or mount_identity(dest)!=expected:return result
        import shutil
        d=shutil.disk_usage(dest)
        result.update(state='available',identity=expected[:12],total_bytes=d.total,free_bytes=d.free)
    except (OSError,ValueError,TypeError,subprocess.SubprocessError):pass
    return result

def summarize(instance,dest,expected,devices=(),check_updates=False):
    diag=inspect(instance,devices);release=json.loads((instance/'release.json').read_text())
    backup={'state':'not_configured' if dest is None else 'not_verified'}
    try:
        if dest is None:pass
        elif not dest.is_dir() or mount_identity(dest)!=expected:backup={'state':'mount_unavailable'}
        else:
            m=json.loads((instance/'maintenance.json').read_text())
            stamp=m.get('verified_backup')
            if stamp and re.fullmatch(re.escape(diag['project'])+r'-\d{8}T\d{6}Z',stamp) and (dest/stamp/'SHA256SUMS').is_file():
                when=dt.datetime.strptime(stamp.rsplit('-',1)[-1],'%Y%m%dT%H%M%SZ').replace(tzinfo=dt.timezone.utc)
                backup={'state':'stale' if (now()-when).days>=8 else 'verified','at':when.isoformat()}
            elif stamp:backup={'state':'review'}
            if any('backup' in x.lower() and ('fail' in x.lower() or 'older' in x.lower()) for x in m.get('alerts',[])):backup['state']='review'
    except (OSError,ValueError,KeyError,subprocess.SubprocessError):pass
    if any((instance/n).exists() for n in ('.pilot-dns-native-pending','deployment/pilot-network.json','data/pilot-pihole','.owner-tmdb-pending')):backup={'state':'review'}
    recovery={'state':'idle'}
    try:
        r=json.loads((instance/'recovery-state.json').read_text());state=r.get('state')
        if state in ('preparing','candidate_ready','trial_reachable','review_required','rolled_back','accepted','candidate_accepted'):recovery={'state':state}
    except (OSError,ValueError):pass
    smart=diag['smart'] if isinstance(diag['smart'],list) else []
    # Keep raw diagnostics private. Provide only safe health categories, not hardware IDs.
    return {'at':now().isoformat(),'data_free_percent':diag['data_free_percent'],'docker_free_percent':diag['docker_free_percent'],'ram_gib':diag['ram_gib'],'temperature_c':[x['celsius'] for x in diag['thermal_zones'] if isinstance(x.get('celsius'),(int,float))],'drives':[{'state':x['state'],'temperature_c':x.get('temperature_c')} for x in smart],'storage':storage_snapshot(instance),'recovery':recovery,'service_alert_count':len(diag['alerts']),'backup':backup,'backup_destination':backup_destination(instance,dest,expected),'updates':update_status(release,check_updates),'onboarding':sorted(set(json.loads((instance/'onboarding.json').read_text()))&set('music navidrome movies photos files passwords tasks dns monitor remote'.split())) if (instance/'onboarding.json').exists() else []}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('instance',type=Path);p.add_argument('backup',type=Path,nargs='?');p.add_argument('--expected-backup-mount');p.add_argument('--no-backup',action='store_true');p.add_argument('--smart-device',action='append',default=[]);p.add_argument('--check-updates',action='store_true');a=p.parse_args()
    if a.no_backup != (a.backup is None) or (not a.no_backup and not a.expected_backup_mount):p.error('Provide backup and mount identity, or explicitly --no-backup')
    from active_instance import resolve
    i=resolve(a.instance);out=i/'data/.dashboard-metrics'
    # Owner-selected mounted destination can supply the read-only health view.
    # Systemd-configured backup destination always takes precedence.
    if a.no_backup:
        try:
            cfg=i/'.owner-backup.json'
            if not cfg.is_symlink() and cfg.is_file() and cfg.stat().st_size<=4096:
                chosen=json.loads(cfg.read_text())['mount'];rows=json.loads(subprocess.check_output(['findmnt','--json','--list','--output','TARGET,FSTYPE'],text=True))['filesystems']
                for row in rows:
                    m=Path(row['target']);b=m/'JobbiSoft-backups'
                    if row['fstype'] not in ('ext4','xfs','btrfs') or not any(root in m.parents for root in map(Path,('/mnt','/media','/run/media'))):continue
                    if m.is_symlink() or m.resolve()!=m or b.is_symlink() or not b.is_dir() or b.stat().st_mode&0o077:continue
                    if b.stat().st_dev==i.stat().st_dev or mount_identity(b)!=chosen:continue
                    from backup_drive_client import check as check_drive
                    check_drive(b,chosen)
                    a.backup=b;a.expected_backup_mount=chosen;break
        except (OSError,ValueError,KeyError,subprocess.SubprocessError):pass
    if not out.is_dir() or out.is_symlink():p.error('Metrics directory missing or unsafe')
    payload=summarize(i,a.backup.resolve() if a.backup else None,a.expected_backup_mount,a.smart_device,a.check_updates)
    # Fresh connected installers use the operator-owned monthly cache rather
    # than querying GitHub every 15 minutes from the privileged health job.
    if not a.check_updates:
        try:
            from recovery_fs import read_record
            cached=json.loads(read_record(a.instance.resolve()/'.update-center.json',private=True))
            plan=cached.get('plan') or {}
            if cached.get('enabled') and cached.get('status') in ('checked','partial'):
                label={'available':'review_available','current':'current','no_release':'no_approved_release','unknown':'unknown'}.get(plan.get('state'),'unknown')
                payload['updates']={'state':label}
                tag=plan.get('available')
                if isinstance(tag,str) and re.fullmatch(r'jobbi-home-v[0-9]+\.[0-9]+\.[0-9]+',tag):
                    payload['updates']['release']=tag
        except (OSError,ValueError,TypeError,KeyError):pass
    payload['power']=power_snapshot(i)
    payload['notifications']={'active':alerts(payload)}
    with tempfile.NamedTemporaryFile(dir=out,delete=False) as tmp:
        try:
            tmp.write(json.dumps(payload).encode());tmp.flush();os.fchmod(tmp.fileno(),0o644);os.replace(tmp.name,out/'health.json')
        finally:Path(tmp.name).unlink(missing_ok=True)
if __name__=='__main__':
    try:main()
    except (OSError,ValueError,KeyError,subprocess.SubprocessError) as e:sys.exit('Health snapshot unavailable: '+type(e).__name__)
