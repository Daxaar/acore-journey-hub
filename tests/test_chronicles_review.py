from contextlib import nullcontext
import http.client
import json
import os
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch

import chronicles_sync as sync
import dashboard


class HubServer(unittest.TestCase):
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

class AccessTests(HubServer):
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


class SyncSizeTests(unittest.TestCase):
    def test_encoded_boundary(self):
        limit = sync.MAX_SYNC_BYTES
        batch = dict(target='t'*64, actions=[dict(title='é')])
        batch['actions'][0]['title'] += 'x'*(limit-len(sync.encode_batch(batch)))
        self.assertEqual(len(sync.encode_batch(batch)), limit)
        batch['actions'][0]['title'] += 'y'
        with self.assertRaisesRegex(ValueError, f'{limit+1:,}.*{limit:,}'):
            sync.encode_batch(batch)

    @patch.object(sync, 'destination', return_value='http://localhost')
    @patch.object(sync, 'remote')
    def test_no_remote_post_on_overflow(self, remote, destination):
        item = dict(id=1, new=False, error='', actions=[dict(title='x'*sync.MAX_SYNC_BYTES)])
        with patch.object(sync, 'review', return_value=dict(changes=[item], orders=[], review='r', target='t', pending=False)):
            with self.assertRaisesRegex(ValueError, 'Select fewer'):
                sync.outgoing(dict(ids=[1], review='r', target='t'))
        remote.assert_not_called()

    @patch.object(sync, 'destination', return_value='http://localhost')
    @patch.object(sync, 'remote')
    def test_partial_batch_defers_unselected_meta_group_link(self, remote, destination):
        remote.side_effect = [dict(token='tok'), dict(ok=True)]
        pre = [dict(action='group_create', category='boss', title='The Expedition', subtitle='', icon='',
                    series_mode='set', meta_definition_id=0, display_order=100)]
        post = [dict(action='group_edit', group_id=1, category='boss', title='The Expedition', subtitle='', icon='',
                     series_mode='set', meta_definition_id=20, display_order=100)]
        c1 = dict(id=10, new=True, error='', actions=[dict(action='create', title='Child 1')])
        c2 = dict(id=20, new=True, error='', actions=[dict(action='create', title='Meta 1')])
        rev = dict(changes=[c1, c2], orders=[], groupPreActions=pre, groupPostActions=post,
                   review='r', target='t', pending=False)
        with patch.object(sync, 'review', return_value=rev):
            sync.outgoing(dict(ids=[10], review='r', target='t'))
        sent_batch = remote.call_args_list[1].args[2]
        self.assertEqual([a['action'] for a in sent_batch['actions']], ['group_create', 'create'])
        remote.reset_mock()
        remote.side_effect = [dict(token='tok'), dict(ok=True)]
        with patch.object(sync, 'review', return_value=rev):
            sync.outgoing(dict(ids=[10, 20], review='r', target='t'))
        sent_full = remote.call_args_list[1].args[2]
        self.assertEqual([a['action'] for a in sent_full['actions']], ['group_create', 'create', 'create', 'group_edit'])


class OpponentTests(unittest.TestCase):
    def test_per_achievement(self):
        import sqlite3
        import chronicles
        sql = next(q for q in chronicles.snapshot_sql('Pin',2).split(';') if "'pvp_target'" in q)
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.create_function('CONCAT',2,lambda a,b:a+str(b))
        db.executescript("""
            ATTACH ':memory:' AS acore_characters;
            ATTACH ':memory:' AS azeroth_chronicles;
            CREATE TABLE acore_characters.characters(guid,name,deleteDate);
            INSERT INTO acore_characters.characters VALUES (1,'Pin',NULL),(51,'Rival',NULL);
            CREATE TABLE azeroth_chronicles.pvp_target_count(guid,id,target_guid,amount);
        """)
        db.executemany('INSERT INTO azeroth_chronicles.pvp_target_count VALUES (?,?,?,?)',
                       [(1,1,i,i//2) for i in range(50,0,-1)]+[(1,2,51,3),(2,2,52,10)])
        targets = {1:[],2:[]}
        for (result,) in db.execute(sql):
            row = json.loads(result)
            targets[row['id']].append(row)
        self.assertEqual([r['target_guid'] for r in targets[1]], [50,48,49,46,47])
        for id_, first in [(1,'Opponent #50'),(2,'Rival')]:
            rule = dict(id=id_,rule_kind='pvp_kill',goal=30,event_filter='4,0,0,0,0,0,0,0')
            items = chronicles.pvp_criteria(rule,{}, {},0,targets)
            self.assertEqual(items[0]['label'],first)


class SelectorTests(unittest.TestCase):
    def test_selectors(self):
        from pathlib import Path
        from chronicles_management import pvp_selector
        for kind, goal, encoded, valid in json.loads(Path(__file__).with_name('chronicles-selectors.json').read_text()):
            with self.subTest(kind=kind, goal=goal, encoded=encoded):
                if valid:
                    self.assertEqual(pvp_selector(dict(event_filter=encoded),kind,goal),encoded)
                else:
                    with self.assertRaises(ValueError):
                        pvp_selector(dict(event_filter=encoded),kind,goal)


class SyncIntegrationTests(HubServer):
    # Both realms share this test process. Production has independent locks.
    @patch.object(sync, "LOCK", nullcontext())
    @patch.dict(os.environ, JOURNEY_HUB_CHRONICLES_REALM='3', JOURNEY_HUB_CHRONICLES_TELEMETRY='0')
    @patch.object(sync, 'signing_key', return_value=b'z'*32)
    def test_signed_review_and_send(self, key):
        self.server.RequestHandlerClass = dashboard.handler(dashboard.SnapshotCache(), self.server.server_port)
        url = f'http://127.0.0.1:{self.server.server_port}'
        base = dict(revision=1,title='Fishing',objective='Catch five fish.',kind='fish',target=0,
                    goal=5,points=10,icon='INV_Misc_Fish_02',minutes=0,display_order=0,retired=False,has_progress=0)
        target = dict(realm=3,definitions=[dict(base,id=i) for i in [1,2]],requests=[],canPublish=True)
        source = dict(realm=2,definitions=[dict(base,id=i,title='Pêche',goal=7) for i in [1,2]],requests=[])
        with patch.object(sync,'destination',return_value=url), patch.object(sync,'submit',return_value={'queued':4}) as write, \
                patch('chronicles_management.read_catalogue',side_effect=lambda:target.copy()), \
                patch.object(sync,'read_catalogue',side_effect=[source,source,target]):
            review = sync.outgoing()
            self.assertTrue(all('Check ID' in x['details'][0] for x in review['changes']))
            result = sync.outgoing(dict(ids=[1,2],review=review['review'],target=review['target']))
            self.assertEqual(result['queued'],4)
            actions = write.call_args.args[0]
            self.assertEqual(len(actions),4)
            size = review['emptyBytes']+sum(x['actionBytes'] for x in review['changes'])+2
            self.assertEqual(size,len(sync.encode_batch(dict(target=review['target'],actions=actions))))


    @patch.object(sync, 'LOCK', nullcontext())
    @patch.dict(os.environ, JOURNEY_HUB_CHRONICLES_REALM='3', JOURNEY_HUB_CHRONICLES_TELEMETRY='0')
    @patch.object(sync, 'signing_key', return_value=b'z'*32)
    def test_signed_implicit_order(self, key):
        self.server.RequestHandlerClass = dashboard.handler(dashboard.SnapshotCache(), self.server.server_port)
        url = f'http://127.0.0.1:{self.server.server_port}'
        base = dict(revision=1, title='Fishing', objective='Catch five fish.', kind='fish', target=0,
                    goal=5, points=10, icon='INV_Misc_Fish_02', minutes=0, retired=False, has_progress=1)
        target = dict(realm=3, definitions=[dict(base, id=i, display_order=0) for i in [1,2,3]],
                      requests=[], canPublish=True)
        source = dict(realm=2, definitions=[dict(base, id=i, display_order=n)
                                           for i,n in [(1,200),(2,300),(3,100)]], requests=[])
        with patch.object(sync, 'destination', return_value=url), patch.object(sync, 'submit', return_value={}) as write, \
                patch('chronicles_management.read_catalogue', side_effect=lambda:target.copy()), \
                patch.object(sync, 'read_catalogue', side_effect=[source,source,target]):
            review = sync.outgoing()
            self.assertEqual(review['changes'], [])
            self.assertEqual(review['orderCount'], 3)
            sync.outgoing(dict(ids=[], review=review['review'], target=review['target']))
            self.assertEqual(write.call_args.args[0], [dict(action='reorder', category='fish',
                                                            before=[1,2,3], after=[3,1,2])])

    @patch.object(sync, 'destination', return_value='http://localhost')
    @patch.object(sync, 'remote')
    @patch.object(sync, 'read_catalogue')
    def test_numeric_order_preserves_unselected_content(self, read, remote, destination):
        base = dict(id=1, revision=1, title='Fishing', objective='Catch five fish.', kind='fish', target=0,
                    goal=5, points=10, icon='INV_Misc_Fish_02', minutes=0, retired=False, display_order=0)
        source = dict(realm=2, definitions=[dict(base, title='New name', display_order=77),
                                           dict(base, id=2, display_order=12)], requests=[])
        read.return_value = source
        target = dict(realm=3, definitions=[base], requests=[], canReceiveSync=True)
        def reply(url, path, *args):
            if path == '/api/chronicles/manage':
                return target
            return dict(token='test') if path == '/api/session' else {}
        remote.side_effect = reply
        review = sync.outgoing()
        payload = dict(ids=[], review=review['review'], target=review['target'])
        sync.outgoing(payload)
        batch = remote.call_args.args[2]
        self.assertEqual(len(batch['actions']), 1)
        self.assertEqual(batch['actions'][0]['title'], 'Fishing')
        self.assertEqual(batch['actions'][0]['display_order'], 77)
        self.assertEqual(len(sync.encode_batch(batch)), review['emptyBytes'])
        sync.outgoing(dict(payload, ids=[2]))
        batch = remote.call_args.args[2]
        self.assertEqual(batch['actions'][-1]['display_order'], 12)
        self.assertEqual(len(sync.encode_batch(batch)), review['emptyBytes']+review['changes'][1]['actionBytes']+2)
        source['definitions'][0]['display_order'] = 78
        with self.assertRaisesRegex(ValueError, 'Refresh'):
            sync.outgoing(payload)


class QueuedOrderTests(unittest.TestCase):
    def setUp(self):
        base = dict(kind='fish', goal=1, title='Fishing', objective='Catch one fish.', target=0,
                    points=5, minutes=0, icon='INV_Fishingpole_02', retired=False, revision=1)
        self.rows = [dict(base, id=i, display_order=n) for i,n in [(9,900),(39,1000),(124,0)]]
        self.request = dict(id=117, action='reorder', status='pending', category='fish',
                            ordering='9,39,124:9,124,39')
        self.source = dict(realm=2, definitions=self.rows, requests=[self.request])
        self.target = dict(realm=3, definitions=self.rows, requests=[], canReceiveSync=True)

    @patch.object(sync, 'remote')
    @patch.object(sync, 'read_catalogue')
    def test_existing_and_new_recipient(self, read, remote):
        read.return_value = self.source
        remote.return_value = self.target
        review = sync.review('test')
        self.assertEqual(review['queuedOrders'], 1)
        self.assertFalse(review['changes'])
        self.assertEqual(review['orders'][0]['after'], [9,124,39])
        self.assertEqual(self.rows[-1]['display_order'], 0)
        # A3 has not yet received the last definition.
        self.target['definitions'] = self.rows[:2]+[dict(self.rows[0],id=123,kind='boss')]
        review = sync.review('test')
        self.assertEqual(review['changes'][0]['actions'][0]['display_order'], 1000)
        self.assertEqual(review['orders'][0]['display_order'], 12400)
        self.assertFalse(review['changes'][0]['error'])

    def test_conflicting_order_and_prior_changes(self):
        self.request['ordering'] = '39,9,124:9,124,39'
        with self.assertRaisesRegex(ValueError,'cannot be verified'):
            sync.project_orders(self.source)
        self.request['ordering'] = '9,39,124:9,124,39'
        self.source['requests'].append(dict(action='create',status='pending'))
        with self.assertRaisesRegex(ValueError,'cannot be verified'):
            sync.project_orders(self.source)

    def test_tied_slots_and_cancelled_order(self):
        self.rows[1]['display_order'] = 900
        projected, ids, waiting = sync.project_orders(self.source)
        self.assertEqual([r['display_order'] for r in projected['definitions']], [100,300,200])
        self.request['status'] = 'rejected'
        self.assertEqual(sync.project_orders(self.source), (self.source, [], False))
