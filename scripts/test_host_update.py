import hashlib,json,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import host_update as m
class Tests(unittest.TestCase):
    def test_owner_verification_exposes_missing_and_unverified_services(self):
        import host_update_status as view
        services = [{'State': 'running', 'Health': None}, {'State': 'running', 'Health': 'healthy'},
                    {'State': 'exited', 'Health': 'healthy'}]
        report = {'at': 'fixture', 'alerts': ['Missing container: nextcloud'], 'services': services}
        release = {'phase': 'installed', 'target': 'a'*40, 'installed': 'a'*40}
        with tempfile.TemporaryDirectory() as tmp:
            pin = Path(tmp)/'pin'
            pin.write_text('b'*40)
            with patch.object(view, 'PIN', pin), patch.object(view, 'status', return_value=release), patch('diagnostics.inspect', return_value=report):
                check = view.verification(Path(tmp))
                self.assertFalse(check['revision_matches'])
                self.assertFalse(check['inventory_complete'])
                self.assertEqual(check['services'], {'failed': 1, 'healthy': 1, 'unverified': 1})
                release['phase'] = 'staged'
                with self.assertRaises(ValueError): view.verification(Path(tmp))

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
    def test_signed_git_bundle_full_stage_and_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);active=root/'active';active.mkdir();state=root/'state';state.mkdir();package=state/'incoming';package.mkdir()
            def git(*args):return subprocess.check_output(['git','-C',str(active),*args],text=True,stderr=subprocess.DEVNULL).strip()
            git('init');git('config','user.email','fixture@example.invalid');git('config','user.name','Fixture')
            scripts=active/'scripts';scripts.mkdir()
            for name in ('owner_console.py','install-health-service.py','backup_drive_broker.py','ctl.sh'):(scripts/name).write_text('# original fixture\n')
            git('add','.');git('commit','-m','initial');base=git('rev-parse','HEAD')
            (scripts/'owner_console.py').write_text('# new fixture\n')
            git('add','.');git('commit','-m','candidate');target=git('rev-parse','HEAD')
            git('bundle','create',str(package/'host-update.bundle'),'HEAD');git('checkout','--detach',base)
            key=root/'key';pub=root/'pub'
            subprocess.run(['openssl','genpkey','-algorithm','RSA','-pkeyopt','rsa_keygen_bits:2048','-out',str(key)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            subprocess.run(['openssl','pkey','-in',str(key),'-pubout','-out',str(pub)],check=True)
            manifest=package/'host-update.json';manifest.write_text(json.dumps(dict(schema=1,sequence=1,base=base,target=target,bundle_sha256=hashlib.sha256((package/'host-update.bundle').read_bytes()).hexdigest())))
            subprocess.run(['openssl','dgst','-sha256','-sign',str(key),'-out',str(package/'host-update.sig'),str(manifest)],check=True)
            customer=root/'customer-data';customer.mkdir();(customer/'marker').write_text('preserve')
            with patch.object(m,'ROOT',active),patch.object(m,'STATE',state),patch.object(m,'PUBLIC',pub),patch.object(m,'PIN',root/'pin'),patch.object(m,'secure',side_effect=lambda p,k:p):
                approval = dict(operation='host-update', consent=True, installed=base, sequence=0, command='stage')
                for bad in ({'path': str(package)}, {'consent': 1}, {'sequence': False}, {'installed': target}, {'command': 'reboot'}):
                    with self.subTest(bad=bad), self.assertRaises(ValueError): m.owner_operation({**approval, **bad})
                m.owner_operation(approval)
                with self.assertRaises(ValueError): m.owner_operation(approval)
                reboot = {**approval, 'sequence': 1, 'command': 'reboot'}
                with patch.object(m, 'run', wraps=m.run) as runner:
                    def systemctl(*args, **kwargs):
                        if args[0] == '/usr/bin/systemctl':return None
                        return subprocess.run(args, check=True, env=m.GIT_ENV, **kwargs)
                    runner.side_effect = systemctl
                    m.owner_operation(reboot)
                    runner.assert_called_with('/usr/bin/systemctl', '--no-block', 'reboot')
                self.assertEqual(m.state()['phase'],'staged');self.assertEqual(git('rev-parse','HEAD'),base)
                m.boot();self.assertEqual(git('rev-parse','HEAD'),target)
                self.assertEqual((customer/'marker').read_text(),'preserve')
                m.owner_operation({**approval, 'command': 'rollback', 'sequence': 1, 'installed': target});m.boot();self.assertEqual(git('rev-parse','HEAD'),base)
                with self.assertRaises(ValueError):m.stage(package)
    def test_copy_rejects_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);(p/'actual').write_text('x');(p/'link').symlink_to(p/'actual')
            with self.assertRaises(OSError):m.copy_input(p/'link',p/'out',100)
