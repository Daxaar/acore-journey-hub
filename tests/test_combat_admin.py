"""Remembered access expiry, persistence and revocation with synthetic keys."""
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from combat_admin import CombatAdminSessions, LIFETIME


class CombatAdminTests(unittest.TestCase):
    def test_fixed_expiry_persistence_independent_sessions_and_rotation(self):
        with TemporaryDirectory() as temp:
            path = Path(temp)/'sessions.sqlite3'
            keyfile = Path(temp)/'key'
            key = 'synthetic-test-key-1234567890'
            keyfile.write_text(key)
            with patch.dict(os.environ, {'JOURNEY_HUB_GUILD_TAX_ADMIN_KEY_FILE':str(keyfile)}), patch('combat_admin.time.time', return_value=1000) as clock:
                a = CombatAdminSessions(path, 8765)
                self.assertIsNone(a.issue('wrong'))
                self.assertFalse(path.exists())
                first, second = a.issue(key), a.issue(key)
                self.assertNotEqual(first, second)
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                self.assertNotIn(first.encode(), path.read_bytes())
                self.assertNotIn(key.encode(), path.read_bytes())
                b = CombatAdminSessions(path, 8765)
                self.assertTrue(b.authorized(first))
                self.assertTrue(b.authorized(second))
                self.assertEqual(b.cookie_token(a.cookie_header(first).split(';')[0]), first)
                self.assertIsNone(CombatAdminSessions(path,8767).cookie_token(a.cookie_header(first).split(';')[0]))
                clock.return_value = 1000 + LIFETIME - 1
                self.assertTrue(b.authorized(first))
                b.revoke(second)
                self.assertFalse(a.authorized(second))
                self.assertTrue(a.authorized(first))
                clock.return_value += 1
                self.assertFalse(b.authorized(first))
                new = b.issue(key)
                self.assertTrue(a.authorized(new))
                keyfile.write_text('replacement-test-key-1234567890')
                self.assertFalse(a.authorized(new))
                keyfile.unlink()
                self.assertFalse(a.authorized(new))
