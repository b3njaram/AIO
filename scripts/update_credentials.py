#!/usr/bin/env python3
"""Optional per-appliance read-only access to JobbiSoft's private artifacts."""
import os,pwd,re,stat,sys,tempfile,urllib.request
from pathlib import Path

REPOS={'b3njaram/AIO','b3njaram/navidrome','b3njaram/jobbi-music','b3njaram/movies'}
FILE='github-read-token'
def token_path():
    return Path(pwd.getpwuid(os.getuid()).pw_dir)/'.config/jobbi'/FILE
def read_token():
    p=token_path()
    try:fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    except FileNotFoundError:return None
    with os.fdopen(fd,'r') as stream:
        s=os.fstat(stream.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.getuid() or s.st_mode&0o077:raise ValueError('Invalid private GitHub token file')
        value=stream.read(1025).strip()
    if not re.fullmatch(r'[A-Za-z0-9_]{20,1024}',value):raise ValueError('Invalid GitHub token')
    return value
def store_token(value):
    if not re.fullmatch(r'[A-Za-z0-9_]{20,1024}',value):raise ValueError('Invalid GitHub token')
    p=token_path();p.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    if p.parent.is_symlink() or p.parent.stat().st_uid!=os.getuid() or p.parent.stat().st_mode&0o077:raise ValueError('Use a private Jobbi credential directory')
    with tempfile.NamedTemporaryFile(dir=p.parent,delete=False) as f:
        tmp=Path(f.name)
        try:
            f.write(value.encode());f.flush();os.fchmod(f.fileno(),0o600);os.fsync(f.fileno());os.replace(tmp,p)
        finally:tmp.unlink(missing_ok=True)
def git_args():
    # Reset unrelated helpers for these pinned fetches. Only the exact three
    # repository paths below may receive the optional read-only token.
    return ['git','-c','credential.helper=','-c','credential.useHttpPath=true','-c',
            'credential.helper=!/usr/bin/python3 /opt/jobbi-aio/scripts/update_credentials.py git','-c','credential.interactive=false']
def git_get(stream=sys.stdin):
    fields={}
    for line in stream:
        if not line.strip():break
        k,_,v=line.rstrip('\n').partition('=');fields[k]=v
    path=fields.get('path','').removesuffix('.git')
    if fields.get('protocol')!='https' or fields.get('host')!='github.com' or path not in REPOS:return
    value=read_token()
    if value:print('username=x-access-token\npassword='+value)
class NoCredentialRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        if not newurl.startswith("https://"):raise ValueError("HTTPS artifact redirect required")
        new=super().redirect_request(req,fp,code,msg,headers,newurl)
        if new:new.remove_header('Authorization')
        return new
def open_asset(req,timeout=20):
    return urllib.request.build_opener(NoCredentialRedirect()).open(req,timeout=timeout)

if __name__=='__main__':
    if sys.argv[1:]==['git','get']:git_get()
    elif sys.argv[1:]==['store']:
        store_token(sys.stdin.read(1025).strip())
    elif sys.argv[1:]==['remove']:token_path().unlink(missing_ok=True)
