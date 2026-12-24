"""Owner Tools credentials and origin-scoped, revocable browser sessions."""
import hashlib,hmac,json,os,re,secrets,stat,threading,time
from collections import deque
from private_origins import atomic_write

KEYFILE='.owner-console.json'
TOKEN=re.compile(r'[A-Za-z0-9_-]{43}')
USERNAME=re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{2,39}')
ROUNDS=600_000
SESSION_MAX=7*24*3600
SESSION_IDLE=24*3600

def record(instance):
    p=instance/KEYFILE
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as inp:
        s=os.fstat(inp.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.getuid() or s.st_mode&0o077 or s.st_size>1024:
            raise ValueError('Invalid owner credential file')
        d=json.load(inp)
    if not isinstance(d,dict):raise ValueError('Invalid owner credential')
    if set(d)=={'sha256'} and isinstance(d['sha256'],str) and re.fullmatch('[a-f0-9]{64}',d['sha256']):return d
    if (set(d)=={'bootstrap','salt','hash','rounds'} and d['bootstrap'] is True
        and d['rounds']==ROUNDS and isinstance(d['salt'],str) and re.fullmatch('[a-f0-9]{32}',d['salt'])
        and isinstance(d['hash'],str) and re.fullmatch('[a-f0-9]{64}',d['hash'])):return d
    if (set(d)=={'username','salt','hash','rounds'} and isinstance(d['username'],str)
        and USERNAME.fullmatch(d['username']) and d['rounds']==ROUNDS
        and isinstance(d['salt'],str) and re.fullmatch('[a-f0-9]{32}',d['salt'])
        and isinstance(d['hash'],str) and re.fullmatch('[a-f0-9]{64}',d['hash'])):return d
    raise ValueError('Invalid owner credential')

def username(d):return d.get('username','owner')
def bootstrap(d):return 'sha256' in d or d.get('bootstrap') is True
def revision(d):return hashlib.sha256(json.dumps(d,sort_keys=True).encode()).hexdigest()
def derive(password,salt):
    return hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),ROUNDS).hex()
def verify(d,user,password):
    if not isinstance(user,str) or not isinstance(password,str) or len(password)>128 or len(user)>40:return False
    if 'sha256' in d:
        # Existing bootstrap credentials were randomly generated 256-bit
        # tokens, never human passwords. Preserve them until the first login.
        if not TOKEN.fullmatch(password):return False
        expected=d['sha256'];actual=legacy_token_digest(password)
    else:
        expected=d['hash'];actual=derive(password,d['salt'])
    matches_user=hmac.compare_digest(username(d).encode(),user.encode())
    # The localized initial username is an alias only for the one-time bootstrap.
    # Named owner accounts remain exact and are never silently renamed.
    if bootstrap(d):matches_user=matches_user or hmac.compare_digest(b'propietario',user.encode())
    return hmac.compare_digest(expected,actual) and matches_user

def legacy_token_digest(token):
    if not TOKEN.fullmatch(token):raise ValueError('Invalid bootstrap token')
    return hashlib.sha256(token.encode()).hexdigest()

def bootstrap_record(token):
    if not TOKEN.fullmatch(token):raise ValueError('Invalid bootstrap token')
    salt=secrets.token_hex(16)
    return {'bootstrap':True,'salt':salt,'hash':derive(token,salt),'rounds':ROUNDS}

def new_record(user,password):
    if not isinstance(user,str) or not USERNAME.fullmatch(user):raise ValueError('Choose a username of 3–40 letters, digits, dots, underscores or hyphens')
    if not isinstance(password,str) or not 12<=len(password)<=128:raise ValueError('Choose a password of 12–128 characters')
    salt=secrets.token_hex(16)
    return {'username':user,'salt':salt,'hash':derive(password,salt),'rounds':ROUNDS}

class AuthError(ValueError):pass

class Sessions:
    def __init__(self,instance,clock=time.monotonic):
        self.instance=instance;self.clock=clock;self.lock=threading.RLock()
        self.sessions={};self.failures=deque()
    def _prune(self,now,rev):
        self.sessions={k:v for k,v in self.sessions.items() if v['revision']==rev and now-v['created']<SESSION_MAX and now-v['last']<SESSION_IDLE}
    def _issue(self,d,now):
        if len(self.sessions)>=32:
            del self.sessions[min(self.sessions,key=lambda k:self.sessions[k]['last'])]
        token=secrets.token_urlsafe(32)
        self.sessions[hashlib.sha256(token.encode()).hexdigest()]={'revision':revision(d),'created':now,'last':now}
        return {'token':token,'username':username(d),'setup_required':bootstrap(d)}
    def login(self,user,password):
        with self.lock:
            now=self.clock()
            while self.failures and now-self.failures[0]>=60:self.failures.popleft()
            if len(self.failures)>=5:raise AuthError('Too many attempts; wait one minute')
            d=record(self.instance)
            if not verify(d,user,password):
                self.failures.append(now);raise AuthError('Incorrect username or password')
            self.failures.clear()
            if 'sha256' in d:
                # Re-key the legacy randomly generated code before issuing
                # a session; the owner still must choose personal credentials.
                d=bootstrap_record(password)
                atomic_write(self.instance/KEYFILE,json.dumps(d).encode(),0o600)
            self._prune(now,revision(d))
            return self._issue(d,now)
    def _get(self,token):
        if not isinstance(token,str) or not TOKEN.fullmatch(token):raise AuthError('Sign in required')
        d=record(self.instance);now=self.clock();self._prune(now,revision(d))
        key=hashlib.sha256(token.encode()).hexdigest()
        if key not in self.sessions:raise AuthError('Session expired; sign in again')
        self.sessions[key]['last']=now
        return key,d,now
    def info(self,token,require_ready=False):
        with self.lock:
            _,d,_=self._get(token)
            if require_ready and bootstrap(d):raise AuthError('Choose your own credentials first')
            return {'username':username(d),'setup_required':bootstrap(d)}
    def change(self,token,user,password):
        with self.lock:
            _,d,now=self._get(token)
            if verify(d,username(d),password):raise ValueError('Choose a different password')
            updated=new_record(user,password)
            atomic_write(self.instance/KEYFILE,json.dumps(updated).encode(),0o600)
            self.sessions.clear()
            return self._issue(updated,now)
    def logout(self,token):
        with self.lock:
            if isinstance(token,str) and TOKEN.fullmatch(token):
                self.sessions.pop(hashlib.sha256(token.encode()).hexdigest(),None)
