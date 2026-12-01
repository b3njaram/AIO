import json,tempfile,unittest
from pathlib import Path
from pilot_media import soulseek
from optional_recovery import validate,relocate,MEDIA,STATE
class OptionalRecoveryTests(unittest.TestCase):
    def test_soulseek_exact_and_relocated(self):
        with tempfile.TemporaryDirectory() as tmp:
            i=Path(tmp);source=Path('/srv/jobbi-data/laptop-test')
            (i/'deployment').mkdir();(i/STATE).mkdir(parents=True)
            (i/'.env').write_text('OWNER_UID=1000\nOWNER_GID=1000\nCOMPOSE_PROFILES=music\n')
            c={'username':'jobbi-'+'a'*16,'password':'b'*48,'api_key':'c'*48,'ui_password':'d'*48}
            (i/STATE/'soulseek.json').write_text(json.dumps(c))
            for n in ('slskd','shares','downloads','incomplete'):(i/STATE/n).mkdir()
            (i/STATE/'soulseek-adapter.before').write_text('fixture')
            cfg={'services':soulseek(source,1000,1000,c)}
            (i/MEDIA).write_text(json.dumps(cfg))
            checked=validate(i,source)
            self.assertEqual(checked,cfg)
            relocate(i,source,19080,checked)
            s=json.loads((i/MEDIA).read_text())['services']['slskd']
            self.assertEqual(s['ports'],['127.0.0.1:19093:5030'])
            self.assertTrue(all(v.startswith(str(i)+'/') for v in s['volumes']))
            self.assertEqual(s['environment']['SLSKD_PASSWORD'],c['ui_password'])
            self.assertTrue((i/'.optional-recovery.json').is_file())
    def test_incomplete_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            i=Path(tmp);(i/'deployment').mkdir();(i/'.env').write_text('COMPOSE_PROFILES=music\n')
            (i/MEDIA).write_text('{}')
            with self.assertRaises(ValueError):validate(i)
