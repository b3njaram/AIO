import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import sign_host_release as signing

class Tests(unittest.TestCase):
    def test_package_creates_self_contained_bundle_and_verified_signature(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / 'repo'
            def git(*args):
                return subprocess.check_output(['git', '-C', repo, *args], text=True).strip()
            repo.mkdir()
            git('init')
            git('config', 'user.name', 'Fixture')
            git('config', 'user.email', 'fixture@example.invalid')
            git('commit','--allow-empty','-qm','base')
            base = git('rev-parse', 'HEAD')
            git('commit','--allow-empty','-qm','target')
            target = git('rev-parse', 'HEAD')
            keys = root / 'keys'
            with patch.object(signing.getpass, 'getpass', return_value='Disposable-fixture-2026'):
                signing.generate(keys)
            private = keys / 'host-update.key'
            self.assertIn('ENCRYPTED PRIVATE KEY', private.read_text())
            public = keys / 'host-update.pub'
            run = signing.run
            def signed(*args):
                if '-sign' in args:
                    args = (*args[:2], '-passin', 'stdin', *args[2:])
                    return subprocess.run(args, input=b'Disposable-fixture-2026\n', check=True)
                return run(*args)
            output = root / 'package'
            with patch.object(signing, 'run', side_effect=signed):
                signing.package(repo, base, target, 1, private, public, output)
            self.assertEqual(json.loads((output/'host-update.json').read_text())['target'], target)
            clone = root/'empty'
            clone.mkdir()
            subprocess.run(['git','-C',clone,'init','-q'],check=True)
            subprocess.run(['git','-C',clone,'bundle','verify',output/'host-update.bundle'],check=True)
