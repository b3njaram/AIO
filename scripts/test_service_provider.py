import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import service_provider as provider
from service_disabled import read, write, PROVIDERS

class ProviderTests(unittest.TestCase):
    def test_explicit_consent_and_fixed_actions(self):
        with patch.object(provider,'env') as env:
            for q in ({'group':'soulseek','action':'install-service','consent':False},
                      {'group':'invidious','action':'install-service','consent':True,'url':'https://public.example'},
                      {'group':'invalid','action':'install-service','consent':True}):
                with self.assertRaises(ValueError):provider.handle(Path('/unused'),q)
            env.assert_not_called()
    def test_groups_and_private_pending_are_independent(self):
        with tempfile.TemporaryDirectory() as root:
            i=Path(root)
            self.assertFalse(PROVIDERS['soulseek']&PROVIDERS['invidious'])
            write(i,{'soulseek'});self.assertEqual(read(i),{'soulseek'})
            provider.write(i,'invidious','review')
            self.assertEqual(provider.state(i),{'group':'invidious','phase':'review'})
            self.assertEqual((i/provider.PENDING).stat().st_mode&0o777,0o600)
    def test_public_or_recovery_bindings_are_rejected(self):
        e={'BIND_IP':'0.0.0.0','OWNER_UID':'1000','COMPOSE_PROFILES':'music'}
        self.assertFalse(provider.eligible(Path('/unused'),e,{'apps':[]}))
