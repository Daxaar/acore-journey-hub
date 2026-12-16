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

    def test_pvp_sub_criteria_expanded_details(self):
        rows = [
            dict(kind='character', guid=1, name='Wix', realm=2, zone=33, level=60, totalKills=5200, running=True),
            dict(kind='card', id=61, rule_kind='pvp_duel', event_filter='99,0,0,0', type='pvp',
                 title='Class Study', text='Duel 9 classes', icon='Ability_DualWield',
                 goal=9, target=0, minutes=0, points=25, amount=2, player=None, assisted=None, credited=0, available=1, retired=False),
            dict(kind='card', id=77, rule_kind='pvp_milestone', event_filter='10000,50,63,0', type='pvp',
                 title='Warlord of Azeroth', text='10k HKs and 50 BGs', icon='Achievement_PVP_H_14',
                 goal=51, target=0, minutes=0, points=150, amount=12, player=None, assisted=None, credited=0, available=1, retired=False),
            dict(kind='card', id=113, rule_kind='pvp_milestone', event_filter='5000,25,63,1', type='pvp',
                 title='Grand Marshal of Bots', text='5k HKs and 25 each BG', icon='Achievement_PVP_A_16',
                 goal=151, target=0, minutes=0, points=100, amount=13, player=None, assisted=None, credited=0, available=1, retired=False),
            dict(kind='card', id=69, rule_kind='pvp_kill', event_filter='4,0,0,0,0,0,0,0', type='pvp',
                 title='Nemesis', text='Defeat same opponent 10x', icon='Ability_Hunter_MarkedForDeath',
                 goal=10, target=0, minutes=0, points=25, amount=4, player=None, assisted=None, credited=0, available=1, retired=False),
            dict(kind='pvp_discovery', id=61, dimension=1),
            dict(kind='pvp_discovery', id=61, dimension=8),
            dict(kind='pvp_bg_win', bg_type=1, wins=10),
            dict(kind='pvp_bg_win', bg_type=2, wins=2),
            dict(kind='pvp_target', id=69, target_guid=9001, amount=4, name='Grommash'),
        ]
        import chronicles
        board = chronicles.board_rows(rows, 2)
        by_id = {c['id']: c for c in board['cards']}
        # Class Study: 9 classic classes (no DK), Warrior & Mage done
        cs = by_id[61]['criteria']
        self.assertEqual(len(cs), 9)
        self.assertNotIn('Death Knight', [c['label'] for c in cs])
        self.assertEqual([c['label'] for c in cs if c['done']], ['Warrior', 'Mage'])
        # Warlord: 5200/10000 HKs + 12/50 BG wins
        wl = by_id[77]['criteria']
        self.assertEqual([(c['label'], c['amount'], c['goal'], c['done']) for c in wl],
                         [('Honorable Kills', 5200, 10000, False), ('Battleground Wins', 12, 50, False)])
        # Grand Marshal: 5000/5000 HKs (done!) + 6 per-BG win bars
        gm = by_id[113]['criteria']
        self.assertEqual(len(gm), 7)
        self.assertEqual((gm[0]['label'], gm[0]['amount'], gm[0]['goal'], gm[0]['done']), ('Honorable Kills', 5000, 5000, True))
        self.assertEqual((gm[1]['label'], gm[1]['amount'], gm[1]['goal']), ('Warsong Gulch Wins', 10, 25))
        # Nemesis: top rival Grommash 4/10
        nem = by_id[69]['criteria']
        self.assertEqual(nem, [dict(label='Grommash', amount=4, goal=10, done=False)])
        # Distinct class PvP kill checklist (Cloth wearers: Priest 16, Mage 128, Warlock 256, plus DK 32)
        cloth_rows = [
            dict(kind='character', realm=2, running=1, name='Rai', totalKills=10),
            dict(kind='card', id=200, title='Cloth & DK Checklist', objective='Kill one of each.', category='pvp',
                 rule_kind='pvp_kill', event_filter='0,0,0,64,0,0,0,0,432', goal=4, points=20,
                 amount=2, available=1, player=None, assisted=None, credited=0),
            dict(kind='pvp_discovery', id=200, dimension=5),
            dict(kind='pvp_discovery', id=200, dimension=6),
        ]
        cloth_board = chronicles.board_rows(cloth_rows, 2)
        cloth_crit = cloth_board['cards'][0]['criteria']
        self.assertEqual([(c['label'], c['done']) for c in cloth_crit],
                         [('Priest', True), ('Death Knight', True), ('Mage', False), ('Warlock', False)])

