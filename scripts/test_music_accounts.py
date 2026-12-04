import unittest
from pathlib import Path
from unittest.mock import patch
import music_accounts


class Tests(unittest.TestCase):
    def test_owner_blocked_and_unpublished_binding_preserves_secret(self):
        settings={'COMPOSE_PROFILES':'music','BIND_IP':'127.0.0.1','NAV_PORT':'18082','MUSIC_ADMIN':'owner'}
        with patch.object(music_accounts,'env',return_value=settings),patch('owner_management.call',return_value='0.0.0.0:18082') as call,patch('http.client.HTTPConnection') as connection:
            req={'app':'music','admin_password':'private','action':'remove','id':'valid','username':'OWNER','consent':True}
            with self.assertRaises(ValueError):music_accounts.operate(Path('/fixture'),req)
            call.assert_not_called()
            with self.assertRaises(ValueError):music_accounts.operate(Path('/fixture'),{'app':'music','admin_password':'private','action':'list'})
            connection.assert_not_called()
