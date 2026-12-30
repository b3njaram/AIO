#!/usr/bin/env python3
"""Opt-in outbound reporting to JobbiSoft. Bounded owner-authorized maintenance."""
import argparse,fcntl,getpass,http.client,importlib.util,json,os,re,secrets,socket,ssl,subprocess,sys
from pathlib import Path
from maintenance_alerts import atomic,private_read
ROOT=Path(__file__).resolve().parent
HOST="fleet-api.jobbisoft.com.mx"
CONFIG=".fleet-agent.json"
spec=importlib.util.spec_from_file_location("share",ROOT/"share-health.py")
share=importlib.util.module_from_spec(spec);spec.loader.exec_module(share)
def identity(i):
    env=dict(x.split("=",1) for x in (i/".env").read_text().splitlines() if "=" in x)
    if os.geteuid()==0 or env.get("INSTANCE_DIR")!=str(i) or env.get("OWNER_UID")!=str(os.getuid()):raise ValueError("Original non-root instance operator required")
    return env
def valid_token(t):return isinstance(t,str) and bool(re.fullmatch(r"[A-Za-z0-9_-]{43}",t))
def request(path,token,data):
    if path not in ("/v1/enroll","/v1/agent/health","/v1/agent/revoke","/v1/agent/ssh-support","/v1/agent/maintenance","/v1/agent/ssh-setup") or not valid_token(token):raise ValueError("Invalid request")
    c=http.client.HTTPSConnection(HOST,443,timeout=10,context=ssl.create_default_context())
    try:
        c.request("POST",path,body=json.dumps(data).encode(),headers={"Authorization":"Bearer "+token,"Content-Type":"application/json"})
        with c.getresponse() as r:
            raw=r.read(4097)
            if r.status!=200 or len(raw)>4096:raise ValueError("Management service did not accept request")
            if path in ("/v1/agent/maintenance","/v1/agent/ssh-setup"):return json.loads(raw)
            if raw!=b'{"ok":true}':raise ValueError("Management service did not accept request")
    finally:c.close()
def read(i):
    p=i/CONFIG
    if not p.exists():return None
    c=private_read(p,os.getuid())
    if set(c)!={"id","token","state"} or not isinstance(c["id"],str) or not re.fullmatch(r"[a-f0-9]{32}",c["id"]) or not valid_token(c["token"]) or c["state"] not in ("pending","enabled"):raise ValueError("Invalid local enrollment")
    return c
def services(i,env):
    names={"music":"Jobbi Music","movies":"StreamHub","photos":"Immich","files":"Nextcloud","tasks":"Vikunja","monitor":"Uptime Kuma","passwords":"Vaultwarden","dns":"Pi-hole"}
    result=[name for key,name in names.items() if key in env.get("COMPOSE_PROFILES","").split(",")]
    if "StreamHub" in result:result.append("Prowlarr")
    try:
        import pilot_options
        opts=pilot_options.read(i)
        for key,name in (("soulseek","Soulseek"),("invidious","Invidious"),("dns","Pi-hole")):
            if opts.get(key)=="ready":result.append(name)
    except (OSError,ValueError,KeyError,TypeError):pass
    return sorted(set(result))
def status(i):
    c=read(i)
    return c["state"] if c else "disabled"
def operate(i,action,code=None,consent=False,credential_instance=None):
    env=identity(i);os.umask(0o077)
    credentials=credential_instance or i
    identity(credentials)
    with (credentials/".fleet-agent.lock").open("a") as guard:
        fcntl.flock(guard,fcntl.LOCK_EX)
        c=read(credentials);p=credentials/CONFIG
        if action=="status":return c["state"] if c else "disabled"
        if action=="enable":
            if consent is not True or not valid_token(code):raise ValueError("Explicit consent and invitation required")
            if c and c["state"]=="enabled":return "enabled"
            if not c:
                c={"id":secrets.token_hex(16),"token":secrets.token_urlsafe(32),"state":"pending"}
                atomic(p,c)
            report=share.report(i,c["id"])
            request("/v1/enroll",code,{"id":c["id"],"token":c["token"],"hostname":socket.gethostname(),"services":services(i,env),"report":report,"consent":True})
            atomic(p,{**c,"state":"enabled"});return "enabled"
        if action=="send":
            if not c or c["state"]!="enabled":return "disabled"
            request("/v1/agent/health",c["token"],share.report(i,c["id"]))
            return "reported"
        if action=="disable":
            if not c:return "disabled"
            # Local withdrawal must stop reporting even if the external API is down.
            try:
                request("/v1/agent/revoke",c["token"],{"id":c["id"]})
                return "disabled"
            except (OSError,ValueError,http.client.HTTPException):return "disabled_local_only"
            finally:p.unlink(missing_ok=True)
        raise ValueError("Unsupported action")
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("instance",type=Path);p.add_argument("action",choices=["enable","send","disable","status"]);p.add_argument("--consent",action="store_true");a=p.parse_args()
    if a.action=="enable" and (not a.consent or not sys.stdin.isatty()):p.error("Use an interactive terminal and explicit --consent")
    code=getpass.getpass("One-time Fleet invitation: ") if a.action=="enable" else None
    from active_instance import resolve
    anchor=a.instance.resolve()
    result=operate(resolve(anchor),a.action,code,a.consent,credential_instance=anchor)
    if a.action == 'send' and result == 'reported':
        from fleet_maintenance import poll
        from owner_console import operate as owner_operation
        try:
            from ssh_support import poll_authorized
            poll_authorized(anchor)
        except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError,http.client.HTTPException):
            print('Fleet automatic support setup unavailable or busy',file=sys.stderr)
        try:
            poll(anchor,owner_operation,allow_mutation=os.environ.get('JOBBI_FLEET_ROUTINE')=='1')
        except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError,http.client.HTTPException):
            print('Fleet maintenance poll unavailable or busy',file=sys.stderr)
    print(result)
if __name__=="__main__":
    try:main()
    except (OSError,ValueError,KeyError,TypeError,http.client.HTTPException):sys.exit("Fleet reporting unavailable. Check local snapshot, invitation, or HTTPS connection.")

