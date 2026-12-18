import http.client
import json
import os
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch

import chronicles_sync as sync
import dashboard


class AccessTests(unittest.TestCase):
    def setUp(self):
        server = ThreadingHTTPServer(('127.0.0.1', 0), dashboard.handler(dashboard.SnapshotCache(), 0))
        self.server = server
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)

    def call(self, path, body=None, headers=None):
        client = http.client.HTTPConnection(*self.server.server_address, timeout=5)
        try:
            client.request('GET' if body is None else 'POST', path, body, headers or {})
            response = client.getresponse()
            return response.status, response.read()
        finally:
            client.close()

    @patch.dict(os.environ, JOURNEY_HUB_CHRONICLES_TELEMETRY='0')
    @patch.object(sync, 'signing_key', return_value=b'x'*32)
    def test_recipient(self, key):
        for realm in (2, 3):
            os.environ['JOURNEY_HUB_CHRONICLES_REALM'] = str(realm)
            self.server.RequestHandlerClass = dashboard.handler(dashboard.SnapshotCache(), self.server.server_port)
            status, html = self.call('/chronicles')
            self.assertEqual(status, 200)
            self.assertEqual(b'href="/chronicles/manage"' in html, realm == 2)
            self.assertEqual(b'A3 receives achievements from A2' in html, realm == 3)
            self.assertEqual(self.call('/chronicles/manage')[0], 200 if realm == 2 else 403)
            headers = {'Content-Type':'application/json',
                       'X-Dashboard-Token':json.loads(self.call('/api/session')[1])['token']}
            with patch('chronicles_management.submit',return_value={}) as write:
                status, _ = self.call('/api/chronicles/manage', b'{"action":"edit"}', headers)
                self.assertEqual(status, 200 if realm == 2 else 403)
                self.assertEqual(write.called, realm == 2)
        target = dict(realm=3, requests=[], definitions=[], canPublish=True)
        with patch('chronicles_management.read_catalogue', return_value=target.copy()):
            data = json.loads(self.call('/api/chronicles/manage')[1])
            self.assertFalse(data['canPublish'])
            self.assertTrue(data['canReceiveSync'])
        payload = dict(target=sync.catalogue_version(target), actions=[dict(action='restore', definition_id=1)])
        with patch.object(sync, 'read_catalogue', return_value=target), patch.object(sync, 'submit',return_value={}) as write:
            self.assertEqual(self.call(sync.PATH, json.dumps(payload), headers)[0],403)
            headers['X-Chronicles-Signature'] = sync.signature(payload)
            self.assertEqual(self.call(sync.PATH, json.dumps(dict(payload, actions=[])), headers)[0],403)
            write.assert_not_called()
            self.assertEqual(self.call(sync.PATH, json.dumps(payload), headers)[0],200)
            write.assert_called_once_with(payload['actions'])
