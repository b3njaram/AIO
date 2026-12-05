"""Initialize the disposable music-statistics volume for the non-root agent."""
import json,os,re,subprocess
from pathlib import Path
from provisioning_retry import run_network
from offline_kit import HELPER

def initialize(instance,helper=HELPER,offline=False):
    instance=Path(instance).resolve()
    env=dict(line.split('=',1) for line in (instance/'.env').read_text().splitlines() if '=' in line)
    if 'music' not in env['COMPOSE_PROFILES'].split(','):return
    project=env['COMPOSE_PROJECT_NAME']
    if not re.fullmatch(r'jobbi-[a-z0-9-]+',project) or project!='jobbi-'+instance.name or env['INSTANCE_DIR']!=str(instance):raise ValueError('Invalid customer instance')
    uid=env['OWNER_UID'];gid=env['OWNER_GID']
    if not re.fullmatch(r'[1-9][0-9]{0,9}',uid) or not re.fullmatch(r'[1-9][0-9]{0,9}',gid) or int(uid)>=2**32-1 or int(gid)>=2**32-1:raise ValueError('A non-root music operator is required')
    if uid!=str(os.getuid()) or gid!=str(os.getgid()):raise ValueError('Storage initialization must run as the instance operator')
    volume=project+'_jobbi-stats'
    details=json.loads(subprocess.check_output(['docker','volume','inspect',volume],text=True))[0]
    labels=details.get('Labels') or {}
    if details['Name']!=volume or labels.get('com.docker.compose.project')!=project or labels.get('com.docker.compose.volume')!='jobbi-stats':raise ValueError('Refusing unrelated volume')
    if subprocess.check_output(['docker','ps','-q','--filter','volume='+volume],text=True).strip():raise ValueError('Music statistics must be stopped before initialization')
    if not offline:
        if subprocess.run(['docker','image','inspect',helper],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode:
            run_network(['docker','pull',helper],phase='Music statistics storage helper pull')
    # The only files in this dedicated cache are regenerated statistics.
    # Refuse unknown contents, directories, symlinks and hardlinks. Do not
    # mount the customer music library or recursively change ownership.
    script='set -eu; for f in /stats/* /stats/.[!.]* /stats/..?*; do if [ ! -e "$f" ] && [ ! -L "$f" ]; then continue; fi; case "$f" in /stats/storage.json|/stats/storage.json.tmp) test -f "$f" && test ! -L "$f" && test "$(stat -c %h "$f")" = 1 ;; *) exit 1 ;; esac; done; rm -f /stats/storage.json /stats/storage.json.tmp; chmod 0755 /stats; chown "$1:$2" /stats'
    subprocess.run(['docker','run','--rm','--pull','never','--network','none','--cap-drop','ALL','--cap-add','CHOWN','--cap-add','DAC_OVERRIDE','--cap-add','FOWNER','--security-opt','no-new-privileges','--mount','type=volume,source='+volume+',target=/stats,volume-nocopy',helper,'sh','-ec',script,'sh',uid,gid],check=True)
