#!/usr/bin/env python3
"""Single-SSD pilot first boot. Explicit installer disk selection; never formats an existing LV."""
import ipaddress,json,os,pwd,re,shutil,subprocess,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
DATA=Path('/srv/jobbi-data')
LV=Path('/dev/ubuntu-vg/jobbi-data')
STATE=Path('/var/lib/jobbi')
APPS='music,movies,photos,files,passwords,tasks,monitor'
def out(*cmd):return subprocess.check_output(cmd,text=True).strip()
def run(*cmd,**kw):subprocess.run(cmd,check=True,**kw)
def data_volume():
    root=out('findmnt','-n','-o','SOURCE','--target','/')
    if Path(root).resolve()!=Path('/dev/ubuntu-vg/ubuntu-lv').resolve():raise ValueError('Select guided Ubuntu LVM on the approved SSD')
    rows=json.loads(out('vgs','--reportformat','json','--units','b','--nosuffix','-o','vg_name,pv_count,vg_free','ubuntu-vg'))['report'][0]['vg']
    if len(rows)!=1 or int(rows[0]['pv_count'])!=1:raise ValueError('Require one physical volume in OS VG')
    lvs=json.loads(out('lvs','--reportformat','json','-o','lv_name','ubuntu-vg'))['report'][0]['lv']
    if {x['lv_name'] for x in lvs}-{'ubuntu-lv','jobbi-data'}:raise ValueError('Unexpected existing logical volumes; inspect')
    if not LV.exists():
        free=int(float(rows[0]['vg_free']))//(1024**3);size=min(300,free-8)
        if size<60:raise ValueError('Leave at least 68 GiB free in guided LVM')
        run('lvcreate','-L',str(size)+'G','-n','jobbi-data','ubuntu-vg')
        run('mkfs.ext4','-L','jobbi-data',str(LV))
    if out('blkid','-s','TYPE','-o','value',str(LV))!='ext4':raise ValueError('Existing data LV not ext4; no automatic reformat')
    uuid=out('blkid','-s','UUID','-o','value',str(LV))
    if not re.fullmatch('[a-fA-F0-9-]+',uuid):raise ValueError('Invalid data UUID')
    DATA.mkdir(exist_ok=True)
    if not DATA.is_mount():
        if any(DATA.iterdir()):raise ValueError('Unmounted data directory nonempty')
        run('mount',str(LV),str(DATA))
    run('findmnt','--noheadings','--mountpoint',str(DATA),'--source','UUID='+uuid)
    f=Path('/etc/fstab');matches=[x.split() for x in f.read_text().splitlines() if x.strip() and not x.lstrip().startswith('#') and len(x.split())>1 and x.split()[1]==str(DATA)]
    if matches and (len(matches)!=1 or matches[0][0]!='UUID='+uuid):raise ValueError('Existing fstab entry differs')
    if not matches:
        with f.open('a') as stream:stream.write('UUID='+uuid+' '+str(DATA)+' ext4 defaults 0 2\n')
    run('systemctl','daemon-reload');run('findmnt','--verify')
    return root
def private_ip():
    rows=json.loads(out('ip','-j','-4','route','show','default'))
    if len(rows)!=1 or not rows[0].get('dev'):raise ValueError('Require one default interface on isolated private lab network')
    dev=rows[0]['dev'];rows=json.loads(out('ip','-j','-4','addr','show','dev',dev))
    ips=[x['local'] for row in rows for x in row.get('addr_info',[]) if x.get('scope')=='global']
    if len(ips)!=1 or not any(ipaddress.IPv4Address(ips[0]) in ipaddress.ip_network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):raise ValueError('Require single RFC1918 IPv4 on selected interface')
    return ips[0],str(ipaddress.IPv4Interface(ips[0]+'/'+str(next(x['prefixlen'] for row in rows for x in row.get('addr_info',[]) if x.get('local')==ips[0]))).network)
def setup_service(instance,user):
    addr,network=private_ip();directory=Path('/etc/jobbi/pilot-tls')
    directory.mkdir(parents=True,exist_ok=True,mode=0o750)
    os.chown(directory,0,user.pw_gid)
    cert=directory/'cert.pem';key=directory/'key.pem'
    if cert.exists() or key.exists():raise ValueError('Existing pilot TLS identity; inspect rather than overwrite')
    run('openssl','req','-x509','-newkey','rsa:3072','-sha256','-nodes','-days','7','-subj','/CN=JobbiSoft Home Pilot','-addext','subjectAltName=IP:'+addr,'-keyout',str(key),'-out',str(cert),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    os.chown(key,0,user.pw_gid);key.chmod(0o640);cert.chmod(0o644)
    fp=out('openssl','x509','-in',str(cert),'-noout','-fingerprint','-sha256').split('=',1)[1]
    cfg=directory/'setup.json';cfg.write_text(json.dumps({'address':addr,'network':network,'operator':user.pw_name,'instance':str(instance),'cert':str(cert),'key':str(key),'fingerprint':fp}));cfg.chmod(0o644)
    unit=Path('/etc/systemd/system/jobbi-pilot-setup.service')
    if unit.exists():raise ValueError('Existing setup unit; review')
    unit.write_text('[Unit]\nDescription=Jobbi isolated LAN pairing (pilot)\nAfter=network-online.target docker.service\nWants=network-online.target\nRequires=docker.service\nConflicts=getty@tty3.service\n[Service]\nType=simple\nUser='+user.pw_name+'\nUMask=0077\nRestart=no\nRestartForceExitStatus=75\nRestartSec=3s\nExecStart=/usr/bin/python3 '+str(ROOT/'scripts/setup-web.py')+' '+str(instance)+' --port 18080 --minutes 60 --pilot-lan '+str(cfg)+'\nExecStopPost=+/usr/bin/python3 '+str(ROOT/'scripts/pilot-lan-gateway.py')+'\nStandardOutput=tty\nStandardError=tty\nTTYPath=/dev/tty3\nTTYReset=yes\nTTYVTDisallocate=yes\n[Install]\nWantedBy=multi-user.target\n')
    run('systemctl','daemon-reload')
    # Pairing token expires and is rotated on the physical console only while
    # this initial setup service is running; successful pairing does not restart.
    run('systemctl','start','jobbi-pilot-setup.service')
    if shutil.which('chvt'):run('chvt','3')
def recovery_mode(instance, checkpoint, identity):
    """Only recover this first-boot attempt, before any application resources exist."""
    if checkpoint.is_symlink():
        raise ValueError('Unexpected first-boot checkpoint symlink')
    if checkpoint.exists():
        if checkpoint.stat().st_uid!=os.geteuid() or checkpoint.stat().st_mode&0o077:
            raise ValueError('Unsafe first-boot checkpoint ownership or permissions')
        if json.loads(checkpoint.read_text())!=identity:
            raise ValueError('First-boot checkpoint belongs to another release or operator')
    elif instance.exists() or instance.is_symlink():
        raise ValueError('Existing instance without first-boot checkpoint; refuse overwrite')
    else:
        fd=os.open(checkpoint,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w') as stream:
            json.dump(identity,stream)
            stream.flush()
            os.fsync(stream.fileno())
    if instance.is_symlink():
        raise ValueError('Unexpected instance symlink')
    if not instance.exists():
        return False
    if not instance.is_dir():
        raise ValueError('Existing instance is not a directory')
    prepared=instance/'.install-prepared'
    if prepared.is_symlink():
        raise ValueError('Unexpected preparation checkpoint symlink')
    if prepared.exists():
        print('Found prepared installation; resuming build with existing configuration',flush=True)
        return True
    # Source preparation may have been interrupted before configuration existed.
    # Retain the partial tree privately; never remove files or Docker resources.
    archive=instance.with_name(instance.name+'-incomplete-'+str(time.time_ns()))
    if archive.exists():
        raise ValueError('Recovery archive already exists')
    instance.rename(archive)
    print('Preserved incomplete preparation at '+str(archive),flush=True)
    return False

def main():
    if os.geteuid()!=0 or out('git','-C',str(ROOT),'rev-parse','HEAD')!=Path('/etc/jobbi/pilot-revision').read_text().strip():raise ValueError('Pinned root checkout required')
    user=pwd.getpwuid(1000)
    if not re.fullmatch(r'[a-z][a-z0-9_-]{0,31}',user.pw_name):raise ValueError('Invalid first Ubuntu operator')
    if out('docker','ps','-aq'):raise ValueError('Existing Docker containers: refuse automatic provisioning')
    for resource,command in [('volumes',['volume','ls']),('networks',['network','ls'])]:
        if out('docker',*command,'-q','--filter','label=com.docker.compose.project=jobbi-laptop-test'):
            raise ValueError('Existing first-boot Docker '+resource+'; preserve for review')
    root=data_volume();os.chown(DATA,user.pw_uid,user.pw_gid)
    STATE.mkdir(mode=0o700,exist_ok=True)
    checkpoint=STATE/'pilot-install-attempt.json'
    instance=DATA/'laptop-test'
    resume=recovery_mode(instance,checkpoint,{'revision':out('git','-C',str(ROOT),'rev-parse','HEAD'),'uid':user.pw_uid,'operator':user.pw_name})
    run('usermod','-aG','docker',user.pw_name)
    run(sys.executable,str(ROOT/'scripts/boot-guard.py'),str(DATA),'--apply')
    env={**os.environ,'GIT_CONFIG_COUNT':'1','GIT_CONFIG_KEY_0':'safe.directory','GIT_CONFIG_VALUE_0':str(ROOT),'HOME':user.pw_dir}
    prefix=['runuser','-u',user.pw_name,'--']
    if not resume:
        run(*prefix,sys.executable,str(ROOT/'scripts/preflight.py'),'--data-root',str(DATA),'--apps',APPS,env=env)
    run(*prefix,sys.executable,str(ROOT/'scripts/install.py'),'--name','laptop-test','--data-root',str(DATA),'--apps',APPS,'--bind','127.0.0.1','--music-admin',user.pw_name,'--tz','America/Ciudad_Juarez',*(['--resume-prepared'] if resume else []),env=env)
    for attempt in range(30):
        if subprocess.run([*prefix,'bash',str(ROOT/'scripts/verify.sh'),str(instance)],env=env).returncode==0:break
        time.sleep(10)
    else:raise ValueError('Services not ready; preserve instance for review')
    # Link the instance's own provider before pairing. The movie account step
    # retries if the provider was temporarily unavailable during first boot.
    try:
        run(*prefix,sys.executable,str(ROOT/'scripts/connect-movies.py'),str(instance),env=env,timeout=360)
    except (OSError,subprocess.SubprocessError):
        print('Prowlarr connection pending; retry during movie account setup',flush=True)
    devices=[]
    # Select only physical disk ancestry of the approved OS LV.
    rows=json.loads(out('lsblk','-J','-s','-p','-o','NAME,TYPE',root))['blockdevices']
    def walk(xs):
        for x in xs:
            if x['type']=='disk':devices.append(Path(x['name']).resolve())
            walk(x.get('children',[]))
    walk(rows);aliases=[]
    for d in set(devices):
        match=sorted(x for x in Path('/dev/disk/by-id').glob('*') if re.fullmatch('[A-Za-z0-9_.:+-]+',x.name) and x.resolve()==d)
        if match:aliases.extend(['--smart-device',str(match[0])])
    run(sys.executable,str(ROOT/'scripts/install-health-service.py'),str(instance),'--no-backup','--operator',user.pw_name,'--check-updates',*aliases,'--apply')
    # Install the private networking client without enrolling or accepting DNS/routes.
    try:
        run('bash',str(ROOT/'scripts/customer-remote.sh'))
        # The first appliance operator already has Docker administration rights.
        # Delegate only on this new dedicated host, without enrolling any account.
        run('tailscale','set','--operator='+user.pw_name)
    except (OSError,subprocess.SubprocessError):print('Optional Tailscale package unavailable; local setup continues',flush=True)
    run(sys.executable,str(ROOT/'scripts/backup_drive_broker.py'),'--install','--operator',user.pw_name,'--data',str(DATA))
    owner_unit=Path('/etc/systemd/system/jobbi-owner-console.service')
    if owner_unit.exists():raise ValueError('Existing owner console unit; review')
    owner_unit.write_text('[Unit]\nDescription=Jobbi private owner console\nAfter=docker.service\nRequires=docker.service\nRequiresMountsFor='+str(instance)+'\n[Service]\nUser='+user.pw_name+'\nUMask=0077\nNoNewPrivileges=true\nExecStart=/usr/bin/python3 '+str(ROOT/'scripts/owner_console.py')+' '+str(instance)+'\nRestart=on-failure\n[Install]\nWantedBy=multi-user.target\n')
    run('systemctl','daemon-reload');run('systemctl','enable','--now','jobbi-owner-console.service')
    run(sys.executable,str(ROOT/'scripts/host_update.py'),'install')
    run(sys.executable,str(ROOT/'scripts/technician.py'),'install-cli')
    # Install the vendor's client only; never enroll a tunnel or install shared credentials.
    try:
        run('bash',str(ROOT/'scripts/install-cloudflare-ssh-client.sh'),timeout=300)
    except (OSError,subprocess.SubprocessError):print('Optional Cloudflare SSH client unavailable; local setup continues',flush=True)
    # OpenSSH client support is included but no relay key or account is shared
    # across customer installs. Enable the user manager only during explicit
    # customer/technician support provisioning, not at installation.
    setup_service(instance,user)
    STATE.mkdir(mode=0o700,exist_ok=True);(STATE/'pilot-provisioned').write_text('Installed; browser onboarding and private access pending\n')
    checkpoint.unlink(missing_ok=True)
if __name__=='__main__':
    try:main()
    except (OSError,ValueError,KeyError,subprocess.SubprocessError) as exc:sys.exit('Jobbi first boot stopped: '+str(exc))


