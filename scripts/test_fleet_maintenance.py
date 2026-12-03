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
