import unittest
from unittest.mock import patch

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

    def test_board_snapshot_needs_no_tracking_table_or_writer(self):
        self.assertNotIn('azeroth_chronicles.pin', ch.snapshot_sql('Pin', 2))
        self.assertNotIn('canPin', ch.board('Pin', self.reader))


class ChronicleReadTelemetryTests(unittest.TestCase):
    def test_bounded_aggregates_and_payload_bytes(self):
        from unittest.mock import patch
        from chronicles import ReadTelemetry
        telemetry = ReadTelemetry(3)
        with patch('chronicles.monotonic_ns', side_effect=[10_000, 20_000, 60_000_020_000]), patch('builtins.print') as emit:
            telemetry.record('board', 200, 100, 0)
            telemetry.record('board', 503, 20, 10_000)
            telemetry.record('board', 200, 150, 60_000_000_000)
        self.assertEqual(emit.call_count, 2)
        self.assertIn('realm=3 endpoint=board requests=2 errors=1 response_bytes=170', emit.call_args.args[0])
        self.assertIn('elapsed_us_sum=30 elapsed_us_max=20', emit.call_args.args[0])
