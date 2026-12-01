#!/usr/bin/env python3
"""Explicitly start a stopped exact recovery; never change original routes or volumes."""
import argparse,fcntl,json,os,re,subprocess,sys,time
from pathlib import Path
from private_origins import atomic_write
ROOT=Path(__file__).resolve().parents[1]
def ctl(i,*args):return ['bash',str(ROOT/'scripts/ctl.sh'),str(i),*args]
def activate(i,confirmed):
    if not confirmed:raise ValueError('Confirm original appliance is offline and no duplicate provider account can connect')
    i=i.resolve()
    e=dict(x.split('=',1) for x in (i/'.env').read_text().splitlines() if '=' in x)
    if e.get('INSTANCE_DIR')!=str(i) or e.get('OWNER_UID')!=str(os.getuid()) or os.geteuid()==0 or e.get('BIND_IP')!='127.0.0.1':raise ValueError('Original operator and loopback recovery required')
    with (i/'.backup.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        p=i/'.optional-recovery.json'
        if p.is_symlink() or not p.is_file() or p.stat().st_size>4096:raise ValueError('Missing optional recovery journal')
        m=json.loads(p.read_text())
        if m['state']!='stopped-awaiting-approval' or not re.fullmatch('jobbi-[a-z0-9-]+',m['source_project']):raise ValueError('Existing activation requires review')
        if subprocess.check_output(['docker','ps','-q','--filter','label=com.docker.compose.project='+m['source_project']],text=True).strip():raise ValueError('Original project is still running')
        if any((i/n).exists() for n in ('.private-serve.json','.pilot-lan-client.json','.upgrade-hold.json','.backup-running-services')):raise ValueError('Candidate must remain isolated')
        subprocess.run([sys.executable,str(ROOT/'scripts/release-inventory.py'),str(i),'--compare',str(i/'image-inventory.json')],check=True)
        m['state']='activating';atomic_write(p,json.dumps(m).encode(),0o600)
        try:
            subprocess.run(ctl(i,'--activate-recovered','up','-d','--no-build'),check=True,timeout=600)
            for _ in range(30):
                if subprocess.run(['bash',str(ROOT/'scripts/verify.sh'),str(i)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=60).returncode==0:break
                time.sleep(5)
            else:raise ValueError('Candidate reachability not confirmed')
            m['state']='reachable-awaiting-functional-review'
        except BaseException:
            subprocess.run(ctl(i,'stop'),check=False,timeout=120)
            m['state']='review-required';raise
        finally:atomic_write(p,json.dumps(m).encode(),0o600)
    print('Recovery running on loopback; verify actual data and private access before handoff. Original remains stopped.')
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('instance',type=Path);p.add_argument('--confirm-original-offline',action='store_true');a=p.parse_args()
    activate(a.instance,a.confirm_original_offline)
if __name__=='__main__':main()
