import unittest
from pathlib import Path
from unittest.mock import patch
import vault_accounts


class Tests(unittest.TestCase):
    def test_disabled_admin_never_contacts_vault(self):
        settings={'COMPOSE_PROFILES':'passwords','BIND_IP':'127.0.0.1','VAULT_ADMIN_TOKEN':''}
        with patch.object(vault_accounts,'env',return_value=settings),patch('owner_management.call') as command:
            with self.assertRaises(ValueError):vault_accounts.operate(Path('/fixture'),{'app':'passwords','action':'list'})
            command.assert_not_called()

    def test_native_keys_and_user_data_cannot_be_reset_or_removed(self):
        settings={'COMPOSE_PROFILES':'passwords','BIND_IP':'127.0.0.1','VAULT_ADMIN_TOKEN':'fixture','VAULT_PORT':'18087'}
        with patch.object(vault_accounts,'env',return_value=settings),patch('owner_management.call') as command:
            for action in ('delete','reset-password','remove-2fa'):
                with self.assertRaises(ValueError):vault_accounts.operate(Path('/fixture'),{'app':'passwords','action':action,'consent':True})
            command.assert_not_called()

    def test_loopback_binding_checked_before_credentials(self):
        settings={'COMPOSE_PROFILES':'passwords','BIND_IP':'127.0.0.1','VAULT_ADMIN_TOKEN':'fixture','VAULT_PORT':'18087'}
        with patch.object(vault_accounts,'env',return_value=settings),patch('owner_management.call',return_value='0.0.0.0:18087'),patch('http.client.HTTPConnection') as connection:
            with self.assertRaises(ValueError):vault_accounts.operate(Path('/fixture'),{'app':'passwords','action':'list'})
            connection.assert_not_called()
