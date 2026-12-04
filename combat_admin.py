"""Realm-local, revocable seven-day Combat Dashboard LAN sessions."""
from contextlib import closing
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time

from guild_tax_config import admin_key_bytes

LIFETIME = 7 * 24 * 60 * 60
TOKEN = re.compile(r'[A-Za-z0-9_-]{43}')


class CombatAdminSessions:
    def __init__(self, path, port):
        self.path = Path(path)
        # Cookies are not scoped by port; use a distinct name for each Hub.
        self.cookie_name = f'journey_combat_admin_{port}'

    def cookie_token(self, header):
        try:
            cookie = SimpleCookie(header or '').get(self.cookie_name)
        except CookieError:
            return None
        return cookie.value if cookie and TOKEN.fullmatch(cookie.value) else None

    def cookie_header(self, token=None):
        return (f'{self.cookie_name}={token or ""}; Path=/api/combat-dashboard/; '
                f'Max-Age={LIFETIME if token else 0}; HttpOnly; SameSite=Strict')

    @staticmethod
    def digest(key, token):
        return hmac.new(key, token.encode('ascii'), hashlib.sha256).hexdigest()

    def connect(self):
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
        except FileExistsError:
            pass
        db = sqlite3.connect(self.path, timeout=5)
        db.execute('CREATE TABLE IF NOT EXISTS sessions (digest TEXT PRIMARY KEY, expires INTEGER NOT NULL)')
        return db

    def issue(self, entered, previous=None):
        key = admin_key_bytes()
        if not key or not isinstance(entered, str) or not hmac.compare_digest(entered.encode(), key):
            return None
        token = secrets.token_urlsafe(32)
        now = int(time.time())
        with closing(self.connect()) as db, db:
            db.execute('DELETE FROM sessions WHERE expires <= ?', (now,))
            if previous:
                db.execute('DELETE FROM sessions WHERE digest=?', (self.digest(key, previous),))
            db.execute('INSERT INTO sessions VALUES (?,?)', (self.digest(key, token), now + LIFETIME))
        return token

    def authorized(self, token):
        key = admin_key_bytes() if token else None
        if not key or not self.path.is_file():
            return False
        with closing(self.connect()) as db:
            row = db.execute('SELECT expires FROM sessions WHERE digest=?', (self.digest(key, token),)).fetchone()
        return bool(row and row[0] > int(time.time()))

    def revoke(self, token):
        key = admin_key_bytes() if token else None
        if not key or not self.path.is_file():
            return
        with closing(self.connect()) as db, db:
            db.execute('DELETE FROM sessions WHERE digest=?', (self.digest(key, token),))
