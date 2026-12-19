"""Bounded retries for explicitly selected, repeat-safe provisioning operations."""
import collections
import os
import re
import subprocess
import time

# Never retry failures that indicate policy, integrity, permissions or capacity.
PERMANENT = re.compile(
    r'no space left on device|disk quota exceeded|permission denied|access denied|'
    r'authentication required|unauthorized|denied:|manifest unknown|manifest not found|'
    r'no matching manifest|not found: manifest|certificate signed by unknown authority|'
    r'certificate has expired|certificate verify failed|x509:|checksum mismatch|'
    r'digest mismatch|verification failed|invalid reference format|'
    r'address already in use|port is already allocated|invalid compose|'
    r'no such service|unsupported platform|out of memory|\b(?:EINTEGRITY|EACCES|EPERM|ENOSPC)\b', re.I)
TRANSIENT = re.compile(
    r'\b429\b|too ?many ?requests|rate limit(?:ed| exceeded)?|'
    r'(?:http(?: status)?|status code|status from [^\n]{0,300}|unexpected status)[^\n]{0,300}\b(?:408|500|502|503|504)\b|'
    r'\b(?:ECONNRESET|ECONNREFUSED|ETIMEDOUT|EAI_AGAIN|ENETUNREACH|ERR_SOCKET_TIMEOUT)\b|'
    r'connection reset by peer|connection refused|connection timed out|'
    r'i/o timeout|tls handshake timeout|context deadline exceeded|'
    r'network is unreachable|temporary failure in name resolution|'
    r'could not resolve host|temporary failure resolving|'
    r'(?:unexpected EOF|failed to send write: EOF)|'
    r'net/http: request canceled while waiting for connection|'
    r'remote end hung up unexpectedly|RPC failed; curl (?:18|28|52|55|56)\b', re.I)

DELAYS = (15, 30, 60, 120, 240)

def transient_failure(output):
    return not PERMANENT.search(output) and bool(TRANSIENT.search(output))

def _attempt(command, env):
    # Stream normal build progress, retain only a bounded diagnostic tail.
    tail = collections.deque(maxlen=80)
    with subprocess.Popen(command, env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, errors='replace',
                          bufsize=1) as child:
        for line in child.stdout:
            print(line, end='', flush=True)
            tail.append(line[-4096:])
        status = child.wait()
    return status, ''.join(tail)

def run_network(command, *, phase, on_retry=None, delays=DELAYS,
                attempt=None, sleep=None):
    """Retry only safe caller-selected commands, never modify pins or data."""
    attempt = attempt or _attempt
    sleep = sleep or time.sleep
    env = dict(os.environ)
    # Apply only to this operation, not the global Docker daemon.
    env['COMPOSE_PARALLEL_LIMIT'] = '1'
    for index in range(len(delays) + 1):
        status, output = attempt(command, env)
        if status == 0:
            return
        if not transient_failure(output):
            raise subprocess.CalledProcessError(status, command)
        if index >= len(delays):
            message = f'{phase}: network retries exhausted; prepared data and cached images retained. Restore connectivity and retry first boot.'
            print(message, flush=True)
            if on_retry:
                on_retry(message)
            raise subprocess.CalledProcessError(status, command)
        delay = delays[index]
        message = f'{phase}: temporary network/registry failure; retry {index+1}/{len(delays)} in {delay}s'
        print(message, flush=True)
        if on_retry:
            on_retry(message)
        sleep(delay)

