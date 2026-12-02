"""Verify AIO's StreamHub frontend security recipe without changing the source app."""
import re
import subprocess
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

class FrontendSecurityTests(unittest.TestCase):
    def test_runtime_floors_and_streaming_contract(self):
        compose=(ROOT/'deploy/compose.yaml').read_text()
        service=compose.split('\n  frontend:\n',1)[1].split('\n  immich-server:\n',1)[0]
        inline=service.split('dockerfile_inline: |\n',1)[1].split('\n    restart:',1)[0]
        self.assertRegex(inline,r'FROM nginx:alpine@sha256:[0-9a-f]{64}')
        for floor in ('libxml2>=2.13.9-r5','libexpat>=2.11.0-r0','libcrypto3>=3.5.9-r2','libssl3>=3.5.9-r2','busybox>=1.37.0-r32','busybox-binsh>=1.37.0-r32','ssl_client>=1.37.0-r32'):
            self.assertIn(floor,inline)
        self.assertNotIn('--allow-untrusted',inline)
        self.assertNotRegex(inline,r'(?<!\$)\$(?!\$)')
        shell=inline.split('RUN set -eu;',1)[1].split('\n        COPY --from=build',1)[0]
        subprocess.run(['sh','-n'],input='set -eu;'+shell.replace('$$','$'),text=True,check=True)
        self.assertIn('apk version -t "$$actual" "$$floor"',inline)
        self.assertIn('apk info -e "$$pkg"',inline)
        self.assertIn('--with-http_auth_request_module',inline)
        self.assertIn('RUN npm run build',inline)
        self.assertIn('COPY --from=build /app/dist /usr/share/nginx/html',inline)
        self.assertIn('COPY nginx.conf /etc/nginx/conf.d/default.conf',inline)
        self.assertIn('test -s /usr/share/nginx/html/index.html',inline)
        self.assertIn('depends_on: [backend]',service)

if __name__=='__main__':
    unittest.main()
