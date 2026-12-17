import json,tempfile,unittest,subprocess
from pathlib import Path
from unittest.mock import patch
from active_instance import resolve,save
import production_cutover as m
class CutoverTests(unittest.TestCase):
    def fixture(self,p,name,port=18080):
        i=p/name;i.mkdir();(i/'.env').write_text('INSTANCE_DIR='+str(i)+'\nCOMPOSE_PROJECT_NAME=jobbi-'+name+'\nOWNER_UID=1000\nOWNER_GID=1000\nBIND_IP=127.0.0.1\nCOMPOSE_PROFILES=monitor\nDASH_PORT='+str(port)+'\nTASK_REGISTRATION=false\n')
        (i/'dashboard.json').write_text(json.dumps({'name':'Home','apps':[{'id':'monitor','url':'https://192.168.1.5:18090/'}]}))
        return i
    def test_cutover_requires_matching_disabled_intent_and_runtime_state(self):
        from service_disabled import write
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);source=self.fixture(p,'source');target=self.fixture(p,'target')
            write(source,{'monitor'});write(target,{'monitor'})
            stopped=[{'service':'uptime-kuma','running':False}]
            self.assertEqual(m.verify_disabled_state(source,target,stopped),{'monitor'})
            write(target,set())
            with self.assertRaisesRegex(ValueError,'profile selection'):
                m.verify_disabled_state(source,target,stopped)
            write(target,{'monitor'})
            with self.assertRaisesRegex(ValueError,'state differs'):
                m.verify_disabled_state(source,target,[{'service':'uptime-kuma','running':True}])
    def test_reject_symlink_records_and_command_injection(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);a=self.fixture(p,'home');target=p/'outside'
            target.write_text('outside')
            (a/'.production-cutover.json').symlink_to(target)
            with self.assertRaises((ValueError,OSError)):resolve(a)
            self.assertEqual(target.read_text(),'outside')
            for cmd in (['sh','-c','true'],['docker','update','--restart','always','--privileged'],m.ctl(a,'start','--build')):
                with self.assertRaises(ValueError):m.checked_command(cmd)
            self.assertEqual(m.checked_command(m.ctl(a,'start','dashboard')),m.ctl(a,'start','dashboard'))
    def test_approved_update_commands_and_rejected_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);a=self.fixture(p,'home');archive=p/'jobbi-home-20261201T210000Z';archive.mkdir()
            commands=[['docker','info','--format','{{.DockerRootDir}}'],
                      ['docker','image','inspect','--format','{{.Id}}','ghcr.io/b3njaram/jobbi-dashboard@sha256:'+'a'*64],
                      ['docker','image','inspect','--format','{{.Id}}','127.0.0.1:15000/dashboard@sha256:'+'a'*64],
                      m.ctl(a,'create','--force-recreate','--no-build','--pull','never'),
                      m.ctl(a,'--resume-held','start','dashboard'),
                      [m.sys.executable,str(m.ROOT/'scripts/release-inventory.py'),str(a),'--record'],
                      [m.sys.executable,str(m.ROOT/'scripts/restore.py'),str(archive),'--require-exact-images','--data-root',str(p),'--name','recovered-update-1234567890123456','--base-port','19080']]
            for cmd in commands:
                self.assertEqual(m.checked_command(cmd),cmd)
            for cmd in (m.ctl(a,'--resume-held','start','--privileged'),m.ctl(a,'create','--build'),['docker','image','inspect','--format','{{.Id}}','ghcr.io/b3njaram/jobbi-dashboard:latest']):
                with self.assertRaises(ValueError):m.checked_command(cmd)
    def test_recovery_files_reject_links_traversal_and_invalid_locks(self):
        from recovery_fs import read_record, atomic_record, lock_record, owned_child, directory_info
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);a=self.fixture(p,'home');outside=p/'outside';outside.mkdir()
            (outside/'state.json').write_text('untouched')
            (a/'alias').symlink_to(outside,target_is_directory=True)
            (p/'fake-instance').symlink_to(a,target_is_directory=True)
            with self.assertRaises(ValueError):owned_child(p,'fake-instance',directory_info(a))
            for path in (a/'alias/state.json',a/'../outside/state.json'):
                with self.assertRaises((OSError,ValueError)):read_record(path)
                with self.assertRaises((OSError,ValueError)):atomic_record(path,b'changed',0o600)
            self.assertEqual((outside/'state.json').read_text(),'untouched')
            with self.assertRaises(ValueError):
                with lock_record(a/'other.lock'):pass
            (a/'.backup.lock').symlink_to(outside/'state.json')
            with self.assertRaises(OSError):
                with lock_record(a/'.backup.lock'):pass
    def test_recovery_records_use_closed_names_and_internal_history(self):
        import json
        from recovery_fs import read_record, atomic_record, write_cutover_history
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);a=self.fixture(p,'home')
            original=(a/'.env').read_bytes()
            self.assertEqual(read_record(a/'.env'),original)
            for name in ('unapproved.json','authorized_keys','.cutover-history-1.json'):
                target=a/name
                target.write_bytes(b'unchanged')
                with self.assertRaises(ValueError):read_record(target)
                with self.assertRaises(ValueError):atomic_record(target,b'changed',0o600)
                self.assertEqual(target.read_bytes(),b'unchanged')
            atomic_record(a/'.owner-backup.json',b'{}',0o600)
            self.assertEqual(read_record(a/'.owner-backup.json',private=True),b'{}')
            write_cutover_history(a,b'{"state":"prior"}')
            records=[x for x in a.glob('.cutover-history-*.json') if x.name!='.cutover-history-1.json']
            self.assertEqual(len(records),1)
            self.assertEqual(json.loads(records[0].read_text()),{'state':'prior'})
            self.assertEqual(records[0].stat().st_mode&0o777,0o600)
            # An approved filename reached through a symlink must still fail.
            outside=p/'outside';outside.mkdir();(outside/'.env').write_bytes(b'untouched')
            (a/'alias').symlink_to(outside,target_is_directory=True)
            with self.assertRaises(OSError):read_record(a/'alias/.env')
            with self.assertRaises(OSError):atomic_record(a/'alias/.env',b'changed',0o600)
            self.assertEqual((outside/'.env').read_bytes(),b'untouched')
    def test_fixed_executable_dispatch(self):
        with patch.object(m.subprocess,'run') as run:
            run.return_value.stdout='sha256:'+'a'*64
            ref='ghcr.io/b3njaram/dashboard@sha256:'+'a'*64
            self.assertEqual(m.out(['docker','image','inspect','--format','{{.Id}}',ref]),'sha256:'+'a'*64)
            self.assertEqual(run.call_args.args[0],['/usr/bin/docker','image','inspect','--format','{{.Id}}',ref])
            with self.assertRaises(ValueError):m.run(['sh','-c','true'])
    def test_active_pointer_and_interrupted_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);a=self.fixture(p,'home');t=self.fixture(p,'recovered-demo',19080)
            self.assertEqual(resolve(a),a)
            j={'schema':1,'anchor':'home','source':'home','target':t.name,'state':'publishing'}
            save(a,j)
            with self.assertRaises(ValueError):resolve(a)
            save(a,{**j,'state':'active'});self.assertEqual(resolve(a),t)
            (t/m.HOLD).touch()
            with self.assertRaises(ValueError):resolve(a)
            save(a,{**j,'state':'rolled-back'});self.assertEqual(resolve(a),a)
    def test_rebind_preserves_secret_and_candidate_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);s=self.fixture(p,'home');t=self.fixture(p,'recovered-demo',19080)
            with (t/'.env').open('a') as f:f.write('TMDB_API_KEY=restored-secret\n')
            ae=m.env(s);cfg=json.loads((s/'dashboard.json').read_text())
            m.rebind(s,t,ae,cfg)
            e=m.env(t);self.assertEqual(e['DASH_PORT'],'18080');self.assertEqual(e['TMDB_API_KEY'],'restored-secret');self.assertEqual(e['INSTANCE_DIR'],str(t))
            with self.assertRaises(ValueError):m.rebind(s,t,{**ae,'DASH_PORT':'18100'},cfg)
    def test_rollback_stops_candidate_before_source_restarts(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);s=self.fixture(p,'home');t=self.fixture(p,'recovered-demo')
            (s/m.HOLD).touch();events=[];j={'schema':1,'anchor':s.name,'source':s.name,'target':t.name,'source_rows':[{'service':'dashboard','running':True}]}
            with patch.object(m,'stop',side_effect=lambda i:events.append('stop-target')),patch.object(m,'set_candidate'),patch.object(m,'policies',side_effect=lambda i,rows,disable=False:events.append('policy-off' if disable else 'policy-on')),patch.object(m,'run',side_effect=lambda *a:events.append('start-source')),patch.object(m,'snapshot',return_value=[{'service':'dashboard','running':True}]):
                m.restore_source(s,j,s,t)
            self.assertEqual(events,['stop-target','policy-off','start-source','policy-on'])
            self.assertEqual(resolve(s),s)
            self.assertFalse((s/m.HOLD).exists())
