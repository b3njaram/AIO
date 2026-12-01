"""Resolve the stable host instance to its committed production recovery project."""
import json,os,re,sys
from pathlib import Path
from private_origins import atomic_write
JOURNAL='.production-cutover.json'
NAME=re.compile(r'[a-z0-9][a-z0-9-]{0,35}')
def env(i):
    p=i/'.env'
    if p.is_symlink() or not p.is_file():raise ValueError('Invalid instance environment')
    e=dict(x.split('=',1) for x in p.read_text().splitlines() if '=' in x)
    if e.get('INSTANCE_DIR')!=str(i) or e.get('COMPOSE_PROJECT_NAME')!='jobbi-'+i.name:raise ValueError('Instance identity mismatch')
    return e
def sibling(anchor,name):
    if not isinstance(name,str) or not NAME.fullmatch(name):raise ValueError('Invalid recovery instance')
    p=anchor.parent/name
    if p.is_symlink() or p.resolve()!=p or not p.is_dir() or p.stat().st_uid!=anchor.stat().st_uid or p.stat().st_dev!=anchor.stat().st_dev:raise ValueError('Invalid recovery instance path')
    e=env(p);a=env(anchor)
    if e.get('OWNER_UID')!=a.get('OWNER_UID') or e.get('BIND_IP')!='127.0.0.1':raise ValueError('Recovery instance owner or binding mismatch')
    return p
def read(anchor):
    p=anchor/JOURNAL
    if not p.exists() and not p.is_symlink():return None
    if p.is_symlink() or not p.is_file() or p.stat().st_mode&0o077 or p.stat().st_size>131072:raise ValueError('Invalid cutover journal')
    j=json.loads(p.read_text())
    if j.get('schema')!=1 or j.get('anchor')!=anchor.name or j.get('state') not in ('prepared','held','trial','publishing','active','rolling-back','rolled-back','review'):raise ValueError('Invalid cutover state')
    return j
def save(anchor,j):
    atomic_write(anchor/JOURNAL,json.dumps(j,indent=2).encode(),0o600)
    fd=os.open(anchor,os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)
def resolve(anchor):
    anchor=Path(anchor).resolve()
    j=read(anchor)
    if not j:return anchor
    if j['state'] not in ('active','rolled-back'):raise ValueError('Production cutover requires reconciliation')
    target=sibling(anchor,j['target'] if j['state']=='active' else j['source'])
    if (target/'.production-hold.json').exists():raise ValueError('Production instance is held')
    return target
if __name__=='__main__':
    try:print(resolve(Path(sys.argv[1])))
    except (OSError,ValueError,KeyError):sys.exit('Production cutover requires review')
