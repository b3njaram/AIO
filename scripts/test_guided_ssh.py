"""Disposable owner-side approval and response-loss fixtures."""
import hashlib,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import ssh_support as s

class GuidedApprovalTests(unittest.TestCase):
    def test_no_approval_no_key_generation_or_apply(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(s.fleet_agent,'identity'),patch.object(s,'configured'),patch.object(s,'prepare_assignment') as prepare,patch.object(s,'apply_assignment') as apply,patch.object(s,'guided_request') as request:
            for act in ('guided-prepare','guided-apply','guided-deny'):
                response=s.operate(Path(tmp),{'action':act,'request':'a'*32,'consent':False})
                self.assertEqual(response['phase'],'error')
            prepare.assert_not_called();apply.assert_not_called();request.assert_not_called()
    def test_exact_assignment_and_retry_after_ack_loss(self):
        d={'relay':'relay.example.com','forward_port':20000};req='a'*32
        digest=hashlib.sha256(json.dumps(d,sort_keys=True).encode()).hexdigest()
        with tempfile.TemporaryDirectory() as tmp,patch.object(s,'guided_request') as request,patch.object(s,'guided_status',return_value={'phase':'configured'}),patch.object(s,'apply_assignment') as apply:
            request.return_value={'phase':'assigned','request':req,'assignment':d}
            with self.assertRaises(ValueError):
                s.guided(Path(tmp),{'action':'guided-apply','request':req,'digest':'bad','consent':True})
            apply.assert_not_called()
            q={'action':'guided-apply','request':req,'digest':digest,'consent':True}
            request.side_effect=[{'phase':'assigned','request':req,'assignment':d},OSError('lost acknowledgement'),{'phase':'assigned','request':req,'assignment':d},{}]
            with self.assertRaises(OSError):s.guided(Path(tmp),q)
            self.assertEqual(s.guided(Path(tmp),q)['phase'],'configured')
            self.assertEqual(apply.call_count,2)
            self.assertEqual(apply.call_args.args,(Path(tmp),d))
    def test_denial_does_not_apply(self):
        req='a'*32
        with tempfile.TemporaryDirectory() as tmp,patch.object(s,'guided_request',return_value={'phase':'assigned','request':req}),patch.object(s,'guided_status',return_value={'phase':'denied'}),patch.object(s,'apply_assignment') as apply:
            self.assertEqual(s.guided(Path(tmp),{'action':'guided-deny','request':req,'consent':True})['phase'],'denied')
            apply.assert_not_called()

    def test_authenticated_assignment_checked_without_manual_comparison(self):
        from test_provision_ssh_support import pub
        prepared={'schema':1,'agent':'a'*32,'relay_client_key':pub(1),'appliance_host_key':pub(2)}
        d={**prepared,'relay':'relay.example.com','forward_port':20000,'relay_port':2222,'transport':'cloudflare','relay_user':'jbr_'+'a'*24,'jump_user':'jbj_'+'a'*24,'support_user':'jobbi-support','technician_key':pub(3),'relay_host_key':pub(4)}
        with tempfile.TemporaryDirectory() as tmp,patch.object(s,'guided_request',return_value={'phase':'assigned','request':'b'*32,'assignment':d}),patch.object(s,'prepare_assignment',return_value=prepared):
            self.assertEqual(s.guided_status(Path(tmp))['verification'],'authenticated-assignment')
            d['appliance_host_key']=pub(5)
            with self.assertRaises(ValueError):s.guided_status(Path(tmp))
