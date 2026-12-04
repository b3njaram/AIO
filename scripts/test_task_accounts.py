import sys
import unittest
from pathlib import Path
from unittest.mock import patch
import task_accounts as tasks


class TaskAccountTests(unittest.TestCase):
    def test_password_through_terminal_not_arguments(self):
        fixture = """import getpass
for message in ['Enter Password: ', 'Confirm Password: ']:
    assert getpass.getpass(message, stream=__import__('sys').stdout) == 'private fixture'
"""
        tasks.prompt_password([sys.executable, '-c', fixture], 'private fixture')

    def test_list_and_protect_owner_before_status_change(self):
        table = ('│ ID │ USERNAME │ EMAIL │ STATUS │ ISSUER │ SUBJECT │ CREATED │ UPDATED │\n'
                 '│ 1 │ first │ first@example.invalid │ Active │ local │ │ T │ T │\n'
                 '│ 2 │ member │ member@example.invalid │ Active │ local │ │ T │ T │')
        with patch('owner_management.call',return_value=table) as operation, patch.object(tasks,'env',return_value={'COMPOSE_PROFILES':'tasks','BIND_IP':'127.0.0.1'}):
            root=Path('/fixture')
            listed=tasks.operate(root,{'app':'tasks','action':'list'})['users']
            self.assertEqual([u['managed'] for u in listed],[False,True])
            req={'app':'tasks','action':'disable','consent':True,'username':'first','id':1}
            with self.assertRaises(ValueError):tasks.operate(root,req)
            tasks.operate(root,{**req,'username':'member','id':2})
            self.assertEqual(operation.call_args.args[1][-3:],['change-status','--disable','2'])
