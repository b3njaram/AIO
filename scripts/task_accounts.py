"""Owner-authorized Vikunja user administration through its installed CLI."""
import errno
import os
from pathlib import Path
import pty
import re
import select
import subprocess
import time

from active_instance import env

USER_COMMAND = ['/app/vikunja/vikunja', 'user']


def prompt_password(command, password):
    # Vikunja reads twice from a terminal. Keep passwords out of argv and logs.
    master, slave = pty.openpty()
    try:
        with subprocess.Popen(command, stdin=slave, stdout=slave, stderr=slave) as child:
            deadline = time.monotonic() + 75
            prompts = [b'Enter Password: ', b'Confirm Password: ']
            pending = b''
            try:
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise ValueError('Task account operation timed out')
                    ready, _, _ = select.select([master], [], [], min(remaining, 0.2))
                    if ready:
                        try: chunk = os.read(master, 4096)
                        except OSError as error:
                            if error.errno != errno.EIO:raise
                            chunk = b''
                        pending = (pending + chunk)[-8192:]
                        if prompts and prompts[0] in pending:
                            prompts.pop(0)
                            os.write(master, password.encode() + b'\n')
                            pending = b''
                    elif child.poll() is not None:
                        break
                if child.returncode or prompts:
                    raise ValueError('Vikunja refused the account operation')
            finally:
                if child.poll() is None:child.kill()
    finally:
        os.close(slave)
        os.close(master)


def users(instance):
    from owner_management import call
    output = call(instance, ['exec', '-T', 'vikunja', *USER_COMMAND, 'list'])
    rows = []
    header = False
    for line in output.splitlines():
        cells = [field.strip() for field in re.split('[│|]', line.strip().strip('│|'))]
        if [field.lower() for field in cells[:3]] == ['id','username','email']:
            header = True
        elif header and cells[0].isascii() and cells[0].isdigit():
            if len(cells) != 8:raise ValueError('Unexpected Vikunja user table')
            ident = int(cells[0])
            rows.append({'id':ident,'username':cells[1],'email':cells[2],'status':cells[3],
                         'managed':ident > 1 and cells[4] == 'local' and not cells[5]})
    if not header:raise ValueError('Unexpected Vikunja user table')
    return rows


def operate(instance, request):
    from owner_management import call, username, password
    settings = env(instance)
    if 'tasks' not in settings['COMPOSE_PROFILES'].split(',') or settings['BIND_IP'] != '127.0.0.1':
        raise ValueError('Private task application required')
    action = request.get('action')
    if request == {'action':'list','app':'tasks'}:
        return {'users':users(instance)}
    if action not in ('create','enable','disable','reset-password','request-removal') or request.get('consent') is not True:
        raise ValueError('Explicit owner approval required')
    fields = {'app','action','username','consent'}
    fields |= {'password','email'} if action=='create' else {'id'}
    if action=='reset-password':fields.add('password')
    if set(request) != fields:raise ValueError('Unsupported task account request')
    name = username(request['username'])
    if 'password' in fields:
        secret = password(request['password'])
        if len(secret.encode()) > 72 or secret != secret.strip():
            raise ValueError('Use at most 72 UTF-8 bytes without surrounding whitespace')
    if action == 'create':
        email = request['email']
        if not isinstance(email,str) or len(email)>250 or not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+',email):
            raise ValueError('Enter a valid email')
        if not users(instance):raise ValueError('Complete appliance owner onboarding first')
        args = ['create','--username',name,'--email',email]
    else:
        ident = request['id']
        if type(ident) is not int or not any(u['id']==ident and u['username']==name and u['managed'] for u in users(instance)):
            raise ValueError('Choose an existing local account other than the first owner')
        args = {'enable':['change-status','--enable'], 'disable':['change-status','--disable'],
                'reset-password':['reset-password','--direct'], 'request-removal':['delete','--confirm']}[action] + [str(ident)]
    if 'password' in fields:
        ctl = Path(__file__).with_name('ctl.sh')
        prompt_password(['bash',str(ctl),str(instance),'exec','vikunja',*USER_COMMAND,*args],secret)
    else:
        call(instance,['exec','-T','vikunja',*USER_COMMAND,*args])
    return {'ok':True}
