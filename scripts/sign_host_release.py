#!/usr/bin/env python3
"""Create encrypted offline trust material or sign a reviewed host release."""
import argparse
import getpass
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile

from host_update import MAX_BUNDLE, SHA, validate


def run(*args):
    return subprocess.run(args, check=True)


def generate(directory):
    passphrase = getpass.getpass('New release signing passphrase: ')
    if not 16 <= len(passphrase) <= 256 or passphrase != getpass.getpass('Confirm passphrase: '):
        raise ValueError('Passphrase must match and contain 16–256 characters')
    directory.mkdir(mode=0o700)
    private = directory / 'host-update.key'
    public = directory / 'host-update.pub'
    secret = (passphrase + '\n').encode()
    subprocess.run(['openssl', 'genpkey', '-algorithm', 'RSA', '-pkeyopt', 'rsa_keygen_bits:3072',
                    '-aes-256-cbc', '-pass', 'stdin', '-out', str(private)], input=secret, check=True)
    subprocess.run(['openssl', 'pkey', '-in', str(private), '-passin', 'stdin', '-pubout',
                    '-out', str(public)], input=secret, check=True)
    run('openssl', 'pkey', '-pubin', '-in', str(public), '-outform', 'DER',
        '-out', str(directory / 'host-update.der'))
    der = directory / 'host-update.der'
    print('Public key SHA-256 (DER):', hashlib.sha256(der.read_bytes()).hexdigest())
    der.unlink()


def package(repo, base, target, sequence, private, public, output):
    for revision in (base, target):
        if not SHA.fullmatch(revision):
            raise ValueError('Specify the complete reviewed commit SHA')
    if subprocess.check_output(['git', '-C', repo, 'rev-parse', '--is-shallow-repository'], text=True).strip() != 'false':
        raise ValueError('Use a full checkout so the package can install offline')
    branch = subprocess.check_output(['git', '-C', repo, 'rev-parse', 'HEAD'], text=True).strip()
    if branch != target or subprocess.check_output(['git', '-C', repo, 'status', '--porcelain']):
        raise ValueError('Use a clean checkout at the exact target commit')
    metadata = private.lstat()
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid() or metadata.st_mode & 0o077:
        raise ValueError('Use an operator-owned private signing key')
    output.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        work = Path(tmp)
        bundle = work / 'host-update.bundle'
        run('git', '-C', repo, 'bundle', 'create', str(bundle), 'HEAD')
        if not 0 < bundle.stat().st_size <= MAX_BUNDLE:
            raise ValueError('Bundle exceeds the appliance limit')
        with bundle.open('rb') as source:
            digest = hashlib.file_digest(source, 'sha256').hexdigest()
        manifest = work / 'host-update.json'
        signature = work / 'host-update.sig'
        manifest.write_text(json.dumps(validate(dict(schema=1, sequence=sequence, base=base,
                                                      target=target, bundle_sha256=digest))) + '\n')
        run('openssl', 'dgst', '-sha256', '-sign', str(private), '-out', str(signature), str(manifest))
        run('openssl', 'dgst', '-sha256', '-verify', str(public), '-signature', str(signature), str(manifest))
        for path in (bundle, signature, manifest):
            path.rename(output / path.name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('generate').add_argument('directory', type=Path)
    sign = commands.add_parser('package')
    for name in ('repo', 'private', 'public', 'output'):
        sign.add_argument('--' + name, type=lambda value: Path(value).absolute(), required=True)
    sign.add_argument('--base', required=True)
    sign.add_argument('--target', required=True)
    sign.add_argument('--sequence', required=True, type=int)
    args = vars(parser.parse_args())
    command = args.pop('command')
    os.umask(0o077)
    if command == 'generate':
        generate(args['directory'])
    else:
        package(**args)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise SystemExit(str(error))
