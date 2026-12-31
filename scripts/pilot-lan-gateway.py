#!/usr/bin/env python3
"""Pair one trusted lab client to TLS-only routes after successful account setup."""
import ipaddress,json,os,pwd,re,stat,subprocess,sys,tempfile
from pathlib import Path
from account_progress import read
ROOT=Path(__file__).resolve().parents[1]
DIR=Path('/etc/jobbi/pilot-tls')
PORTS=(18080,18081,18082,18083,18085,18086,18087,18088,18090)
REQUIRED={'music','navidrome','movies','photos','files','passwords','tasks','monitor'}
def private_ip(s):
    ip=ipaddress.IPv4Address(s)
    if not any(ip in ipaddress.IPv4Network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):raise ValueError('Lab LAN only')
    return str(ip)
def maintenance_config(addr):
    # The page is intentionally generic: a gateway failure alone does not prove
    # that maintenance is running. Never expose service internals or credentials.
    addr=private_ip(addr)
    page=('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
          '<meta http-equiv="refresh" content="15"><title>JobbiSoft Home</title>'
          '<style>body{font:16px system-ui;background:#f3f5fa;color:#182237;display:grid;place-items:center;min-height:100vh;margin:0}'
          'main{max-width:480px;margin:24px;padding:32px;background:white;border:1px solid #d6deeb;border-radius:12px}'
          'a{color:#315bb6}p{line-height:1.6}@media(prefers-color-scheme:dark){body{background:#111722;color:#e5eaf5}main{background:#192332;border-color:#35445a}a{color:#a4baff}}</style>'
          '<main><h1>JobbiSoft Home</h1><h2>Service temporarily unavailable</h2>'
          '<p>The service may be restarting or undergoing maintenance. This page retries in 15 seconds.</p>'
          '<p lang="es">El servicio puede estar reiniciándose o en mantenimiento. Se reintentará en 15 segundos.</p>'
          f'<p id="phase" role="status"></p><a href="https://{addr}:18080/">Open Home / Abrir Home</a></main>'
          '<script>fetch("/__jobbi_maintenance_status",{cache:"no-store"}).then(r=>r.json()).then(s=>{const labels={queued:"Waiting / En espera",copying:"Copying and verifying data / Copiando y verificando datos",switching:"Connecting storage / Conectando almacenamiento",restart:"Verifying services / Verificando servicios",review:"Needs review / Requiere revisión"};document.getElementById("phase").textContent=labels[s.phase]||""}).catch(()=>{});</script></html>')
    return ("error_page 502 504 =503 /__jobbi_service_unavailable;\n"
            " location = /__jobbi_service_unavailable { internal; default_type text/html; "
            "add_header Retry-After 15 always; return 503 '"+page+"'; }\n"
            " location = /__jobbi_maintenance_status { alias /var/lib/jobbi-storage/gateway-status.json; default_type application/json; add_header Cache-Control no-store always; }")

def ensure_maintenance():
    """Upgrade an existing paired LAN gateway without changing its ACLs/routes."""
    path=DIR/'nginx.conf'
    if not path.exists():return
    st=path.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_uid!=0 or st.st_mode&0o022:raise ValueError('Unsafe gateway configuration')
    old=path.read_text()
    if '__jobbi_service_unavailable' in old:return
    addr=private_ip(json.loads((DIR/'setup.json').read_text())['address'])
    pattern=r'(?m)^ location / \{\n  proxy_pass http://127\.0\.0\.1:([0-9]+);'
    def replace(m):
        if int(m.group(1)) not in PORTS+(18084,18089,18091,18092,18093):raise ValueError('Unexpected gateway route')
        return ' '+maintenance_config(addr)+'\n'+m.group(0)
    updated,n=re.subn(pattern,replace,old)
    if not n or n!=len(re.findall(r'(?m)^server \{',old)):raise ValueError('Unrecognized gateway layout')
    def write(content):
        fd,tmp=tempfile.mkstemp(dir=path.parent)
        try:
            with os.fdopen(fd,'w') as f:
                os.fchmod(f.fileno(),stat.S_IMODE(st.st_mode));f.write(content);f.flush();os.fsync(f.fileno())
            os.replace(tmp,path)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)
    write(updated)
    try:
        subprocess.run(['/usr/sbin/nginx','-t','-c',str(path)],check=True,timeout=20)
        if subprocess.run(['systemctl','is-active','--quiet','jobbi-pilot-gateway.service']).returncode==0:
            subprocess.run(['systemctl','reload','jobbi-pilot-gateway.service'],check=True,timeout=20)
    except BaseException:
        write(old);raise

def config(addr,client,optional=(),owner=False,prowlarr=False):
    addr,client=private_ip(addr),private_ip(client)
    if addr==client:raise ValueError('Pair a separate lab client')
    servers=[]
    if set(optional)-{'dns','invidious','soulseek'}:raise ValueError('Unexpected optional route')
    extra=tuple(port for key,port in (('dns',18089),('invidious',18091),('soulseek',18092)) if key in optional)
    for port in PORTS+extra+((18093,) if owner else ())+((18084,) if prowlarr else ()):
        guard='location ~ ^/admin(?:/|$) { return 404; }' if port==18087 else ''
        servers.append(f'''server {{
 listen {addr}:{port} ssl;
 server_name {addr};
 ssl_certificate {DIR}/cert.pem;
 ssl_certificate_key {DIR}/key.pem;
 ssl_protocols TLSv1.2 TLSv1.3;
 allow {client};
 deny all;
 if ($host != "{addr}") {{ return 421; }}
 {guard}
 {maintenance_config(addr)}
 location / {{
  proxy_pass http://127.0.0.1:{port};
  proxy_http_version 1.1;
  proxy_set_header Host $http_host;
  proxy_set_header X-Forwarded-Host $http_host;
  proxy_set_header X-Forwarded-Proto https;
  proxy_set_header X-Forwarded-For $remote_addr;
  proxy_set_header Upgrade $http_upgrade;
  proxy_set_header Connection $connection_upgrade;
  proxy_buffering off;
  proxy_request_buffering off;
  proxy_read_timeout 3600s;
  client_max_body_size 0;
 }}
}}''')
    return 'user www-data;\nworker_processes 1;\npid /run/jobbi-pilot-nginx.pid;\nerror_log stderr warn;\nevents { worker_connections 512; }\nhttp {\n access_log off;\n map $http_upgrade $connection_upgrade { default upgrade; \'\' close; }\n'+'\n'.join(servers)+'\n}\n'
def owner_enabled(instance,user):
    """Read the operator-owned credential record as its actual owner."""
    if user.pw_uid!=1000:raise ValueError('Original pilot operator required')
    probe='from owner_console import enabled,environment; from pathlib import Path; import sys; i=Path(sys.argv[1]); environment(i); sys.exit(0 if enabled(i) else 1)'
    result=subprocess.run(['runuser','-u',user.pw_name,'--','env','PYTHONPATH='+str(ROOT/'scripts'),
                           sys.executable,'-c',probe,str(instance)],check=False,timeout=20)
    if result.returncode not in (0,1):raise ValueError('Owner credential verification failed')
    return result.returncode==0

def main():
    if os.geteuid()!=0:raise ValueError('Root-managed lab gateway required')
    cfg=json.loads((DIR/'setup.json').read_text());i=Path(cfg['instance'])
    if i!=Path('/srv/jobbi-data/laptop-test'):raise ValueError('Unexpected pilot instance')
    marker=i/'.pilot-lan-client.json'
    if not marker.exists():return
    if marker.is_symlink():raise ValueError('Invalid pairing record')
    addr=private_ip(cfg['address']);client=private_ip(json.loads(marker.read_text())['client'])
    if ipaddress.IPv4Address(client) not in ipaddress.IPv4Network(cfg['network']):raise ValueError('Client not on approved local subnet')
    status=read(i)
    if set(status)!=REQUIRED or status.get('passwords')!='invited' or any(status[k]!='verified' for k in REQUIRED-{'passwords'}):raise ValueError('All core accounts must be verified and vault invited')
    user=pwd.getpwnam(cfg['operator'])
    if user.pw_uid!=1000:raise ValueError('Original pilot operator required')
    nginx=DIR/'nginx.conf';unit=Path('/etc/systemd/system/jobbi-pilot-gateway.service')
    if nginx.exists() or unit.exists():raise ValueError('Existing gateway configuration; review')
    from pilot_options import read as read_options
    optional={k for k,v in read_options(i).items() if k in ('dns','invidious','soulseek') and v=='ready'}
    if 'soulseek' in optional:
        from pilot_media import soulseek_ui_available
        if not soulseek_ui_available(i):optional.remove('soulseek')
    nginx.write_text(config(addr,client,optional,owner_enabled(i,user),True));nginx.chmod(0o640)
    def run(*args):subprocess.run(args,check=True)
    origin=['runuser','-u',user.pw_name,'--',sys.executable,str(ROOT/'scripts/pilot-lan-origins.py'),str(i),addr]
    run('/usr/sbin/nginx','-t','-c',str(nginx))
    run(*origin)
    try:
        unit.write_text('[Unit]\nDescription=Jobbi paired-client lab TLS gateway\nAfter=network-online.target docker.service jobbi-laptop-test-boot-recover.service\nWants=network-online.target\nRequires=docker.service\n[Service]\nType=simple\nExecStart=/usr/sbin/nginx -c '+str(nginx)+' -g "daemon off;"\nExecReload=/bin/kill -HUP $MAINPID\nRestart=on-failure\n[Install]\nWantedBy=multi-user.target\n')
        run('systemctl','daemon-reload');run('systemctl','enable','--now','jobbi-pilot-gateway.service')
        if subprocess.run(['systemctl','is-active','--quiet','jobbi-pilot-gateway.service']).returncode:raise ValueError('Gateway not active')
    except BaseException:
        subprocess.run(['systemctl','disable','--now','jobbi-pilot-gateway.service'],check=False)
        run(*origin,'--rollback');raise
    print('Paired-client lab dashboard ready: https://'+addr+':18080/ ; verify fingerprint. No public access.',flush=True)
if __name__=='__main__':main()
