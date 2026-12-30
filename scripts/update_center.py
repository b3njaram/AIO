"""One-click owner updates and host-local monthly discovery.

The schedule is independent of browser sessions. Installation can be opted in
or started with one click. An approved release uses the existing transactional
migration path; no available release means no unnecessary restart.
"""
import contextlib
import json
import os
import re
import subprocess
import sys
import time
import threading
from pathlib import Path

from active_instance import resolve
from private_origins import atomic_write
from recovery_fs import read_record
import release_updates as releases
import production_cutover as cutover
from service_disabled import denied_services
from storage_client import busy as storage_busy

ROOT = Path(__file__).resolve().parents[1]
NAME = '.update-center.json'
MONTH = 30 * 86400
DAY = 86400
SOURCES = {'movies': ('backend', 'frontend'), 'navidrome': ('jobbi-music', 'jobbi-quarantine')}
PENDING = ('.upgrade-hold.json', '.backup-running-services', '.production-hold.json',
           '.owner-tmdb-pending', '.pilot-dns-native-pending', '.app-update-intent.json',
           '.service-install-pending.json', '.service-route-pending.json',
           '.service-config-pending.json', '.service-provider-pending.json')
DIGEST = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:/-]*@sha256:[a-f0-9]{64}')


def state(anchor):
    try:
        s = json.loads(read_record(anchor / NAME, private=True))
    except FileNotFoundError:
        return {'enabled': True, 'auto_install': False, 'last_attempt': 0, 'last_success': 0, 'status': 'not_checked', 'groups': [], 'sources': [], 'plan': None}
    if type(s.get('enabled')) is not bool or any(type(s.get(k)) is not int or s[k] < 0 for k in ('last_attempt', 'last_success')):
        raise ValueError('Invalid update schedule')
    if type(s.get('auto_install',False)) is not bool:
        raise ValueError('Invalid automatic install preference')
    return {**s,'auto_install':s.get('auto_install',False)}


def save(anchor, s):
    atomic_write(anchor / NAME, json.dumps(s, separators=(',', ':')).encode(), 0o600)
    return s


def preference(anchor, enabled):
    if type(enabled) is not bool:
        raise ValueError('Expected a boolean update preference')
    s = state(anchor)
    return save(anchor, {**s, 'enabled': enabled})


def install_preference(anchor, enabled):
    if type(enabled) is not bool:
        raise ValueError('Expected a boolean automatic install preference')
    return save(anchor,{**state(anchor),'auto_install':enabled})


def due(s, now):
    return s['enabled'] and now >= s['last_attempt'] + DAY and (
        not s['last_success'] or now >= s['last_success'] + MONTH or s['status'] != 'checked')


def running_rows(i):
    return [r for r in cutover.snapshot(i) if r['running'] and r['service'] not in denied_services(i)]


def source_versions(i, names):
    release = json.loads((i/'release.json').read_text())
    pins = release['source_pins']
    result = []
    for repo, services in SOURCES.items():
        if repo not in pins or not set(services) & names:
            continue
        # Source pins identify the frozen installation recipe. Once every
        # running service for this source is package-managed, its image
        # version (not the old checkout) determines whether it is current.
        running=set(services)&names
        if all(releases.installed_tag(release,s) for s in running):
            continue
        pin = pins[repo]
        latest = None
        try:
            remote = subprocess.check_output(['git', 'ls-remote', 'https://github.com/b3njaram/'+('jobbi-music' if repo=='navidrome' else repo)+'.git', 'HEAD'],
                                             text=True, stderr=subprocess.DEVNULL, timeout=20)
            value = remote.strip().split()
            if len(value) == 2 and value[1] == 'HEAD' and re.fullmatch('[a-f0-9]{40}', value[0]):
                latest = value[0]
        except (OSError, subprocess.SubprocessError):
            pass
        result.append({'id': repo, 'installed': pin, 'latest': latest, 'newer': bool(latest and latest != pin)})
    return result


def image_ids(i):
    try:
        rows=json.loads((i/'image-inventory.json').read_text())['services']
        return {k:v['id'] for k,v in rows.items() if isinstance(v,dict) and re.fullmatch(r'sha256:[a-f0-9]{64}',str(v.get('id','')))}
    except (OSError,ValueError,TypeError,KeyError):return {}


def record_changed_images(anchor,before):
    current=image_ids(resolve(anchor));prior=state(anchor)
    history=dict(prior.get('image_update_history',{}));when=int(time.time())
    for name,image in current.items():
        if name in before and before[name]!=image:history[name]={'image':image,'at':when}
    if history!=prior.get('image_update_history',{}):save(anchor,{**prior,'image_update_history':history})


def group_update_dates(i,groups,prior):
    current=image_ids(i);history=prior.get('image_update_history',{})
    for g in groups:
        dates=[v['at'] for name in g.get('services',[]) if (v:=history.get(name)) and v.get('image')==current.get(name) and type(v.get('at')) is int]
        g['last_updated']=max(dates,default=None)
    return groups


def check_now(anchor, now=None):
    """Called under the stable owner operation lock."""
    now = int(time.time()) if now is None else now
    prior = state(anchor)
    save(anchor, {**prior, 'last_attempt': now, 'status': 'checking'})
    try:
        i = resolve(anchor)
        rows = cutover.snapshot(i)
        names = {r['service'] for r in rows if r['running'] and r['service'] not in denied_services(i)}
        installed = json.loads((i/'release.json').read_text())
        manifest = None
        try:
            manifest = releases.fetch_manifest()
            plan = releases.plan(i, manifest, rows=rows, running_only=True) if manifest else {
                'state': 'no_release', 'installed': installed.get('image_release') or installed['aio_commit'][:12], 'services': []}
        except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
            plan = {'state': 'unknown', 'installed': installed['aio_commit'][:12], 'services': []}
        groups = group_update_dates(i,releases.groups(i, manifest, running_only=True),prior)
        sources = source_versions(i, names)
        partial = plan['state'] == 'unknown' or any(g.get('vendor_state') == 'unknown' for g in groups) or any(not x['latest'] for x in sources)
        return save(anchor, {**prior, 'last_attempt': now, 'last_success': prior['last_success'] if partial else now,
                             'status': 'partial' if partial else 'checked', 'plan': plan, 'groups': groups,
                             'sources': sources, 'running': len(names)})
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        return save(anchor, {**prior, 'last_attempt': now, 'status': 'failed'})


def scheduled(anchor, now=None):
    now = int(time.time()) if now is None else now
    if not due(state(anchor), now) or storage_busy():
        return False
    from owner_recovery import operation_lock
    with operation_lock(anchor):
        if not due(state(anchor), now):
            return False
        result = check_now(anchor, now)
        plan = result.get('plan') or {}
        if result.get('auto_install') and (plan.get('state') == 'available' or any(g.get('vendor_state')=='available' for g in result.get('groups',[]))):
            from owner_recovery import destination
            i=resolve(anchor)
            b=destination(i)
            if b is None:
                releases.write_job(anchor,'backup_required',plan.get('available','upstream'))
            else:
                # Only the same checked approved release; never schedule a
                # vendor migration or an unnecessary refresh of current pins.
                update_all(anchor,destination)
                if not releases.pending(anchor):check_now(anchor)
        return True


def refresh_plan(config, rows, denied):
    """Only refresh running services using the existing frozen recipes.
    A recovered service's immutable image override takes precedence over build.
    Never pull a floating tag or start a stopped service.
    """
    build, pull, skipped = [], [], []
    for row in rows:
        name = row['service']
        if not row['running'] or name in denied:
            continue
        if not releases.SERVICE.fullmatch(name) or name not in config:
            raise ValueError('Unexpected running service')
        spec = config[name]
        ref = spec.get('image', '')
        if DIGEST.fullmatch(ref):
            pull.append(name)
        elif spec.get('build') and not ref:
            build.append(name)
        else:
            skipped.append(name)
    return sorted(build), sorted(pull), sorted(skipped)


def refresh_running(anchor):
    i = resolve(anchor)
    if releases.pending(anchor) or any(os.path.lexists(i/n) for n in PENDING):
        raise ValueError('Complete interrupted maintenance first')
    with contextlib.ExitStack() as stack:
        cutover.lock(i, stack)
        rows = cutover.snapshot(i)
        config = json.loads(cutover.out(cutover.ctl(i, 'config', '--format', 'json')))['services']
        build, pull, skipped = refresh_plan(config, rows, denied_services(i))
        selected = sorted(build + pull)
        if not selected:
            releases.write_job(anchor, 'no_refresh', detail=str(len(skipped)))
            return releases.job(anchor)
        # Prepare every image before recreating any running container.
        activated = False
        releases.write_job(anchor, 'refreshing', detail='0/'+str(len(selected)))
        try:
            commands = [('build', '--pull', *build)] if build else []
            if pull:
                commands.append(('pull', *pull))
            for cmd in commands:
                subprocess.run(cutover.ctl(i, *cmd), check=True, timeout=3600, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if {(r['service'],r['id'],r['running']) for r in cutover.snapshot(i)} != {(r['service'],r['id'],r['running']) for r in rows}:
                raise ValueError('Running services changed while preparing images')
            releases.write_job(anchor, 'refreshing', detail=str(len(selected))+'/'+str(len(selected)))
            # No implicit dependencies, no volume removal, no unreviewed image tags.
            activated = True
            subprocess.run(cutover.ctl(i, 'up', '-d', '--no-deps', '--no-build', '--pull', 'never', *selected),
                           check=True, timeout=1800, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            # Preserve the exact previous running/stopped service set, even
            # when an operator deliberately stopped an otherwise enabled app.
            expected = {r['service']:r['running'] for r in rows}
            deadline = time.monotonic() + 300
            while True:
                current = cutover.snapshot(i)
                actual = {r['service']:r['running'] for r in current}
                if actual == expected and all(r.get('health','none') in ('none','healthy') for r in current if r['running']):
                    break
                if time.monotonic() >= deadline:
                    raise ValueError('Refreshed services did not become healthy')
                time.sleep(5)
            if cutover.lifecycle_ready(i,rows):
                cutover.ready(i)
            cutover.run([sys.executable, str(ROOT/'scripts/release-inventory.py'), str(i), '--record'], 120)
            releases.write_job(anchor, 'refreshed', detail=str(len(selected))+' refreshed; '+str(len(skipped))+' skipped')
        except BaseException:
            # Do not blindly roll database containers back after possible writes.
            # Record actual identities so a later repair/backup can reconcile.
            if activated:
                try:cutover.run([sys.executable, str(ROOT/'scripts/release-inventory.py'), str(i), '--record'], 120)
                except (OSError,ValueError,subprocess.SubprocessError):pass
            releases.write_job(anchor, 'failed')
            raise
        return releases.job(anchor)


def stable_vendor_candidates(i,groups,allow_local_vendor=False):
    """Keep custom recipes and paired applications intact."""
    specs=json.loads(cutover.out(cutover.ctl(i,'config','--format','json')))['services']
    refs={};blocked=False
    for g in groups:
        if g.get('vendor_state')!='available':continue
        candidates=g.get('vendor_candidates',{})
        if not candidates or (g.get('vendor_requires_review') and not allow_local_vendor):blocked=True;continue
        eligible={name:ref for name,ref in candidates.items() if name in specs and (allow_local_vendor or not specs[name].get('build'))}
        if bool(set(eligible)&{'immich-server','immich-machine-learning'}) and not {'immich-server','immich-machine-learning'}<=set(eligible):
            eligible={k:v for k,v in eligible.items() if k not in ('immich-server','immich-machine-learning')}
        if set(eligible)!=set(candidates):blocked=True
        refs.update(eligible)
    return refs,blocked


def update_all(anchor, destination, group=None, allow_local_vendor=False):
    """One owner action: package phase, then remaining verified vendor updates."""
    if releases.pending(anchor):raise ValueError('Recover interrupted update first')
    i=resolve(anchor)
    manifest_unknown=False;package_installed=False;incompatible=False
    try:m=releases.fetch_manifest()
    except (OSError,ValueError,TypeError,KeyError,subprocess.SubprocessError):m=None;manifest_unknown=True
    if m:
        p=releases.plan(i,m,group=group,running_only=True)
        if p['state']=='available':
            b=destination(i)
            if b is None:
                releases.write_job(anchor,'backup_required',m['tag']);return releases.job(anchor)
            before=image_ids(i)
            result=releases.apply(anchor,b,m['tag'],True,manifest=m,running_only=True,**({'group':group} if group else {}))
            if result.get('state') not in ('complete','current'):return result
            package_installed=result.get('state')=='complete'
            if package_installed:record_changed_images(anchor,before)
            # The transactional update may promote a new production instance.
            i=resolve(anchor)
        elif p['state'] in ('incompatible','unknown'):
            incompatible=p['state']=='incompatible';manifest_unknown|=p['state']=='unknown'
        elif p['state'] not in ('current','no_release'):
            releases.write_job(anchor,p['state'],m['tag']);return releases.job(anchor)
    groups=releases.groups(i,m,running_only=True)
    if group:groups=[g for g in groups if g['id']==group]
    refs,blocked=(stable_vendor_candidates(i,groups,allow_local_vendor=allow_local_vendor) if allow_local_vendor else stable_vendor_candidates(i,groups)) if any(g.get('vendor_state')=='available' for g in groups) else ({},False)
    names={r['service'] for r in running_rows(i)}
    if group:names&=set(next((g['services'] for g in groups),[]))
    # Never send stopped or disabled apps to the direct update transaction.
    refs={k:v for k,v in refs.items() if k in names}
    if bool(set(refs)&{'immich-server','immich-machine-learning'}) and not {'immich-server','immich-machine-learning'}<=set(refs):
        refs={k:v for k,v in refs.items() if k not in ('immich-server','immich-machine-learning')};blocked=True
    sources=source_versions(i,names)
    unknown=manifest_unknown or any(g.get('vendor_state')=='unknown' for g in groups) or any(not x['latest'] for x in sources)
    pending=blocked or any(x['newer'] for x in sources) or incompatible or any(g.get('upstream_newer') and g.get('vendor_state')!='available' for g in groups)
    if refs:
        b=destination(i)
        if b is None:releases.write_job(anchor,'backup_required','upstream');return releases.job(anchor)
        before=image_ids(i)
        result=releases.apply(anchor,b,'upstream',True,group=group,upstream=True,running_only=True,vendor_refs=refs,**({'allow_local_vendor':True} if allow_local_vendor else {}))
        if result.get('state')=='complete':record_changed_images(anchor,before)
        if (pending or unknown) and result.get('state') in ('complete','current'):
            releases.write_job(anchor,'complete_with_remaining','upstream');return releases.job(anchor)
        return result
    if package_installed:
        if pending or unknown:releases.write_job(anchor,'complete_with_remaining',m['tag'])
        else:releases.write_job(anchor,'complete',m['tag'])
    else:releases.write_job(anchor,'review_required' if pending else 'unknown' if unknown else 'current')
    return releases.job(anchor)

def launch(anchor, destination, group=None):
    # Worker owns the same lock as all other mutations. Return immediately,
    # so closing the page or the gateway timing out does not cancel the job.
    from owner_recovery import operation_lock
    accepted = threading.Event()
    outcome = {}
    def worker():
        try:
            with operation_lock(anchor):
                if storage_busy():
                    raise ValueError('Storage maintenance pending')
                releases.write_job(anchor, 'queued')
                outcome['accepted'] = True
                accepted.set()
                try:
                    update_all(anchor, destination, group, allow_local_vendor=True)
                except BaseException:
                    if releases.job(anchor).get('state') not in ('review','rolled_back','failed'):
                        releases.write_job(anchor, 'failed')
                finally:
                    # Cache observed post-update versions while the operation lock
                    # is still held. The browser's status poll waits for this.
                    if not releases.pending(anchor):
                        try:check_now(anchor)
                        except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError):pass
        except (OSError, ValueError, subprocess.SubprocessError):
            if not accepted.is_set():
                outcome['accepted'] = False
        finally:
            accepted.set()
    threading.Thread(target=worker, name='jobbi-update-all', daemon=True).start()
    if not accepted.wait(3) or not outcome.get('accepted'):
        raise ValueError('Another maintenance operation is running')
    return {**releases.job(anchor), 'running': True}


if __name__ == '__main__':
    try:
        if len(sys.argv) != 2:
            raise ValueError('Expected the installed instance')
        scheduled(Path(sys.argv[1]).resolve())
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        # The timer retries next day, and the owner sees the cached state.
        sys.exit(1)
