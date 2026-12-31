import datetime as dt,tempfile,unittest
from pathlib import Path
from unittest.mock import patch,Mock
import fleet_maintenance as m
class Tests(unittest.TestCase):
    def fixture(self):
        return {'id':'a'*32,'operation':'restart','target':'backend','expires':(dt.datetime.now(dt.timezone.utc)+dt.timedelta(minutes=10)).isoformat()}
    def test_exact_approval_and_replay(self):
        q=self.fixture()
        with tempfile.TemporaryDirectory() as d,patch.object(m.fleet_agent,'identity'),patch.object(m,'request',return_value=q),patch.object(m,'contact',side_effect=[{'request':q},{'ok':True}]) as contact,patch.object(m,'journal',return_value={}),patch.object(m,'atomic'):
            op=Mock(return_value={'running':True,'health':'healthy'})
            with self.assertRaises(ValueError):m.handle(Path(d),{'action':'approve','request':q,'consent':False},op)
            with self.assertRaises(ValueError):m.handle(Path(d),{'action':'approve','request':{**q,'target':'dashboard'},'consent':True},op)
            op.assert_not_called()
            self.assertEqual(m.handle(Path(d),{'action':'approve','request':q,'consent':True},op)['state'],'succeeded')
            op.assert_called_once_with(Path(d),{'action':'management','request':{'action':'restart','service':'backend','consent':True}})
            self.assertEqual(contact.call_count,2)
        with tempfile.TemporaryDirectory() as d,patch.object(m.fleet_agent,'identity'),patch.object(m,'request',return_value=q),patch.object(m,'journal',return_value={q['id']:{'state':'claiming'}}),patch.object(m,'contact') as contact:
            with self.assertRaises(ValueError):m.handle(Path(d),{'action':'approve','request':q,'consent':True},Mock())
            contact.assert_not_called()
    def test_invalid_target_and_expiry(self):
        q=self.fixture()
        for change in ({'target':'backend;id'},{'operation':'shell'},{'expires':'2020-01-01T00:00:00+00:00'}):
            with self.assertRaises(ValueError):m.validate({**q,**change})

    def test_old_ledger_plus_new_requests_survive_restart_and_lost_claim(self):
        import json
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = {format(n,'032x'):{'state':'succeeded'} for n in range(60)}
            m.atomic(root/'.fleet-maintenance.json',old)
            for n in range(60,125):
                q = {**self.fixture(), 'id':format(n,'032x')}
                path, _ = m.reserve_receipt(root,q,'approve')
                self.assertEqual(json.loads(path.read_text())['state'],'claiming')
            for n in [0,59,60,124]:
                with self.assertRaises(ValueError):
                    m.reserve_receipt(root,{**q,'id':format(n,'032x')},'approve')
            self.assertEqual(m.journal(root),old)
            lost = {**q,'id':'f'*32}
            op = Mock()
            with patch.object(m.fleet_agent,'identity'),patch.object(m,'request',return_value=lost),patch.object(m,'contact',side_effect=OSError):
                with self.assertRaises(OSError):m.handle(root,{'action':'approve','request':lost,'consent':True},op)
                with self.assertRaises(ValueError):m.handle(root,{'action':'approve','request':lost,'consent':True},op)
                op.assert_not_called()

    def test_fleet_service_events_and_exact_host_verification(self):
        root=Path('/fixture')
        revision='c'*40
        events=Mock(return_value={'counts':{'error':1,'warning':2,'timeout':3},'sample_lines':10,'private':'must not be shared'})
        summary=m.execute(root,{'operation':'service-events','target':'backend'},events)
        self.assertNotIn('must not be shared',summary)
        self.assertIn('10 lines, 1 errors, 2 warnings, 3 timeouts',summary)
        checks={'revision_matches':True,'inventory_complete':True,'services':{'failed':0,'healthy':2,'unverified':1}}
        operation=Mock(return_value=checks)
        self.assertIn(revision,m.execute(root,{'operation':'host-verify','target':revision},operation))
        operation.assert_called_once_with(root,{'action':'host_update_verify','expected':revision})
        checks['revision_matches']=False
        with self.assertRaises(ValueError):m.execute(root,{'operation':'host-verify','target':revision},operation)

    def test_rollback_preparation_pins_revision_and_never_reboots(self):
        revision='d'*40
        state={'phase':'installed','installed':revision,'sequence':4}
        request={'operation':'host-prepare-rollback','target':revision}
        operation=Mock(side_effect=[state,{'accepted':True}])
        root=Path('/fixture')
        self.assertIn('Owner restart required',m.execute(root,request,operation))
        self.assertEqual(operation.call_count,2)
        self.assertEqual(operation.call_args.args[1]['request'],
                         {'command':'rollback','sequence':4,'installed':revision,'consent':True})
        operation=Mock(return_value={**state,'installed':'e'*40})
        with self.assertRaises(ValueError):m.execute(root,request,operation)
        operation.assert_called_once()

    def test_standing_grant_is_scoped_revocable_and_requires_identical_enrollment(self):
        import json
        request = {'action':'enable-grant','operations':['host-status'],'consent':True}
        q = {**self.fixture(),'operation':'host-status','target':''}
        enrollment = {'id':'a'*32,'token':'c'*43,'state':'enabled'}
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            with patch.object(m.fleet_agent,'identity'), patch.object(m.fleet_agent,'read',return_value=enrollment),                     patch.object(m,'request',return_value=q) as pending,                     patch.object(m,'contact',side_effect=[{'request':q},{'ok':True}]) as contact:
                operation=Mock(return_value={'phase':'installed'})
                self.assertIsNone(m.poll(root,operation))
                with self.assertRaises(ValueError):
                    m.handle(root,{**request,'operations':['restart']},operation)
                m.handle(root,request,operation)
                enrollment['token']='d'*43
                self.assertIsNone(m.poll(root,operation))
                enrollment['token']='c'*43
                pending.return_value=self.fixture()
                self.assertIsNone(m.poll(root,operation))
                contact.assert_not_called()
                pending.return_value=q
                self.assertEqual(m.poll(root,operation)['state'],'succeeded')
                receipt=json.loads((root/'.fleet-maintenance-receipts'/q['id']).read_text())
                self.assertEqual(receipt['decision'],'standing')
                with self.assertRaises(ValueError):m.poll(root,operation)
                m.handle(root,{'action':'revoke-grant','consent':True},operation)
                self.assertIsNone(m.poll(root,operation))
                operation.assert_called_once_with(root,{'action':'host_update_status'})

    def test_mutation_grants_exact_scope_and_legacy_runner_gate(self):
        grant={'operations':['backup','restart:backend','package-update:jobbi-home-v1.0.0']}
        self.assertTrue(m.valid_scope(grant['operations']))
        for op,target in (('backup',''),('restart','backend'),('package-update','jobbi-home-v1.0.0')):
            request={'operation':op,'target':target}
            self.assertTrue(m.covered(grant,request,True))
            self.assertFalse(m.covered(grant,request,False))
        for op,target in (('restart','frontend'),('package-update','jobbi-home-v1.0.1'),('vendor-update','all')):
            self.assertFalse(m.covered(grant,{'operation':op,'target':target},True))
        run=Mock(return_value={'state':'complete','tag':'jobbi-home-v1.0.0'})
        result=m.execute(Path('/fixture'),{'operation':'package-update','target':'jobbi-home-v1.0.0'},run)
        self.assertIn('complete',result)
        run.assert_called_once_with(Path('/fixture'),{'action':'updates','request':{'action':'apply','tag':'jobbi-home-v1.0.0','consent':True}})

    def test_operations_update_all_uses_verified_center(self):
        root=Path('/fixture')
        q={'operation':'vendor-update','target':'all'}
        operation=Mock(return_value={'state':'complete'})
        self.assertEqual(m.execute(root,q,operation),'Application updates: complete')
        operation.assert_called_once_with(root,{'action':'updates','request':{'action':'update-sync','group':None,'consent':True}})
        operation.return_value={'state':'complete_with_remaining'}
        self.assertIn('remaining versions require review',m.execute(root,q,operation))
        operation.return_value={'state':'failed'}
        with self.assertRaises(ValueError):m.execute(root,q,operation)
        # No pre-existing standing permission authorizes this combined mutation.
        self.assertFalse(m.valid_scope(['vendor-update:all']))
    def test_activation_needs_exact_staged_or_rollback_destination(self):
        i=Path('/fixture')
        for phase,key in (('staged','target'),('rolling_back','previous')):
            target='b'*40
            status={'phase':phase,key:target,'installed':'c'*40,'sequence':4}
            operate=Mock(side_effect=[status,{'accepted':True}])
            request={'operation':'host-activate','target':target}
            self.assertIn(target,m.execute(i,request,operate))
            self.assertEqual(operate.call_args.args[1]['request'],
                             {'command':'reboot','consent':True,'installed':'c'*40,'sequence':4})
            operate=Mock(return_value=status)
            with self.assertRaises(ValueError):m.execute(i,{**request,'target':'d'*40},operate)
            operate.assert_called_once()

    def test_revocation_during_poll_prevents_claim(self):
        root=Path('/fixture')
        with patch.object(m.fleet_agent,'identity'),tempfile.TemporaryDirectory() as tmp:
            with patch.object(m,'standing_grant',side_effect=[{'operations':['diagnostics']},None]),patch.object(m,'request',return_value=self.fixture()),patch.object(m,'claim') as claim:
                self.assertIsNone(m.poll(Path(tmp),Mock()))
                claim.assert_not_called()
        for phase,key in [('staged','target'),('rolling_back','previous')]:
            report={'phase':phase,key:'c'*40}
            self.assertEqual(m.execute(root,{'operation':'host-status','target':''},Mock(return_value=report)),
                             'Host update state: '+phase+' '+'c'*40)

    def test_receipt_helper_rejects_path_traversal_without_outer_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for ident in ('../outside','/tmp/example','a'*31,'A'*32):
                with self.assertRaises(ValueError):m.reserve_receipt(root,{**self.fixture(),'id':ident},'approve')
            self.assertFalse((root/'.fleet-maintenance-receipts').exists())
