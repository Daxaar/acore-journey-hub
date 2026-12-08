import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from realm_capabilities import RealmCapabilities
from mysql_access import DatabaseError

class CapabilityTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
    def provider(self, tables, combat=False, live=True, calls=None):
        def reader(sql):
            if calls is not None:calls.append(sql)
            if tables is None:raise DatabaseError('fixture')
            return [{'table':t} for t in tables]
        return RealmCapabilities(self.root,SimpleNamespace(directory=self.root if live else None),
                                 SimpleNamespace(),SimpleNamespace(enabled=combat),reader)
    def test_modules_and_cached_schema(self):
        calls=[]
        p=self.provider({'transaction_journal','guild_tax_attempt','guild_tax_deposit'},True,calls=calls)
        self.assertTrue(all(v['visible'] for v in p.get()['features'].values()))
        self.assertTrue(all(v['visible'] for v in p.get()['features'].values()))
        self.assertEqual(len(calls),1);self.assertIn('READ ONLY',calls[0])
    def test_a3_missing_modules(self):
        x=self.provider({'transaction_journal'}).get()['features']
        self.assertTrue(x['transactions']['visible']);self.assertTrue(x['live-world']['visible'])
        self.assertFalse(x['guild-tax']['visible']);self.assertFalse(x['combat-dashboard']['visible'])
    def test_db_offline_retains_explicit_config_but_not_unconfigured(self):
        (self.root/'transaction-journal.json').write_text('{}')
        x=self.provider(None).get()['features']
        self.assertEqual(x['transactions']['state'],'unavailable')
        self.assertTrue(x['transactions']['visible']);self.assertFalse(x['guild-tax']['visible'])
    def test_inaccessible_exporter_is_unavailable_not_server_error(self):
        p=self.provider(set())
        with patch('realm_capabilities.Path.is_dir',side_effect=PermissionError):
            self.assertEqual(p.get()['features']['live-world']['state'],'unavailable')
    def test_policy_does_not_invent_support(self):
        (self.root/'realm-capabilities.json').write_text(json.dumps({'live-world':False,'guild-tax':True}))
        x=self.provider(set()).get()['features']
        self.assertFalse(x['live-world']['visible']);self.assertEqual(x['live-world']['state'],'hidden')
        self.assertFalse(x['guild-tax']['visible'])
