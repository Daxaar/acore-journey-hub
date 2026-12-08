import tempfile
import unittest
from pathlib import Path
import stat
from unittest.mock import patch
from market_worker import publishing_options, DEFAULT_ITEMS
from market_policy import replace_file, generate

class MarketRealmPolicyTests(unittest.TestCase):
    def test_defaults_keep_existing_scope_and_private_permissions(self):
        self.assertEqual(publishing_options({'pilot':False}),(None,0o600))
        self.assertEqual(publishing_options({}),(set(DEFAULT_ITEMS),0o600))
    def test_catalogue_mode_and_pilot_intersection(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'catalogue';item=next(iter(DEFAULT_ITEMS));p.write_text(f'{item},999999')
            self.assertEqual(publishing_options({'pilot':False,'catalogue':str(p),'price_file_mode':'0644'}),({item,999999},0o644))
            self.assertEqual(publishing_options({'catalogue':str(p)}),(set(DEFAULT_ITEMS)&{item,999999},0o600))
    def test_invalid_catalogue_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'catalogue'
            for text in ('','1','2,abc','2,0','2,4294967296'):
                p.write_text(text)
                with self.assertRaises(ValueError):publishing_options({'pilot':False,'catalogue':str(p)})
            with self.assertRaises(ValueError):publishing_options({'catalogue':'relative'})
            with self.assertRaises(ValueError):publishing_options({'price_file_mode':'0666'})
            p.write_text('4294967295')
            with self.assertRaises(ValueError):publishing_options({'catalogue':str(p)})
    def test_atomic_price_file_mode_and_other_files_private(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'prices.csv';s=Path(tmp)/'status.json'
            replace_file(p,b'2,5\n',0o644);replace_file(s,b'{}')
            self.assertEqual(stat.S_IMODE(p.stat().st_mode),0o644)
            self.assertEqual(stat.S_IMODE(s.stat().st_mode),0o600)
            replace_file(p,b'2,6\n')
            self.assertEqual(stat.S_IMODE(p.stat().st_mode),0o600)
            self.assertEqual(p.read_bytes(),b'2,6\n')
    def test_invalid_mode_rejected_before_io(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):generate('live',Path(tmp)/'missing',price_file_mode=0o666)
            self.assertFalse((Path(tmp)/'missing').exists())
