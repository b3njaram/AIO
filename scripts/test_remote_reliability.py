import argparse,contextlib,fcntl,io,json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
import host_update_guard as g
import release_updates as updates
import production_cutover as cutover
import owner_recovery as recovery
import technician
import update_credentials as creds

class Reliability(unittest.TestCase):
    def test_guard_waits_for_new_boot_and_rolls_back_once(self):
        record={'phase':'armed','sequence':2,'base':'a'*40,'target':'b'*40,'boot':'old','units':[], 'first_check':None,'healthy_since':None}
        state={'phase':'installed','sequence':2,'base':'a'*40,'target':'b'*40}
        with patch.object(g,'record',return_value=record),patch.object(g.h,'state',return_value=state),patch.object(g,'boot_id',return_value='old'),patch.object(g,'save') as save,patch.object(g.h,'rollback') as rollback,patch.object(g,'reboot') as reboot:
            g.tick();save.assert_not_called();rollback.assert_not_called();reboot.assert_not_called()
        record.update(check_boot='new',first_check=100,healthy_since=None)
        with patch.object(g,'record',return_value=record),patch.object(g.h,'state',return_value=state),patch.object(g,'boot_id',return_value='new'),patch.object(g.h,'revision',return_value='b'*40),patch.object(g,'healthy',return_value=False),patch.object(g.time,'monotonic',return_value=701),patch.object(g,'save') as save,patch.object(g.h,'rollback') as rollback,patch.object(g,'reboot') as reboot:
            g.tick();rollback.assert_called_once();reboot.assert_called_once();self.assertEqual(save.call_args.args[0]['phase'],'rollback')
        record.update(phase='rollback',rollback_boot='new')
        with patch.object(g,'record',return_value=record),patch.object(g.h,'state',return_value={**state,'phase':'rolled_back'}),patch.object(g,'boot_id',return_value='third'),patch.object(g.h,'revision',return_value='a'*40),patch.object(g,'save') as save,patch.object(g,'reboot') as reboot:
            g.tick();self.assertEqual(save.call_args.args[0]['phase'],'rolled_back');reboot.assert_not_called()
    def test_guard_accepts_stable_health(self):
        state={'phase':'installed','sequence':2,'base':'a'*40,'target':'b'*40}
        r={**state,'phase':'armed','boot':'old','check_boot':'new','units':[],'first_check':100,'healthy_since':100}
        with patch.object(g,'record',return_value=r),patch.object(g.h,'state',return_value=state),patch.object(g,'boot_id',return_value='new'),patch.object(g.h,'revision',return_value='b'*40),patch.object(g,'healthy',return_value=True),patch.object(g.time,'monotonic',return_value=161),patch.object(g,'save') as save,patch.object(g.h,'rollback') as rollback:
            g.tick();self.assertEqual(save.call_args.args[0]['phase'],'healthy');rollback.assert_not_called()
    def test_guard_does_not_rollback_mismatched_transaction(self):
        with patch.object(g,'record',return_value={'phase':'armed','sequence':1,'base':'a','target':'b'}),patch.object(g.h,'state',return_value={'sequence':2}),patch.object(g,'boot_id',return_value='new'),patch.object(g,'save') as save,patch.object(g.h,'rollback') as rb:
            g.tick();self.assertEqual(save.call_args.args[0]['phase'],'review');rb.assert_not_called()
    def test_cross_process_serialization(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=Path(tmp)
            with (a/'.owner-operation.lock').open('w') as lock:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                self.assertTrue(recovery.operation_running(a))
                with self.assertRaisesRegex(ValueError,'another process'):
                    with recovery.operation_lock(a):pass
            with recovery.operation_lock(a):
                self.assertTrue(recovery.operation_running(a))
            self.assertFalse(recovery.operation_running(a))
    def test_resume_exact_duplicate_journal_without_restarting_disabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            i=Path(tmp)
            rows=[{'service':'dashboard','id':'d','running':True},{'service':'music','id':'m','running':False}]
            record={'source':i.name,'tag':'fixture','source_rows':rows}
            hold=i/'.upgrade-hold.json';hold.write_text(json.dumps({'state':'held','update':True,'services':['dashboard']}));hold.chmod(0o600)
            journal=i/'.backup-running-services';journal.write_text('dashboard\n');journal.chmod(0o600)
            def run(cmd,*args):
                self.assertFalse(journal.exists());self.assertEqual(cmd[-2:],['start','dashboard'])
            with patch.object(updates,'pending',return_value=record),patch('active_instance.sibling',return_value=i),patch.object(updates,'read',return_value=None),patch.object(cutover,'snapshot',return_value=rows),patch.object(cutover,'run',side_effect=run),patch.object(cutover,'policies'),patch.object(cutover,'ready'),patch.object(updates,'clear_pending'),patch.object(updates,'write_job'):
                updates.resume_original(i)
            self.assertFalse(hold.exists());self.assertFalse(journal.exists())
    def test_boot_cutover_only_recovers_before_publication(self):
        i=Path('/fixture/source');t=Path('/fixture/target')
        for phase,auto,expected in [('prepared',False,True),('trial',False,True),('rolling-back',True,True),('rolling-back',False,False),('publishing',False,False),('review',False,False)]:
            with patch.object(cutover,'read',return_value={'state':phase,'source':'source','target':'target','safe_auto_rollback':auto}),patch.object(cutover,'sibling',side_effect=[i,t]),patch.object(cutover,'lock'),patch.object(cutover,'restore_source') as restore:
                cutover.recover_boot(i);self.assertEqual(restore.called,expected,phase)
    def test_cli_uses_existing_fixed_owner_operation(self):
        args=argparse.Namespace(command='app-update',tag='jobbi-home-v1.2.3',group='photos')
        self.assertEqual(technician.request(args),{'action':'updates','request':{'action':'apply','tag':'jobbi-home-v1.2.3','group':'photos','consent':True}})
        self.assertEqual(technician.request(argparse.Namespace(command='resume-backup')),{'action':'technician-resume-backup'})
    def test_foreground_status_never_dispatches_credentials_or_prints_tokens(self):
        with patch.object(technician,'worker',return_value={'state':'active','password':'secret','token':'private','services':[{'id':'movies','installed':True,'api_key':'secret'}]}) as worker:
            with self.assertRaises(ValueError):
                technician.read_only_report({'action':'soulseek'})
            worker.assert_not_called()
            self.assertEqual(technician.read_only_report({'action':'technician-status'}),{'state':'active','services':[{'id':'movies','installed':True}]})
            worker.assert_called_once_with({'action':'technician-status'})

    def test_github_credentials_only_for_exact_jobbi_paths(self):
        from contextlib import redirect_stdout
        for host,path,expected in [('github.com','b3njaram/movies.git',True),('github.com','other/movies.git',False),('evil.example','b3njaram/AIO.git',False)]:
            out=io.StringIO()
            with patch.object(creds,'read_token',return_value='fixture'),redirect_stdout(out):
                creds.git_get(io.StringIO('protocol=https\nhost='+host+'\npath='+path+'\n\n'))
            self.assertEqual('password=fixture' in out.getvalue(),expected)

    def test_standing_reports_online_only_after_forward_acceptance(self):
        import standing_support as standing,ssh_support, fleet_agent, subprocess
        from types import SimpleNamespace
        for accepted in (False,True):
            with tempfile.TemporaryDirectory() as tmp:
                events=[]
                child=Mock();child.poll.side_effect=[1,1,1,1] if accepted else [1,1,1]
                def popen(argv,**kwargs):
                    Path(argv[argv.index('-S')+1]).touch()
                    return child
                def command(argv,**kwargs):
                    if 'forward' in argv:
                        events.append('forward')
                        if not accepted:raise subprocess.CalledProcessError(1,argv)
                    return SimpleNamespace(returncode=0)
                def report(i,c,active,*args,**kwargs):events.append('online' if active else 'closed')
                argv=['/usr/bin/ssh','-N','-R','127.0.0.1:20000:127.0.0.1:17995','user@relay']
                with patch.object(standing,'INSTANCE',Path(tmp)),patch.object(standing.os,'geteuid',return_value=1000),patch.object(standing,'enabled',return_value=True),patch.object(standing,'probe',return_value=({},argv)),patch.object(standing.subprocess,'Popen',side_effect=popen),patch.object(standing.subprocess,'run',side_effect=command),patch.object(standing.signal,'signal'),patch.object(fleet_agent,'read',return_value={'state':'enabled'}),patch.object(ssh_support,'guided_request'),patch.object(ssh_support,'report',side_effect=report):
                    with self.assertRaises((ValueError,subprocess.CalledProcessError)):standing.worker()
                self.assertEqual(events,['forward','online','closed'] if accepted else ['forward','closed'])
