import hashlib,json,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import host_update as m
class Tests(unittest.TestCase):
    def test_manifest(self):
        d=dict(schema=1,sequence=1,base='a'*40,target='b'*40,bundle_sha256='c'*64)
        self.assertEqual(m.validate(d),d)
        for change in ({'sequence':True},{'sequence':0},{'base':'main'},{'target':'a'*40},{'bundle_sha256':'bad'},{'url':'https://example.com'}):
            with self.subTest(change=change),self.assertRaises(ValueError):m.validate({**d,**change})
    def test_real_signature_and_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);key=p/'key';pub=p/'pub'
            subprocess.run(['openssl','genpkey','-algorithm','RSA','-pkeyopt','rsa_keygen_bits:2048','-out',str(key)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            subprocess.run(['openssl','pkey','-in',str(key),'-pubout','-out',str(pub)],check=True)
            (p/'host-update.bundle').write_bytes(b'fixture')
            d=dict(schema=1,sequence=1,base='a'*40,target='b'*40,bundle_sha256=hashlib.sha256(b'fixture').hexdigest())
            manifest=p/'host-update.json';manifest.write_text(json.dumps(d))
            sig=p/'host-update.sig';subprocess.run(['openssl','dgst','-sha256','-sign',str(key),'-out',str(sig),str(manifest)],check=True)
            with patch.object(m,'secure',side_effect=lambda p,k:p):
                self.assertEqual(m.verify(p,pub),d)
                (p/'host-update.bundle').write_bytes(b'tampered')
                with self.assertRaises(ValueError):m.verify(p,pub)
                manifest.write_text(json.dumps({**d,'sequence':2}))
                with self.assertRaises(subprocess.CalledProcessError):m.verify(p,pub)
    def test_atomic_directory_swap(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=Path(tmp)/'active';b=Path(tmp)/'slot';a.mkdir();b.mkdir()
            (a/'revision').write_text('old');(b/'revision').write_text('new')
            m.exchange(a,b);self.assertEqual((a/'revision').read_text(),'new');self.assertEqual((b/'revision').read_text(),'old')
            m.exchange(a,b);self.assertEqual((a/'revision').read_text(),'old')
    def test_boot_recovers_switch_and_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=Path(tmp)/'active';b=Path(tmp)/'slot';a.mkdir();b.mkdir()
            (a/'revision').write_text('a'*40);(b/'revision').write_text('b'*40)
            d=dict(sequence=1,base='a'*40,target='b'*40,phase='staged')
            with patch.object(m,'ROOT',a),patch.object(m,'PIN',Path(tmp)/'pin'),patch.object(m,'slot',return_value=b),patch.object(m,'revision',side_effect=lambda p:(p/'revision').read_text()),patch.object(m,'state',side_effect=lambda:d.copy()),patch.object(m,'save',side_effect=lambda x:d.update(x)):
                m.boot();self.assertEqual(d['phase'],'installed');self.assertEqual((a/'revision').read_text(),'b'*40)
                m.rollback();m.boot();self.assertEqual(d['phase'],'rolled_back');self.assertEqual((a/'revision').read_text(),'a'*40);self.assertEqual(d['sequence'],1)
    def test_copy_rejects_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);(p/'actual').write_text('x');(p/'link').symlink_to(p/'actual')
            with self.assertRaises(OSError):m.copy_input(p/'link',p/'out',100)
