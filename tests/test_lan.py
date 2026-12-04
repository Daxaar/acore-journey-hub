"""LAN host allowlist keeps existing HTTP boundaries intact."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
import threading
import unittest
from http.server import ThreadingHTTPServer
from urllib.request import Request, urlopen
from urllib.error import HTTPError
import dashboard
from combat_admin import CombatAdminSessions, LIFETIME


class LanHttpTests(unittest.TestCase):
    def test_explicit_lan_host_get_post_and_rejection_boundaries(self):
        server=ThreadingHTTPServer(('127.0.0.1',0),dashboard.handler(fixture_cache(reader=lambda names:[]),0))
        port=server.server_port
        server.RequestHandlerClass=dashboard.handler(fixture_cache(reader=lambda names:[]),port,
                                                   allowed_hosts=['198.51.100.10'])
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        base=f'http://127.0.0.1:{port}';host=f'198.51.100.10:{port}'
        try:
            with urlopen(Request(base+'/api/session',headers={'Host':host,'Origin':'http://'+host})) as response:
                session=json.load(response)
            req=Request(base+'/api/groups',data=json.dumps({'action':'select','id':'band'}).encode(),
                        headers={'Host':host,'Origin':'http://'+host,'Content-Type':'application/json',
                                 'X-Dashboard-Token':session['token']})
            with urlopen(req) as response:self.assertTrue(json.load(response)['ok'])
            for headers in [{'Host':f'198.51.100.11:{port}'}, {'Host':host,'Origin':'http://attacker.example'},
                            {'Host':host,'Sec-Fetch-Site':'cross-site'}, {'Host':'attacker.example'}]:
                with self.subTest(headers=headers),self.assertRaises(HTTPError) as exc:
                    urlopen(Request(base+'/api/session',headers=headers))
                self.assertEqual(exc.exception.code,403)
            req=Request(base+'/api/groups',data=b'{}',headers={'Host':host,'Content-Type':'application/json'})
            with self.assertRaises(HTTPError) as exc:urlopen(req)
            self.assertEqual(exc.exception.code,403)
        finally:
            server.shutdown();server.server_close();thread.join()

    def test_combat_reads_and_key_protected_lan_writes(self):
        combat = Mock()
        combat.read.side_effect = lambda route: {'enabled': True, 'error': None} if route == 'status' else {'characters': [{'guid': 123, 'name': 'Fixture', 'group': 'solo'}], 'ready': True}
        combat.write.return_value = {'ok': True}
        cache = fixture_cache(reader=lambda names: [])
        with (TemporaryDirectory() as temp, patch('dashboard.CombatDashboard', return_value=combat),
              patch('dashboard.CombatAdminSessions', side_effect=lambda path, port: CombatAdminSessions(Path(temp)/'sessions.sqlite3', port))):
            keyfile = Path(temp) / 'key'
            key = 'synthetic-fixture-key-1234567890'
            keyfile.write_text(key + '\n')
            with patch.dict(os.environ, {'JOURNEY_HUB_GUILD_TAX_ADMIN_KEY_FILE': str(keyfile)}):
                server = ThreadingHTTPServer(('127.0.0.1', 0), dashboard.handler(cache, 0))
                port = server.server_port
                server.RequestHandlerClass = dashboard.handler(cache, port, allowed_hosts=['198.51.100.10'])
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                base = f'http://127.0.0.1:{port}'
                host = f'198.51.100.10:{port}'
                lan = {'Host': host, 'Origin': 'http://' + host}
                try:
                    def get(path, headers):
                        with urlopen(Request(base+path, headers=headers)) as response:
                            return json.load(response)
                    self.assertTrue(get('/api/combat-dashboard/status', lan)['requires_key'])
                    self.assertFalse(get('/api/combat-dashboard/status', {})['requires_key'])
                    self.assertEqual(get('/api/combat-dashboard/online', lan)['characters'][0]['name'], 'Fixture')
                    for route in ('latest', 'captures', 'recordings', 'classes'):
                        self.assertTrue(get('/api/combat-dashboard/'+route, lan)['ready'])
                    token = get('/api/session', lan)['token']
                    headers = {**lan, 'Content-Type': 'application/json', 'X-Dashboard-Token': token}
                    def post(route, headers, payload):
                        with urlopen(Request(base+'/api/combat-dashboard/'+route, data=json.dumps(payload).encode(), headers=headers)) as response:
                            return json.load(response)
                    for route in ('watch', 'captures', 'recordings', 'merge-captures', 'capture-management'):
                        for wrong in ({}, {'X-Combat-Admin-Key': 'incorrect'}):
                            with self.subTest(route=route, wrong=wrong), self.assertRaises(HTTPError) as exc:
                                post(route, {**headers, **wrong}, {'action': 'start'})
                            self.assertEqual(exc.exception.code, 403)
                    combat.write.assert_not_called()
                    for action in ('start', 'renew', 'stop'):
                        payload = {'action': action}
                        self.assertTrue(post('watch', {**headers, 'X-Combat-Admin-Key': key}, payload)['ok'])
                        combat.write.assert_called_with('watch', payload)
                    for route in ('captures', 'recordings', 'merge-captures', 'capture-management'):
                        payload = {'fixture': True}
                        self.assertTrue(post(route, {**headers, 'X-Combat-Admin-Key': key}, payload)['ok'])
                        combat.write.assert_called_with(route, payload)
                    with self.assertRaises(HTTPError) as exc:
                        post('watch', {**lan, 'Content-Type': 'application/json', 'X-Combat-Admin-Key': key}, {'action': 'stop'})
                    self.assertEqual(exc.exception.code, 403)
                    localhost = {'Content-Type': 'application/json', 'X-Dashboard-Token': token}
                    self.assertTrue(post('watch', localhost, {'action': 'stop'})['ok'])
                    # A correctly entered key issues an HttpOnly, host-only seven-day cookie.
                    for invalid in ('incorrect', ''):
                        with self.assertRaises(HTTPError) as exc:
                            post('unlock', headers, {'key': invalid})
                        self.assertEqual(exc.exception.code, 403)
                    request = Request(base+'/api/combat-dashboard/unlock', data=json.dumps({'key':key}).encode(), headers=headers)
                    with urlopen(request) as response:
                        self.assertTrue(json.load(response)['authorized'])
                        cookie_header = response.headers['Set-Cookie']
                    self.assertIn('Max-Age=604800', cookie_header)
                    self.assertIn('HttpOnly', cookie_header)
                    self.assertIn('SameSite=Strict', cookie_header)
                    self.assertNotIn('Domain=', cookie_header)
                    cookie = cookie_header.split(';')[0]
                    unlocked = {**headers, 'Cookie':cookie}
                    self.assertTrue(get('/api/combat-dashboard/status', {**lan,'Cookie':cookie})['authorized'])
                    self.assertFalse(get('/api/combat-dashboard/status', lan)['authorized'])
                    self.assertTrue(post('watch', unlocked, {'action':'renew'})['ok'])
                    request = Request(base+'/api/combat-dashboard/lock', data=b'{}', headers=unlocked)
                    with urlopen(request) as response:
                        self.assertFalse(json.load(response)['authorized'])
                        self.assertIn('Max-Age=0', response.headers['Set-Cookie'])
                    with self.assertRaises(HTTPError) as exc:
                        post('watch', unlocked, {'action':'renew'})
                    self.assertEqual(exc.exception.code, 403)
                    self.assertFalse(get('/api/combat-dashboard/status', {**lan,'Cookie':cookie})['authorized'])
                    keyfile.unlink()
                    with self.assertRaises(HTTPError) as exc:
                        post('watch', {**headers, 'X-Combat-Admin-Key': key}, {'action': 'stop'})
                    self.assertEqual(exc.exception.code, 403)
                finally:
                    server.shutdown(); server.server_close(); thread.join()


from test_support import fixture_cache
