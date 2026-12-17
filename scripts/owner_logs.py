"""Bounded, private, read-only logs for the authenticated local owner console."""
import datetime as dt
import os
import re
import selectors
import signal
import subprocess
import time

from active_instance import env
from production_cutover import snapshot

WINDOWS = {5, 15, 30, 60, 360, 1440}
LIMITS = {100, 300, 500, 1000}
MAX_BYTES = 512 * 1024
MAX_LINE = 2048
HOST_UNITS = {
    'host-docker': 'docker.service',
    'host-owner': 'jobbi-owner-console.service',
    'host-setup': 'jobbi-pilot-setup.service',
    'host-tailscale': 'tailscaled.service',
}
STAMP = re.compile(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?(?:Z|[+-]\d{2}:?\d{2})')
SERVICE = re.compile(r'[a-z0-9][a-z0-9_-]{0,63}')
CONTAINER = re.compile(r'[a-f0-9]{64}')
CONTROL = re.compile(r'[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]')
ESCAPE = re.compile(r'\x1b\[[0-?]*[ -/]*[@-~]')
SECRET = re.compile(r'(?i)\b(?:pass(?:word|phrase|wd)?|secret|token|api[-_ ]?key|authorization|cookie|credential|private[-_ ]?key|session[-_ ]?id|client[-_ ]?secret|access[-_ ]?key|refresh[-_ ]?key|otp|bearer|basic auth|access[-_ ]?token|set-cookie|DATABASE_URL|connection[-_ ]?string)\b')
SECRET_ENV = re.compile(r'PASSWORD|PASSWD|SECRET|TOKEN|KEY|COOKIE|AUTH|CREDENTIAL|DSN|DATABASE_URL', re.I)
JWT = re.compile(r'\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b')
URL = re.compile(r'(?i)\b(?:https?|postgres(?:ql)?|mysql|redis|s3)://[^\s<>"\']+')
QUERY = re.compile(r'\?[^\s<>"\']+')
LEVELS = (
    ('error', re.compile(r'\b(?:error|fatal|panic|exception|critical|emergency|alert)\b', re.I)),
    ('warning', re.compile(r'\b(?:warn|warning|timeout|timed out)\b', re.I)),
    ('debug', re.compile(r'\b(?:debug|trace)\b', re.I)),
    ('info', re.compile(r'\b(?:info|notice)\b', re.I)),
)

def capture(command, *, maximum=MAX_BYTES, timeout=12):
    """Retain a bounded tail, enforce a wall-clock deadline, never shell-expand."""
    buf = bytearray()
    truncated = False
    deadline = time.monotonic() + timeout
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          stdin=subprocess.DEVNULL, start_new_session=True) as proc:
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(proc.stdout, selectors.EVENT_READ)
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not selector.select(remaining):
                        raise subprocess.TimeoutExpired(command[:1], timeout)
                    data = os.read(proc.stdout.fileno(), 16384)
                    if not data:
                        break
                    buf.extend(data)
                    if len(buf) > maximum:
                        del buf[:len(buf)-maximum]
                        truncated = True
            if proc.wait(timeout=max(.01, deadline-time.monotonic())) != 0:
                raise ValueError('Log source unavailable')
        finally:
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait()
    if truncated:
        # The first line may start inside a credential or multibyte sequence.
        _, _, buf = buf.partition(b'\n')
    return buf.decode('utf-8', errors='replace'), truncated

def rows(raw, secrets, limit):
    result = []
    private_block = False
    for line in raw.splitlines():
        line = CONTROL.sub('', ESCAPE.sub('', line))
        timestamp, sep, message = line.partition(' ')
        if not sep or not STAMP.fullmatch(timestamp):
            # Never emit unframed continuations: they may be multi-line secrets.
            continue
        level = next((name for name, pattern in LEVELS if pattern.search(message)), 'other')
        if '-----BEGIN ' in message:
            private_block = True
        if private_block or SECRET.search(message) or any(s in message for s in secrets):
            clean = '[redacted sensitive log entry]'
        else:
            clean = QUERY.sub('?[redacted]', URL.sub('[redacted URL]', JWT.sub('[redacted token]', message)))
        if '-----END ' in message:
            private_block = False
        if len(clean) > MAX_LINE:
            clean = clean[:MAX_LINE] + '…'
        result.append({'at': timestamp, 'level': level, 'message': clean})
    return result[-limit:]

def read(instance, request):
    if set(request) != {'action', 'service', 'minutes', 'limit'}:
        raise ValueError('Invalid log request')
    name, minutes, limit = request['service'], request['minutes'], request['limit']
    if (not isinstance(name, str) or not SERVICE.fullmatch(name)
            or type(minutes) is not int or minutes not in WINDOWS
            or type(limit) is not int or limit not in LIMITS):
        raise ValueError('Invalid log selection')
    config = env(instance)
    # Build selectable arguments from fixed sets instead of copying strings
    # from the incoming request to the process invocation.
    time_arg={value:str(value)+' minutes ago' for value in WINDOWS}[minutes]
    docker_time={value:str(value)+'m' for value in WINDOWS}[minutes]
    line_arg={value:str(value) for value in LIMITS}[limit]
    if name in HOST_UNITS:
        # No sudo, journal group changes or unrestricted unit names.
        command = ['journalctl', '--no-pager', '--quiet', '--output=short-iso-precise',
                   '--since', time_arg, '--lines', line_arg,
                   '--unit', HOST_UNITS[name]]
    else:
        container = next((row['id'] for row in snapshot(instance) if row['service'] == name), None)
        if not isinstance(container, str) or not CONTAINER.fullmatch(container):
            raise ValueError('Service not installed')
        command = ['docker', 'logs', '--timestamps', '--since', docker_time,
                   '--tail', line_arg, '--', bytes.fromhex(container).hex()]
    raw, truncated = capture(command)
    secrets = tuple(v for k,v in config.items() if SECRET_ENV.search(k) and 4 <= len(v) <= 4096)
    return {'entries': rows(raw, secrets, limit), 'truncated': truncated,
            'limit': limit, 'at': dt.datetime.now(dt.timezone.utc).isoformat()}
