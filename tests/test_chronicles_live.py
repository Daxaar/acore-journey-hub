import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import chronicles_management as management


class LiveApply(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.status = self.folder / 'status'
        self.status.write_text('7 0 ready 0 0')
        self.payload = {'action': 'apply', 'pending': [52]}
        self.data = {'canPublish': True, 'requests': [{'id': 52, 'status': 'pending'}]}

    def apply(self, realm=2):
        with patch.object(management, 'realm_id', return_value=realm), \
             patch.object(management, 'read_catalogue', return_value=self.data):
            return management.apply_live(self.payload, self.folder)

    def test_receipt(self):
        def acknowledge(_):
            boot, token, _, last, count = (self.folder / 'request').read_text().split()
            self.assertEqual((boot, last, count), ('7', '52', '1'))
            self.status.write_text(f'7 {token} applied 1 0')
        with patch('time.sleep', acknowledge):
            self.assertEqual(self.apply()['applied'], 1)

    def test_wrong_realm_stale_queue_and_busy(self):
        with self.assertRaises(ValueError):
            self.apply(3)
        self.payload['pending'] = []
        with self.assertRaises(ValueError):
            self.apply()
        self.payload['pending'] = [52]
        existing = self.folder / 'request'
        existing.write_text('other')
        with self.assertRaises(ValueError):
            self.apply()
        self.assertEqual(existing.read_text(), 'other')

    def test_expired_world(self):
        os.utime(self.status, (1, 1))
        with self.assertRaises(ValueError):
            self.apply()
