import json,tempfile,unittest
from pathlib import Path
from pilot_media import soulseek
from optional_recovery import validate,relocate,MEDIA,STATE
from private_origins import atomic_write
class OptionalRecoveryTests(unittest.TestCase):
    def test_soulseek_exact_and_relocated(self):
        with tempfile.TemporaryDirectory() as tmp:
            i=Path(tmp);source=Path('/srv/jobbi-data/laptop-test')
            (i/'deployment').mkdir();(i/STATE).mkdir(parents=True)
            (i/'.env').write_text('OWNER_UID=1000\nOWNER_GID=1000\nCOMPOSE_PROFILES=music\n')
            c={'username':'jobbi-'+'a'*16,'password':'b'*48,'api_key':'c'*48,'ui_password':'d'*48}
            atomic_write(i/STATE/'soulseek.json',json.dumps(c).encode(),0o600)
            for n in ('slskd','shares','downloads','incomplete'):(i/STATE/n).mkdir()
            (i/STATE/'soulseek-adapter.before').write_text('fixture')
            cfg={'services':soulseek(source,1000,1000,c)}
            atomic_write(i/MEDIA,json.dumps(cfg).encode(),0o600)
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

    def test_invidious_credentials_and_paths_relocated(self):
        from pilot_media import invidious,merge_services
        with tempfile.TemporaryDirectory() as tmp:
            i=Path(tmp);source=Path('/srv/jobbi-data/laptop-test')
            (i/'deployment').mkdir();(i/STATE/'invidious-source/docker').mkdir(parents=True)
            (i/STATE/'invidious-source/config/sql').mkdir(parents=True)
            (i/STATE/'invidious-source/docker/init-invidious-db.sh').write_text('fixture')
            (i/STATE/'invidious-adapter.before').write_text('fixture')
            (i/'.env').write_text('OWNER_UID=1000\nOWNER_GID=1000\nCOMPOSE_PROFILES=music\n')
            pins=json.loads((Path(__file__).resolve().parents[1]/'deploy/invidious-pilot.json').read_text())
            (i/'deployment/invidious-pilot.json').write_text(json.dumps(pins))
            secret={'db':'a'*48,'hmac':'b'*48,'companion':'c'*16}
            cfg=invidious(source,pins['images'],source/STATE/'invidious-source',secret)
            v=cfg['services']['invidious']['environment']
            settings=json.loads(v['INVIDIOUS_CONFIG']);settings.update(domain='192.168.1.171',external_port=18091,https_only=True)
            v['INVIDIOUS_CONFIG']=json.dumps(settings)
            merge_services(cfg,{'jobbi-music':{'environment':{'JOBBI_LOCAL_INVIDIOUS':'true','JOBBI_INVIDIOUS_PUBLIC_ORIGIN':'https://192.168.1.171:18091','INVIDIOUS_URL':'disabled','INVIDIOUS_BACKUPS':''}}})
            atomic_write(i/MEDIA,json.dumps(cfg).encode(),0o600)
            checked=validate(i,source);relocate(i,source,19080,checked)
            new=json.loads((i/MEDIA).read_text())['services'];settings=json.loads(new['invidious']['environment']['INVIDIOUS_CONFIG'])
            self.assertEqual(settings['db']['password'],secret['db'])
            self.assertEqual(settings['hmac_key'],secret['hmac'])
            self.assertEqual(new['invidious-companion']['environment']['SERVER_SECRET_KEY'],secret['companion'])
            self.assertEqual(settings['domain'],'127.0.0.1')
            self.assertEqual(settings['external_port'],19092)
            self.assertTrue(new['invidious-db']['volumes'][1].startswith(str(i)+'/'))
