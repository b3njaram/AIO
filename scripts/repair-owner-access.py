#!/usr/bin/env python3
"""Restore the missing Owner Tools route on an already-paired LAN appliance.

Run locally as the administrator. No public routes, SSH grants, or credential
resets are made. Existing LAN pairing and all application routes are preserved.
"""
import argparse,fcntl,importlib.util,ipaddress,json,os,pwd,re,stat,subprocess,sys,tempfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
DIR=Path('/etc/jobbi/pilot-tls')
UNIT='jobbi-pilot-gateway.service'
OWNER_UNIT='jobbi-owner-console.service'
spec=importlib.util.spec_from_file_location('gateway',ROOT/'scripts/pilot-lan-gateway.py')
gateway=importlib.util.module_from_spec(spec);spec.loader.exec_module(gateway)

def add_owner_route(text,addr,client):
    # Require the original exact pairing restrictions. Preserve every existing
    # route; obtain only the dedicated owner server block from the generator.
    if any(f'listen {addr}:{port} ssl;' not in text for port in gateway.PORTS) or f'allow {client};' not in text or 'deny all;' not in text:
        raise ValueError('Existing gateway does not match the recorded pairing')
    base=gateway.config(addr,client,owner=False)
    full=gateway.config(addr,client,owner=True)
    prefix=base.rstrip().removesuffix('}')
    if not full.startswith(prefix):raise ValueError('Unexpected gateway generator')
    block=full[len(prefix):].rstrip().removesuffix('}').strip()
    if re.search(r'\blisten\s+[^;]*:18093\b',text):
        if block not in text:raise ValueError('Existing owner listener differs; review it manually')
        return text
    if not text.rstrip().endswith('}'):raise ValueError('Unexpected gateway layout')
    return text.rstrip()[:-1]+block+'\n}\n'

def atomic(path,data,uid,gid,mode):
    fd,tmp=tempfile.mkstemp(prefix='.'+path.name+'-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as out:
            os.fchmod(out.fileno(),mode);os.fchown(out.fileno(),uid,gid)
            out.write(data);out.flush();os.fsync(out.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)

def read_regular(path,owner=None):
    st=path.lstat()
    if not stat.S_ISREG(st.st_mode) or (owner is not None and st.st_uid!=owner) or st.st_size>2_000_000:
        raise ValueError('Unexpected file: '+str(path))
    return path.read_bytes(),st

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply',action='store_true',help='Restore the owner route; keep the existing pairing')
    a=parser.parse_args()
    if os.geteuid()!=0:parser.error('Run locally with sudo')
    cfg=json.loads(read_regular(DIR/'setup.json',0)[0]);i=Path(cfg['instance'])
    if i!=Path('/srv/jobbi-data/laptop-test') or i!=i.resolve():raise ValueError('Unexpected LAN instance')
    user=pwd.getpwnam(cfg['operator'])
    if user.pw_uid!=1000:raise ValueError('Expected original appliance operator')
    addr=gateway.private_ip(cfg['address'])
    client=gateway.private_ip(json.loads(read_regular(i/'.pilot-lan-client.json',user.pw_uid)[0])['client'])
    if client==addr or ipaddress.IPv4Address(client) not in ipaddress.IPv4Network(cfg['network']):raise ValueError('Invalid existing pairing')
    if any((i/n).exists() for n in ('.upgrade-hold.json','.backup-running-services','.pilot-tailnet-approval.json')):raise ValueError('Maintenance or tailnet transaction present; do not apply LAN repair')
    nginx=DIR/'nginx.conf';dashboard=i/'dashboard.json'
    old_ng,ng_stat=read_regular(nginx,0);old_dash,ds=read_regular(dashboard,user.pw_uid)
    data=json.loads(old_dash);url='https://'+addr+':18093/'
    if data.get('owner_url') not in (None,url):raise ValueError('Different owner route exists')
    updated_ng=add_owner_route(old_ng.decode(),addr,client).encode()
    data['owner_url']=url;updated_dash=(json.dumps(data,indent=2)+'\n').encode()
    print('Private Owner Tools route:',url)
    if not a.apply:
        print('Dry run only. Rerun with --apply to restore the route.');return
    def run(*args):subprocess.run(args,check=True)
    operator=['runuser','-u',user.pw_name,'--']
    # The service is already installed by first boot. Never substitute a
    # publicly bound listener or provision remote administration here.
    run('systemctl','is-active','--quiet',UNIT)
    run('systemctl','is-active','--quiet',OWNER_UNIT)
    # Match the appliance maintenance lock without creating a root-owned file
    # in the original operator's instance directory.
    lock_path=i/'.backup.lock'
    if not lock_path.exists():run(*operator,'touch',str(lock_path))
    with os.fdopen(os.open(lock_path,os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK),'r+') as lock:
        st=os.fstat(lock.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=user.pw_uid:raise ValueError('Unexpected maintenance lock')
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        key=i/'.owner-console.json'
        if key.exists() or key.is_symlink():
            # Existing credentials are never overwritten; verify as operator.
            run(*operator,'env','PYTHONPATH='+str(ROOT/'scripts'),sys.executable,'-c','from owner_console import enabled;from pathlib import Path;import sys;sys.exit(0 if enabled(Path(sys.argv[1])) else 1)',str(i))
        else:
            print('Save the initial Owner Tools password printed below:',flush=True)
            run(*operator,sys.executable,str(ROOT/'scripts/owner_console.py'),str(i),'--create-code')
        ctl=[*operator,'bash',str(ROOT/'scripts/ctl.sh'),str(i),'up','-d','--no-deps','--no-build','--pull','never','--force-recreate','dashboard']
        try:
            atomic(nginx,updated_ng,ng_stat.st_uid,ng_stat.st_gid,stat.S_IMODE(ng_stat.st_mode))
            run('/usr/sbin/nginx','-t','-c',str(nginx))
            run('systemctl','reload',UNIT)
            atomic(dashboard,updated_dash,ds.st_uid,ds.st_gid,stat.S_IMODE(ds.st_mode))
            run(*ctl)
        except BaseException:
            atomic(nginx,old_ng,ng_stat.st_uid,ng_stat.st_gid,stat.S_IMODE(ng_stat.st_mode))
            atomic(dashboard,old_dash,ds.st_uid,ds.st_gid,stat.S_IMODE(ds.st_mode))
            subprocess.run(['systemctl','reload',UNIT],check=False)
            subprocess.run(ctl,check=False)
            raise
    print('Open Owner Tools from the already-paired client:',url)
    print('Fleet SSH access remains separately authorized in Owner Tools.')
if __name__=='__main__':main()
