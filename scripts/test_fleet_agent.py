import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import fleet_agent as a
class FleetAgentTests(unittest.TestCase):
    def test_explicit_consent_retry_and_disable(self):
        with tempfile.TemporaryDirectory() as tmp:
            i=Path(tmp)
            with patch.object(a,'identity',return_value={'COMPOSE_PROFILES':'music'}),patch.object(a,'services',return_value=['Jobbi Music']),patch.object(a.share,'report',return_value={}),patch.object(a,'request') as request:
                with self.assertRaises(ValueError):a.operate(i,'enable','a'*43,False)
                self.assertFalse((i/a.CONFIG).exists())
                request.side_effect=OSError()
                with self.assertRaises(OSError):a.operate(i,'enable','a'*43,True)
                pending=a.read(i);self.assertEqual(pending['state'],'pending')
                self.assertEqual(a.operate(i,'send'),'disabled')
                request.side_effect=None
                self.assertEqual(a.operate(i,'enable','a'*43,True),'enabled')
                self.assertEqual(a.read(i)['id'],pending['id'])
                self.assertEqual(a.operate(i,'send'),'reported')
                request.side_effect=OSError()
                self.assertEqual(a.operate(i,'disable'),'disabled_local_only')
                self.assertEqual(a.status(i),'disabled')
