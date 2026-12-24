import importlib.util,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('stage_upgrade',Path(__file__).with_name('stage-upgrade.py'))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class MusicUpgrade(unittest.TestCase):
    def test_only_reviewed_pin_changes(self):
        self.assertTrue(m.compatible_pins({'navidrome':m.PREVIOUS_MUSIC_PIN},8))
        self.assertFalse(m.compatible_pins({'navidrome':'a'*40},8))
        self.assertFalse(m.compatible_pins({'navidrome':m.PREVIOUS_MUSIC_PIN},7))
        self.assertTrue(m.compatible_pins(m.PINS,8))
        self.assertTrue(m.compatible_pins({'movies':'d92fa62a3acffafa952a8af56b614a05571e1079'},8))
        self.assertTrue(m.compatible_pins({'navidrome':'b3b335ce46be42b0721aa72c262ced4b503adc6a','movies':'a11d9f63f0b5384434a774e8aa0039e6e07670bf'},8))
        self.assertFalse(m.compatible_pins({'navidrome':'b3b335ce46be42b0721aa72c262ced4b503adc6a'},7))
        self.assertTrue(m.compatible_pins({'movies':m.PREVIOUS_MOVIES_PIN},8))
        self.assertFalse(m.compatible_pins({'movies':m.PREVIOUS_MOVIES_PIN},7))
    def test_stopped_candidate_generates_independent_secret_and_updates_pin(self):
        with tempfile.TemporaryDirectory() as tmp:
            i=Path(tmp);(i/'.env').write_text('MUSIC_DB_PASSWORD=fixture\n')
            release={'source_pins':{'navidrome':m.PREVIOUS_MUSIC_PIN},'customer_patch_version':8}
            with patch.object(m,'run_network') as fetch, patch.object(m.subprocess,'run'), patch.object(m.subprocess,'check_output',return_value=m.PINS['navidrome']+'\n'), patch.object(m,'apply') as apply,patch.object(m,'migrate'):
                m.migrate_sources(i,release)
            self.assertEqual(release['source_pins']['navidrome'],m.PINS['navidrome'])
            self.assertEqual(fetch.call_args.args[0][-1],m.PINS['navidrome'])
            apply.assert_called_once_with(i,'navidrome')
            env=dict(x.split('=',1) for x in (i/'.env').read_text().splitlines())
            self.assertEqual(env['MUSIC_DB_PASSWORD'],'fixture')
            self.assertRegex(env['MUSIC_QUARANTINE_SECRET'],'^[a-f0-9]{64}$')
            self.assertEqual((i/'.env').stat().st_mode&0o777,0o600)

    def test_previous_streamhub_pin_migrates_only_stopped_candidate(self):
        with tempfile.TemporaryDirectory() as tmp:
            i=Path(tmp);(i/'.env').write_text('MOVIE_SECRET=fixture\n')
            release={'source_pins':{'movies':m.PREVIOUS_MOVIES_PIN},'customer_patch_version':8}
            with patch.object(m,'run_network') as fetch,patch.object(m.subprocess,'run'),patch.object(m.subprocess,'check_output',return_value=m.PINS['movies']+'\n'),patch.object(m,'apply') as apply,patch.object(m,'migrate'):
                m.migrate_sources(i,release)
            self.assertEqual(release['source_pins']['movies'],m.PINS['movies'])
            self.assertEqual(fetch.call_args.args[0][-1],m.PINS['movies'])
            apply.assert_called_once_with(i,'movies')
            self.assertIn('MOVIE_SECRET=fixture',(i/'.env').read_text())
