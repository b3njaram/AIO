import json,tempfile,unittest
from pathlib import Path
from customer_patches import normalize_playlist_visibility, migrate, music_security_minimatch
class PatchTests(unittest.TestCase):
    def test_incremental_patch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);music=root/'sources/navidrome/jobbi-music/server/index.js';music.parent.mkdir(parents=True)
            music.write_text("async function subsonic(){\n  return data;\n}\nconst route = handler")
            movies=root/'sources/movies/backend/auth.js';movies.parent.mkdir(parents=True)
            movies.write_text("httpOnly: true, sameSite: 'lax'\nhttpOnly: true, sameSite: 'lax'")
            m=music.parent.parent/'Dockerfile'
            m.write_text('FROM node:22-alpine AS build\nFROM node:22-alpine\nENV NODE_ENV=production\nUSER node\nEXPOSE 3131\n')
            (m.parent/'package.json').write_text('{"dependencies":{"archiver":"^7.0.1"}}')
            (music.parent/'collection-download.js').write_text("import archiver from 'archiver';\nconst archive=archiver('zip',{zlib:{level:0},forceZip64:true});")
            b=movies.parent/'Dockerfile'
            b.write_text('FROM node:20-alpine\nRUN apk add --no-cache python3 make g++ ffmpeg\nRUN npm install --omit=dev\n')
            migrate(root,{'navidrome':'pin','movies':'pin'},2)
            self.assertIn('sha256:',m.read_text())
            self.assertIn('apk del .jobbi-build-deps',b.read_text())
            self.assertNotIn('FROM node:20-alpine',b.read_text())
            self.assertIn("Object.hasOwn(p,'public')",music.read_text())
            self.assertEqual(movies.read_text().count('JOBBI_PRIVATE_HTTPS'),2)
            self.assertIn('libcrypto3>=3.5.9-r2',m.read_text())
            self.assertIn('libssl3>=3.5.9-r2',m.read_text())
            self.assertIn('zlib>=1.4-r0',m.read_text())
            self.assertIn('new ZipArchive', (music.parent/'collection-download.js').read_text())
            self.assertIn('8.0.0',(m.parent/'package.json').read_text())
            self.assertIn('busybox>=1.37.0-r32',m.read_text())
            self.assertIn('busybox-binsh>=1.37.0-r32',m.read_text())
            self.assertIn('ssl_client>=1.37.0-r32',m.read_text())
            self.assertEqual(json.loads((m.parent/'package.json').read_text())['overrides'],{'readdir-glob':{'minimatch':'11.0.10'}})
            self.assertIn("archive.glob('*.flac'",m.read_text())
            before=m.read_bytes();migrate(root,{'navidrome':'pin'},8);self.assertEqual(m.read_bytes(),before)
    def test_version_seven_minimatch_migration_retains_prior_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);music=root/'sources/navidrome/jobbi-music';music.mkdir(parents=True)
            manifest=music/'package.json';docker=music/'Dockerfile'
            manifest.write_text('{"overrides":{"readdir-glob":{"minimatch":"11.0.9"}}}')
            docker.write_text("assert.equal(package.version,'11.0.9');archive.glob('*.flac');")
            migrate(root,{'navidrome':'pin'},7)
            self.assertEqual(json.loads(manifest.read_text())['overrides']['readdir-glob']['minimatch'],'11.0.10')
            self.assertIn("version,'11.0.10'",docker.read_text())
            with self.assertRaises(ValueError):music_security_minimatch(root)
    def test_unrecognized_source_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);music=root/'sources/navidrome/jobbi-music/server/index.js';music.parent.mkdir(parents=True);music.write_text('unexpected')
            with self.assertRaises(ValueError):normalize_playlist_visibility(root)
            self.assertEqual(music.read_text(),'unexpected')
if __name__=='__main__':unittest.main()
