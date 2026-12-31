#!/usr/bin/env python3
"""Build a complete immutable application-image release on a disposable CI host.

No customer data or real provider account is used. Nothing is published unless
the operator explicitly runs the distribution workflow. Host OS, host services,
frozen Compose schema and mounted source migrations are a separate release path.
"""
import argparse,hashlib,json,os,re,subprocess,sys,tempfile
from pathlib import Path
from install import PINS
from customer_patches import VERSION
from pilot_media import credentials,soulseek,invidious,invidious_credentials,merge_services,local_transfer_source,local_fallback_source
from release_updates import version,validate_manifest
from provisioning_retry import run_network
ROOT=Path(__file__).resolve().parents[1]
PROFILES='music,movies,photos,files,passwords,tasks,monitor,dns'
EXPECTED={'dashboard','navidrome','jobbi-music','jobbi-social-db','jobbi-storage-agent','jobbi-quarantine','prowlarr','torrserver','backend','frontend','immich-server','immich-machine-learning','immich-redis','immich-db','nextcloud','nextcloud-db','vaultwarden','vikunja','vikunja-db','pihole','uptime-kuma','slskd','invidious','invidious-db','invidious-companion'}
def run(*args):subprocess.run(args,check=True)
def out(*args):return subprocess.check_output(args,text=True).strip()
def compatibility(path):
    value=json.loads(path.read_text())
    # Validate using the same strict manifest contract as the appliance.
    validate_manifest({'schema':1,'tag':'jobbi-home-v0.0.1','compatible':value,'images':{'dashboard':'ghcr.io/b3njaram/jobbi-home-dashboard@sha256:'+'a'*64}},'jobbi-home-v0.0.1')
    return value
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--tag',required=True);p.add_argument('--compatible',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--source-pins',type=Path)
    a=p.parse_args();version(a.tag)
    if os.environ.get('GITHUB_ACTIONS')!='true' or os.geteuid()==0:raise ValueError('Run only as non-root operator on dedicated disposable CI')
    compatible=compatibility(a.compatible)
    if out('docker','ps','-aq'):raise ValueError('Require a fresh disposable Docker host')
    with tempfile.TemporaryDirectory(prefix='jobbi-release-build-') as tmp:
        parent=Path(tmp);i=parent/'laptop-test'
        run(sys.executable,str(ROOT/'scripts/install.py'),'--name',i.name,'--data-root',str(parent),'--apps',PROFILES,'--base-port','18080','--local-dns-port','18094','--prepare-only',*(['--release-source-pins',str(a.source_pins.resolve())] if a.source_pins else []))
        # Build a universal music image. Both optional adapters are activated
        # only by instance-local environment flags, never by embedded credentials.
        server=i/'sources/navidrome/jobbi-music/server'
        file=server/'index.js';file.write_text(local_transfer_source(file.read_text()))
        (server/'jobbi-local-transfers.mjs').write_bytes((ROOT/'scripts/pilot-soulseek-transfers.mjs').read_bytes())
        file=server/'invidious.js';file.write_text(local_fallback_source(file.read_text()))
        media={'services':{}}
        merge_services(media,soulseek(i,os.getuid(),os.getgid(),credentials()))
        pins=json.loads((ROOT/'deploy/invidious-pilot.json').read_text())
        source=i/'data/pilot-media/invidious-source'
        source.mkdir(parents=True)
        run('git','init',str(source))
        run_network(['git','-C',str(source),'fetch','--depth=1','https://github.com/iv-org/invidious.git',pins['source_commit']],phase='Fetching reviewed Invidious build fixture')
        run('git','-C',str(source),'checkout','--detach','FETCH_HEAD')
        assert out('git','-C',str(source),'rev-parse','HEAD')==pins['source_commit']
        extra=invidious(i,pins['images'],source,invidious_credentials())
        merge_services(media,extra['services']);media['volumes']=extra['volumes']
        overlay=i/'deployment/pilot-media.json'
        overlay.write_text(json.dumps(media));overlay.chmod(0o600)
        ctl=['bash',str(ROOT/'scripts/ctl.sh'),str(i)]
        # No docker compose up: never log into a provider or run customer apps.
        # Create stopped containers solely to resolve built image identities.
        run_network([*ctl,'create','--build'],phase='Building all release images')
        ids=out('docker','ps','-aq','--filter','label=com.docker.compose.project=jobbi-'+i.name).splitlines()
        images={}
        for cid in ids:
            service,identity,running=out('docker','inspect','--format','{{index .Config.Labels "com.docker.compose.service"}}|{{.Image}}|{{.State.Running}}',cid).split('|')
            if running!='false' or service in images or service not in EXPECTED or not re.fullmatch('sha256:[a-f0-9]{64}',identity):raise ValueError('Unexpected release build inventory')
            images[service]=identity
        if set(images)!=EXPECTED:raise ValueError('Release must cover every installed service')
        refs={}
        for service,identity in sorted(images.items()):
            target='ghcr.io/b3njaram/jobbi-home-'+service+':'+a.tag.removeprefix('jobbi-home-')
            run('docker','image','tag',identity,target)
            run_network(['docker','push',target],phase='Publishing immutable release image')
            digests=json.loads(out('docker','image','inspect','--format','{{json .RepoDigests}}',target))
            matches=[x for x in digests if x.startswith(target.rsplit(':',1)[0]+'@sha256:')]
            if len(matches)!=1:raise ValueError('Published image digest not confirmed')
            refs[service]=matches[0]
        manifest={'schema':1,'tag':a.tag,'compatible':compatible,'images':refs}
        validate_manifest(manifest,a.tag)
        a.output.write_text(json.dumps(manifest,indent=2,sort_keys=True)+'\n')
        run(*ctl,'down','--volumes','--remove-orphans')
        print('All',len(refs),'application images published by immutable digest. Manifest ready for draft review.')
if __name__=='__main__':main()

