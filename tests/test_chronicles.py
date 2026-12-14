import unittest
from types import SimpleNamespace
from unittest.mock import patch
from tempfile import NamedTemporaryFile

import chronicles as ch


@patch.dict('os.environ', {'CHRONICLES_REALM':'2'})
class TestChronicles(unittest.TestCase):
    def setUp(self):
        self.actor=dict(kind='character',guid=2,name='Pin',realm=2,pin=1,rev=3,running=True)
        self.card=dict(kind='card',id=4,title='A Foreman',amount=0,credited=0,assisted='2026-01-01',player=None,available=1)

    def reader(self,sql):
        self.assertIn('READ ONLY',sql)
        self.assertIn('i.realm=2',sql)
        return [self.actor,self.card.copy()]

    def test_assisted_then_player(self):
        a=ch.board('Pin',self.reader)
        self.assertEqual((a['points'],a['completed'],a['history'][0]['tier']),(0,0,'Assisted'))
        self.card.update(player='2026-01-02',credited=10,amount=1)
        b=ch.board('Pin',self.reader)
        self.assertEqual((b['points'],b['completed']),(10,1))
        self.assertEqual([x['tier'] for x in b['history']],['Player','Assisted'])

    def test_coverage_gaps_are_realm_status(self):
        gap = dict(kind='coverage', first='2026-12-14 02:51:25', last='2026-12-14 02:51:28', dropped=3)
        self.assertEqual(ch.board('Pin', lambda sql: [*self.reader(sql), gap])['coverage'], [gap])
        self.assertIn('FROM azeroth_chronicles.coverage_gap', ch.snapshot_sql('Pin', 2))

    def test_invalid(self):
        with self.assertRaises(ValueError): ch.board("Pin' OR 1",self.reader)
        self.actor['realm']=3
        with self.assertRaises(LookupError): ch.board('Pin',self.reader)

    def test_pin(self):
        def run(cmd,**kwargs):
            self.assertIn('guid=2 AND rev=3',kwargs['input'])
            self.assertIn('realm=2',kwargs['input'])
            self.assertNotIn('acore_',kwargs['input'])
            return SimpleNamespace(returncode=0,stdout='1')
        with NamedTemporaryFile() as f, patch.dict('os.environ',{'CHRONICLES_PIN_DEFAULTS':f.name}):
            request=dict(name='Pin',id=4,rev=3)
            self.assertTrue(ch.set_pin(request,self.reader,run)['ok'])
            for invalid in (dict(id=9),dict(rev=2),dict(id=True),dict(guid=1)):
                with self.assertRaises(ValueError): ch.set_pin({**request,**invalid},self.reader,run)
            self.actor['running']=False
            with self.assertRaises(ValueError): ch.set_pin(request,self.reader,run)

    def test_track_and_untrack_preserve_other_items(self):
        results = []
        def run(cmd, **kwargs):
            results.append(kwargs['input'])
            return SimpleNamespace(returncode=0, stdout='1')
        with NamedTemporaryFile() as f, patch.dict('os.environ', {'CHRONICLES_PIN_DEFAULTS':f.name}):
            self.actor['tracked'] = ',1,2,'
            ch.set_pin(dict(name='Pin', id=4, rev=3, track=True), self.reader, run)
            self.assertIn("tracked=',1,2,4,'", results[-1])
            self.actor['tracked'] = ',1,2,4,'
            ch.set_pin(dict(name='Pin', id=1, rev=3, track=False), self.reader, run)
            self.assertIn("tracked=',2,4,'", results[-1])

    def test_docker_writer_uses_restricted_account(self):
        marker = 'a'*64
        def run(cmd, **kwargs):
            self.assertEqual(cmd[:4], ['docker','exec','-i','chron-test-db'])
            self.assertNotIn(marker, ' '.join(cmd))
            self.assertNotIn('root', cmd[-1])
            self.assertIn('--user=chronicles_pins', cmd[-1])
            self.assertTrue(kwargs['input'].startswith(marker+'\nUPDATE pin'))
            return SimpleNamespace(returncode=0, stdout='1')
        with NamedTemporaryFile() as f, patch.dict('os.environ',{
                'JOURNEY_HUB_CHRONICLES_REALM':'2','JOURNEY_HUB_DB_CONTAINER':'chron-test-db',
                'JOURNEY_HUB_CHRONICLES_PIN_DOCKER':f.name}):
            f.write(marker.encode())
            f.flush()
            self.assertTrue(ch.set_pin(dict(name='Pin',id=4,rev=3),self.reader,run)['ok'])
