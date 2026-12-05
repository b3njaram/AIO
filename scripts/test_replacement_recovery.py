import hashlib
import io
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import replacement_recovery as recovery


class ReplacementRecoveryTests(unittest.TestCase):
    def test_independent_project_is_verified_and_staged_without_activation(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            instance=root/'new-host'
            instance.mkdir()
            disk=root/'disk'
            name='jobbi-original-20261204T020000Z'
            archive=disk/name
            archive.mkdir(parents=True)
            with tarfile.open(archive/'instance.tar.gz','w:gz') as tar:
                for key,data in {'.env':b'COMPOSE_PROJECT_NAME=jobbi-original\n',
                                 'dashboard.json':b'{}','release.json':b'{}'}.items():
                    entry=tarfile.TarInfo(key)
                    entry.size=len(data)
                    tar.addfile(entry,io.BytesIO(data))
            image=archive/'all-images.tar.gz'
            image.write_bytes(b'fixture')
            (archive/'SHA256SUMS').write_text(''.join(
                hashlib.sha256(f.read_bytes()).hexdigest()+'  '+f.name+'\n'
                for f in sorted(archive.glob('*.gz'))))
            digest=recovery.manifest_digest(archive)
            with patch.object(recovery.subprocess,'run') as run,patch('production_cutover.compare'),patch('production_cutover.snapshot',return_value=[{'running':False}]):
                for invalid, fingerprint in [(name,'0'*64),('../'+name,digest)]:
                    with self.assertRaises(ValueError):recovery.stage(instance,disk,invalid,fingerprint)
                run.assert_not_called()
                result=recovery.stage(instance,disk,name,digest)
                self.assertEqual(result['state'],'stopped')
                command=run.call_args.args[0]
                self.assertIn('--require-exact-images',command)
                self.assertNotEqual(command[2],str(archive))
                self.assertFalse(Path(command[2]).exists())
                image.write_bytes(b'changed')
                with self.assertRaises(ValueError):recovery.stage(instance,disk,name,digest)
                run.assert_called_once()
