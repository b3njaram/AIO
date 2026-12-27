"""Static safety regressions for the package update recipes; runtime tests are CI."""
import hashlib,json,os,re,subprocess,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
PATCHES=ROOT/'deploy/security-patches'
class Tests(unittest.TestCase):
    def test_shell_syntax_and_safety(self):
        for filename in ('debian-patch.sh','alpine-patch.sh'):
            p=PATCHES/filename
            subprocess.run(['sh','-n',str(p)],check=True)
            s=p.read_text()
            for bad in ('--allow-unauthenticated','--allow-untrusted','--allow-downgrades'):
                self.assertNotIn(bad,s)
        deb=(PATCHES/'debian-patch.sh').read_text()
        self.assertIn('--only-upgrade --no-remove',deb)
        self.assertIn('test "$ID" = debian\ntest "$VERSION_CODENAME" = "$suite"',deb)
        self.assertIn('signed-by=/usr/share/keyrings/debian-archive-keyring.gpg',deb)
        self.assertIn('dpkg --compare-versions "$actual" ge "$minimum"',deb)
        alpine=(PATCHES/'alpine-patch.sh').read_text()
        self.assertIn('comm -23',alpine)
        self.assertIn('case "$(apk version -t "$actual" "$minimum")"',alpine)
    def test_kuma_healthcheck_is_exact_pinned_source_and_offline(self):
        d=ROOT/'deploy/uptime-kuma'
        digest='d16fd78404ed92d7e8b61f535790f4f508d807d5d76c2d9fbb275e2cd86f3f9e'
        self.assertEqual(hashlib.sha256((d/'healthcheck.go').read_bytes()).hexdigest(),digest)
        recipe=(d/'Dockerfile').read_text()
        self.assertIn('COPY healthcheck.go /src/healthcheck.go',recipe)
        self.assertIn(digest+' /src/healthcheck.go | sha256sum -c -',recipe)
        self.assertNotIn('https://raw.githubusercontent.com/louislam/uptime-kuma',recipe)
        self.assertIn('MIT License',(d/'HEALTHCHECK-LICENSE').read_text())
    def test_kuma_security_floor_survives_superseded_revision(self):
        recipe=(ROOT/'deploy/uptime-kuma/Dockerfile').read_text()
        block=recipe.split('RUN set -eu;',1)[1].split('COPY --from=healthcheck',1)[0]
        self.assertIn("chromium_floor='156.0.8078.108-1~deb12u1'",block)
        self.assertIn('version="$(candidate chromium)"',block)
        self.assertIn('dpkg --compare-versions "$2" ge "$3"',block)
        self.assertIn('dpkg --compare-versions "$2" ge "$installed"',block)
        self.assertIn('--no-remove',block)
        subprocess.run(['sh','-n'],input='set -eu;'+block,text=True,check=True)
    def test_exact_bookworm_database_and_monitor_security_floors(self):
        db=(PATCHES/'Dockerfile.postgres').read_text()
        monitor=(ROOT/'deploy/uptime-kuma/Dockerfile').read_text()
        block=db.split('# December 16 exact-image report:',1)[1].split('USER postgres',1)[0]
        # Common floors apply to both Invidious and Immich PostgreSQL images
        # without changing their pinned vendor versions or overlay schema.
        for floor in ('bsdutils=1:2.38.1-5+deb12u4','libblkid1=2.38.1-5+deb12u4',
                      'libmount1=2.38.1-5+deb12u4','libsmartcols1=2.38.1-5+deb12u4',
                      'libuuid1=2.38.1-5+deb12u4','mount=2.38.1-5+deb12u4',
                      'util-linux=2.38.1-5+deb12u4','util-linux-extra=2.38.1-5+deb12u4',
                      'libc6=2.36-9+deb12u15','libc-bin=2.36-9+deb12u15',
                      'login=1:4.13.1+dfsg1-0+deb12u1','passwd=1:4.13.1+dfsg1-0+deb12u1'):
            self.assertIn(floor,block)
            self.assertIn(floor,monitor)
        self.assertIn('libfdisk1=2.38.1-5+deb12u4',block)
        self.assertIn('libc-l10n=2.36-9+deb12u15',block)
        self.assertIn('locales=2.36-9+deb12u15',block)
        self.assertIn('test "$DEBIAN_CODENAME" = bookworm',block)
        shell=block.split('    set -eu;',1)[1]
        subprocess.run(['sh','-n'],input='set -eu;'+shell,text=True,check=True)
        for floor in ('dbus=1.14.10-1~deb12u2','libdbus-1-3=1.14.10-1~deb12u2',
                      'libtiff6=4.5.0-6+deb12u5','nscd=2.36-9+deb12u15',
                      'python3-oauthlib=3.2.2-1+deb12u1'):
            self.assertIn(floor,monitor)
        self.assertIn('bookworm-updates main',monitor)
        self.assertIn('APT::Update::Error-Mode=any',monitor)

    def test_slskd_keeps_update_install_and_cleanup_in_one_layer(self):
        recipe=(PATCHES/'Dockerfile.slskd').read_text()
        block=recipe.split('RUN set -eu;',1)[1].split('\n\nHEALTHCHECK',1)[0]
        block='set -eu;'+block
        subprocess.run(['sh','-n'],input=block,text=True,check=True)
        self.assertIn('test "$ID" = ubuntu; test "$VERSION_CODENAME" = noble;',block)
        self.assertIn('export DEBIAN_FRONTEND=noninteractive',block)
        self.assertIn('apt-get "$@" update',block)
        self.assertIn('apt-get "$@" install -y --only-upgrade --no-remove --no-install-recommends',block)
        self.assertIn('trap ',block)
        self.assertIn('rm -rf /var/lib/apt/lists/* /tmp/jobbi-slskd.list',block)

    def test_alpine_build_ignores_runtime_only_tmpdir(self):
        script=(PATCHES/'alpine-patch.sh').read_text()
        # Exercise exact workspace setup and cleanup with a missing inherited TMPDIR.
        match=re.search(r'^export TMPDIR=/tmp\nwork=.*\ntrap .* EXIT$',script,re.M)
        self.assertIsNotNone(match)
        with tempfile.TemporaryDirectory() as root:
            missing=str(Path(root)/'runtime-only'/'missing')
            result=subprocess.check_output(
                ['sh','-eu','-c',match.group(0)+'\n test -d "$work"\n printf "%s\\n" "$work"'],
                text=True,env={**os.environ,'TMPDIR':missing}).strip()
            self.assertTrue(result.startswith('/tmp/jobbi-patch.'))
            self.assertFalse(Path(result).exists())
            self.assertFalse(Path(missing).exists())
    def test_local_health_checks_and_slskd_default_user(self):
        for path,endpoint in ((ROOT/'deploy/dashboard/Dockerfile','127.0.0.1:8080/healthz'),(PATCHES/'Dockerfile.invidious','127.0.0.1:3000/'),(ROOT/'quote/Dockerfile','127.0.0.1:8080/')):
            source=path.read_text()
            self.assertIn('HEALTHCHECK',source)
            self.assertIn(endpoint,source)
        self.assertRegex((PATCHES/'Dockerfile.slskd').read_text(),r'USER 1000:1000\s*$')
    def test_dashboard_runtime_security_floors(self):
        recipe=(ROOT/'deploy/dashboard/Dockerfile').read_text()
        self.assertRegex(recipe,r'^FROM python:3\.13-alpine@sha256:[0-9a-f]{64}\n')
        block=recipe.split('RUN set -eu;',1)[1].split('\nRUN python -m pip',1)[0]
        for spec in ('libcrypto3>=3.5.9-r2','libssl3>=3.5.9-r2','zlib>=1.4-r0','busybox>=1.37.0-r32','busybox-binsh>=1.37.0-r32','ssl_client>=1.37.0-r32'):
            self.assertIn(spec,block)
        self.assertIn('apk info -e "$pkg"',block)
        self.assertIn('apk version -t "$actual" "$floor"',block)
        self.assertIn('ssl.CERT_REQUIRED',block)
        self.assertIn('zlib.decompress(zlib.compress(data))',block)
        self.assertNotIn('--allow-untrusted',block)
        self.assertIn('USER 65534:65534\n',recipe)
        self.assertIn('127.0.0.1:8080/healthz',recipe)
        subprocess.run(['sh','-n'],input='set -eu;'+block,text=True,check=True)
    def test_storage_agent_runtime_security_floors(self):
        recipe=(ROOT/'deploy/storage-agent/Dockerfile').read_text()
        self.assertRegex(recipe,r'^FROM node:22-alpine@sha256:[0-9a-f]{64}\n')
        block=recipe.split('RUN set -eu;',1)[1].split('\nRUN rm -rf',1)[0]
        for spec in ('libcrypto3>=3.5.9-r2','libssl3>=3.5.9-r2','zlib>=1.4-r0','busybox>=1.37.0-r32','busybox-binsh>=1.37.0-r32','ssl_client>=1.37.0-r32'):
            self.assertIn(spec,block)
        self.assertIn('apk info -e "$pkg"',block)
        self.assertIn('apk version -t "$actual" "$floor"',block)
        self.assertNotIn('--allow-untrusted',block)
        subprocess.run(['sh','-n'],input='set -eu;'+block,text=True,check=True)
        self.assertIn('fs.statSync(file).size',recipe)
        self.assertIn("s.status!=='ready'",recipe)
        self.assertIn('HEALTHCHECK',recipe)
        compose=(ROOT/'deploy/compose.yaml').read_text()
        service=compose.split('\n  jobbi-storage-agent:\n',1)[1].split('\n  prowlarr:\n',1)[0]
        for setting in ('network_mode: none','read_only: true','cap_drop: [ALL]','security_opt: [no-new-privileges:true]','/data/music:/music:ro','jobbi-stats:/stats:rw'):
            self.assertIn(setting,service)
    def test_streamhub_backend_runtime_security_floors(self):
        compose=(ROOT/'deploy/compose.yaml').read_text()
        block=compose.split('\n  backend:\n',1)[1].split('\n  frontend:\n',1)[0]
        self.assertIn('context: '+chr(36)+'{INSTANCE_DIR}/sources/movies/backend',block)
        self.assertRegex(block,r'FROM node:22-alpine@sha256:[0-9a-f]{64}')
        for spec in ('libcrypto3>=3.5.9-r2','libssl3>=3.5.9-r2','zlib>=1.4-r0','busybox>=1.37.0-r32','busybox-binsh>=1.37.0-r32','ssl_client>=1.37.0-r32'):
            self.assertIn(spec,block)
        self.assertIn('apk del .jobbi-build-deps',block)
        self.assertIn('ffmpeg -version',block)
        self.assertIn("db.prepare('SELECT 1 AS n')",block)
        self.assertIn("require('node:tls').createSecureContext()",block)
        self.assertIn('DB_PATH: /app/data/streamhub.db',block)
        self.assertNotIn('--allow-untrusted',block)
        # Compose must preserve shell and awk dollars in the inline Dockerfile.
        inline=block.split('dockerfile_inline: |\n',1)[1].split('\n    restart:',1)[0]
        self.assertNotRegex(inline,r'(?<!\$)\$(?!\$)')
        for command in re.findall(r'(?ms)^        RUN set -eu;.*?(?=^        (?:RUN|COPY|EXPOSE|CMD|#)|\Z)',inline):
            shell=command.removeprefix('        RUN ').replace('$$','$')
            subprocess.run(['sh','-n'],input=shell,text=True,check=True)
    def test_explicit_vendor_health_probes_and_postgres_user(self):
        compose=(ROOT/'deploy/compose.yaml').read_text()
        recipe=(PATCHES/'Dockerfile.alpine').read_text()
        self.assertIn('HEALTHCHECK --interval=',recipe)
        init=(PATCHES/'Dockerfile.alpine-init').read_text()
        self.assertIn('valkey-cli -h 127.0.0.1 ping',init)
        for name,mode in (('navidrome','navidrome'),('prowlarr','prowlarr'),('torrserver','torrserver'),('immich-redis','valkey'),('pihole','pihole')):
            block=re.search(r'^  '+name+r':\n((?:    [^\n]*\n)+)',compose,re.M).group(1)
            self.assertIn("HEALTH_MODE: '"+mode+"'",block)
        deb=(PATCHES/'Dockerfile.debian').read_text()
        for path in ('127.0.0.1:3003/ping','127.0.0.1:2283/api/server/ping','127.0.0.1/status.php'):
            self.assertIn(path,deb)
        postgres=(PATCHES/'Dockerfile.postgres').read_text()
        self.assertEqual(postgres.count('\nUSER postgres\n'),2)
        self.assertTrue(postgres.endswith('USER postgres\n'))
    def test_vendor_runtime_privilege_contract(self):
        compose=(ROOT/'deploy/compose.yaml').read_text()
        self.assertTrue((PATCHES/'Dockerfile.alpine').read_text().endswith('USER 1000:1000\n'))
        self.assertIn('USER root', (PATCHES/'Dockerfile.alpine-init').read_text())
        for service in ('navidrome','prowlarr','immich-server','uptime-kuma'):
            block=re.search(r'^  '+service+r':\n((?:    [^\n]*\n)+)',compose,re.M).group(1)
            self.assertIn('user: "'+chr(36)+'{OWNER_UID}:'+chr(36)+'{OWNER_GID}"',block)
        for service in ('torrserver','immich-redis','pihole','vaultwarden'):
            block=re.search(r'^  '+service+r':\n((?:    [^\n]*\n)+)',compose,re.M).group(1)
            self.assertIn('dockerfile: Dockerfile.alpine-init',block)
        deb=(PATCHES/'Dockerfile.debian').read_text()
        self.assertEqual(deb.count('\nUSER 1000:1000\n'),2)
        self.assertIn('\nUSER root\n',deb.split('FROM patched AS application',1)[1])
        self.assertTrue((ROOT/'deploy/uptime-kuma/Dockerfile').read_text().endswith('USER node\n'))
    def test_storage_agent_nonroot_and_exact_cache_initializer(self):
        recipe=(ROOT/'deploy/storage-agent/Dockerfile').read_text()
        self.assertTrue(recipe.endswith('USER 1000:1000\n'))
        compose=(ROOT/'deploy/compose.yaml').read_text()
        block=compose.split('\n  jobbi-storage-agent:\n',1)[1].split('\n  prowlarr:\n',1)[0]
        self.assertIn('user: "'+chr(36)+'{OWNER_UID}:'+chr(36)+'{OWNER_GID}"',block)
        self.assertIn('network_mode: none',block)
        self.assertIn('cap_drop: [ALL]',block)
        self.assertIn(':/music:ro',block)
        self.assertIn('jobbi-stats:/stats:rw',block)
        helper=(ROOT/'scripts/music_stats_storage.py').read_text()
        self.assertIn("com.docker.compose.volume')!='jobbi-stats'",helper)
        self.assertIn('rm -f /stats/storage.json /stats/storage.json.tmp',helper)
        self.assertNotIn('chown -R',helper)
        for filename in ('install.py','stage-upgrade.py'):
            self.assertIn('initialize_music_stats(', (ROOT/'scripts'/filename).read_text())
    def test_third_party_os_package_floors(self):
        compose=(ROOT/'deploy/compose.yaml').read_text()
        for name,floors in {
            'prowlarr':('libcrypto3=3.5.9-r2','busybox=1.37.0-r32'),
            'navidrome':('libxml2=2.13.9-r2','libpng=1.6.59-r0','busybox=1.37.0-r21'),
            'torrserver':('busybox=1.36.1-r21',),
            'immich-redis':('openssl=3.5.9-r2',),
            'pihole':('libexpat=2.11.0-r0',),
            'vaultwarden':('zlib=1.4-r0','busybox=1.37.0-r32'),
            'immich-db':('libc6=2.36-9+deb12u14','libxml2=2.9.14+dfsg-1.3~deb12u6')
        }.items():
            block=re.search(r'^  '+name+r':\n((?:    [^\n]*\n)+)',compose,re.M).group(1)
            for floor in floors:self.assertIn(floor,block)
        for filename in ('Dockerfile.postgres','Dockerfile.invidious'):
            self.assertIn('busybox=1.37.0-r32',(PATCHES/filename).read_text())
        slskd=(PATCHES/'Dockerfile.slskd').read_text().split('RUN set -eu;',1)[1].split('\n\nHEALTHCHECK',1)[0]
        self.assertIn('libc6=2.39-0ubuntu8.12',slskd)
        self.assertIn('--only-upgrade --no-remove',slskd)
        subprocess.run(['sh','-n'],input='set -eu;'+slskd,text=True,check=True)
    def test_postgres_gosu_patched_toolchain(self):
        recipe=(PATCHES/'Dockerfile.postgres').read_text()
        self.assertIn('FROM golang:1.27.5-alpine@sha256:5f45016684b61f62471a0fb44e9f5db16a4583df2cd2897c8e601123415c124d AS build',recipe)
        self.assertIn('test "$(go version -m /out/gosu | head -n 1 | awk \'{print $2}\')" = go1.27.5',recipe)
        self.assertIn('RUN --network=none go build -mod=readonly',recipe)
        self.assertIn('COPY --from=build --chmod=0755 /out/gosu /usr/local/bin/gosu',recipe)
        self.assertIn('gosu postgres postgres --version',recipe)
        self.assertIn('ARG BASE_IMAGE=postgres:17-alpine@sha256:f9cf3e1f0066f0eb0c48707d864f0ac5941e9ff454a072077d97a4d278d07d73',recipe)
        self.assertEqual(recipe.count('\nUSER postgres\n'),2)
    def test_upstream_security_release_pins(self):
        compose=(ROOT/'deploy/compose.yaml').read_text()
        self.assertIn('navidrome/navidrome:0.65.0@sha256:9e53a54af883627d7c4ca54a7a11c804e4b89844544eb715656fa93badce0ce4',compose)
        kuma=(ROOT/'deploy/uptime-kuma/Dockerfile').read_text()
        self.assertIn('louislam/uptime-kuma:2.5.13@sha256:d4cc60d8f4f2b103425ae4206ddbb2f2cc8f01b3280c7b9f9b4f1a5dc9eb279e',kuma)
        self.assertIn('golang:1.27.5-alpine@sha256:5f45016684b61f62471a0fb44e9f5db16a4583df2cd2897c8e601123415c124d',kuma)
        self.assertIn('= go1.27.5',kuma)
        script=(ROOT/'deploy/uptime-kuma/patch-npm.cjs').read_text()
        self.assertIn('semver.gte(old.version, row.to)',script)
        self.assertIn('semver.major(old.version) === semver.major(row.to)',script)
        self.assertIn("check(old.version === row.from",script)
        self.assertIn('Missing compatible upstream dependency',script)
    def test_immich_critical_upload_security_release_pins(self):
        compose=(ROOT/'deploy/compose.yaml').read_text()
        # v3.4.3 fixes the upstream critical upload vulnerability.
        self.assertIn('ghcr.io/immich-app/immich-server:v3.4.3@sha256:28d427a66d98fd2812211fb596639eab213d3450472b458601cf8de8d2e81440',compose)
        self.assertIn('ghcr.io/immich-app/immich-machine-learning:v3.4.3@sha256:a8a8c972335745250e80b45d4bbaa5f011c3d66f17729f4ecb0ce9147d07525d',compose)

    def test_immich_exact_npm_patch_plan(self):
        plan=json.loads((PATCHES/'immich-npm-security.json').read_text())
        self.assertEqual(len(plan['packages']),10)
        for row in plan['packages']:
            self.assertEqual(row['from'].split('.')[0],row['to'].split('.')[0])
            self.assertRegex(row['integrity'],r'^sha512-[A-Za-z0-9+/]+=*$')
            self.assertRegex(row['source'],r'/blob/[a-f0-9]{40}/')
            self.assertTrue(row['path'].endswith('/'+row['name']))
        recipe=(PATCHES/'Dockerfile.debian').read_text()
        self.assertIn('node /tmp/jobbi-immich-npm.cjs',recipe.split('FROM patched AS immich_server')[1].split('FROM patched AS application')[0])
    def test_npm_artifacts_match_networkless_patch_stage(self):
        for root, dockerfile, manifest in (
            (PATCHES, 'Dockerfile.debian', 'immich-npm-security.json'),
            (ROOT/'deploy/uptime-kuma', 'Dockerfile', 'npm-security-patches.json'),
        ):
            recipe = (root/dockerfile).read_text()
            self.assertIn('RUN --network=none --mount=type=bind,from=npm_archives', recipe)
            for row in json.loads((root/manifest).read_text())['packages']:
                digest = row['sha256']
                self.assertRegex(digest, r'^[a-f0-9]{64}$')
                self.assertIn(f"ADD --checksum=sha256:{digest} {row['url']} /archives/{digest}.tgz", recipe)

    def test_every_candidate_has_pinned_base_and_package_floors(self):
        compose=(ROOT/'deploy/compose.yaml').read_text()
        services=('prowlarr','navidrome','immich-redis','pihole','immich-db','immich-server','immich-machine-learning','nextcloud')
        for service in services:
            block=re.search(r'^  '+service+r':\n((?:    [^\n]*\n)+)',compose,re.M).group(1)
            self.assertIn('context: ./security-patches',block)
            self.assertRegex(block,r"BASE_IMAGE: '[^']+@sha256:[0-9a-f]{64}'")
            self.assertRegex(block,r"PACKAGE_FLOORS: '[^']+=[^']+'")
    def test_exact_release_scan_drives_additional_signed_package_floors(self):
        compose=(ROOT/'deploy/compose.yaml').read_text()
        for service,floors in {
            'nextcloud':('apache2=2.4.72-1~deb13u1','libssl3t64=3.5.10-1~deb13u1','libc6=2.41-12+deb13u6'),
            'immich-server':('libssl3t64=3.5.10-1~deb13u1','libopenexr-3-1-30=3.2.12-1~deb13u2'),
            'immich-machine-learning':('openssl=3.5.10-1~deb13u1',),
            'navidrome':('sqlite=3.49.2-r2','dbus-libs=1.16.6-r0'),
            'prowlarr':('sqlite-libs=3.54.1-r1','krb5-libs=1.22.4-r0'),
            'pihole':('krb5-libs=1.22.4-r0',)
        }.items():
            block=re.search(r'^  '+service+r':\n((?:    [^\n]*\n)+)',compose,re.M).group(1)
            for floor in floors:self.assertIn(floor,block)
        self.assertIn('sqlite-libs>=3.54.1-r1',(ROOT/'deploy/dashboard/Dockerfile').read_text())
        self.assertIn('krb5-libs=1.22.4-r0',(PATCHES/'Dockerfile.postgres').read_text())

if __name__=='__main__':unittest.main()
