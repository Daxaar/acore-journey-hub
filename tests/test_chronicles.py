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

    def test_recipe_collection_checklist_cap_and_unknown_date(self):
        import chronicles
        eleven = ','.join(str(7001 + i) for i in range(11))
        rows = [
            dict(kind='character', guid=1, name='Wix', realm=2, zone=33, level=60, totalKills=0, running=True),
            dict(kind='card', id=210, rule_kind='recipe_collection', event_filter='164,2;7001,7002',
                 type='professions', title='Two Vendor Smithing', text='Learn 2 recipes.', icon='INV_Scroll_03',
                 goal=2, target=0, minutes=0, points=15, amount=2, player='unknown', assisted=None,
                 credited=15, available=1, retired=False),
            dict(kind='card', id=211, rule_kind='recipe_collection', event_filter=f'164,2;{eleven}',
                 type='professions', title='Eleven Vendor Smithing', text='Learn 11 recipes.', icon='INV_Scroll_03',
                 goal=11, target=0, minutes=0, points=20, amount=1, player=None, assisted=None,
                 credited=0, available=1, retired=False),
            dict(kind='card', id=212, rule_kind='fish', event_filter='', type='fish', title='Dated Fish',
                 text='Catch 1 fish.', icon='INV_Misc_Fish_02', goal=1, target=0, minutes=0, points=5,
                 amount=1, player='2026-12-21 10:00:00', assisted=None, credited=5, available=1, retired=False),
            dict(kind='recipe_known', spell_id=7001),
            dict(kind='recipe_meta', spell_id=7001, name='Iron Forge 1'),
            dict(kind='recipe_meta', spell_id=7002, name='Iron Forge 2'),
        ]
        board = chronicles.board_rows(rows, 2)
        self.assertEqual((board['points'], board['completed']), (20, 2))
        # Dated award sorts before unknown-date retrospective award in history
        self.assertEqual([(h['title'], h['when']) for h in board['history']],
                         [('Dated Fish', '2026-12-21 10:00:00'), ('Two Vendor Smithing', 'unknown')])
        by_id = {c['id']: c for c in board['cards']}
        # <= 10 explicit spells -> expandable checklist with learned/missing states
        self.assertEqual([(c['label'], c['done']) for c in by_id[210]['criteria']],
                         [('Iron Forge 1', True), ('Iron Forge 2', False)])
        # > 10 explicit spells -> X / N only (no expandable checklist)
        self.assertEqual(by_id[211]['criteria'], [])

    def test_meta_criteria_and_series_groups(self):
        import chronicles
        rows = [
            dict(kind='character', guid=1, name='Wix', realm=2, zone=33, level=80, totalKills=0, running=True),
            dict(kind='group', id=1, category='boss', title='The Expedition', subtitle='Understaffed dungeon runs',
                 icon='INV_Misc_Pick_02', series_mode='set', meta_definition_id=300, display_order=100),
            dict(kind='group', id=2, category='boss', title='The Sunk Cost Fallacy', subtitle='Baron Rivendare ladder',
                 icon='Ability_Mount_Undeadhorse', series_mode='chain', meta_definition_id=0, display_order=200),
            dict(kind='card', id=300, rule_kind='meta', event_filter='301,302', group_id=1,
                 type='boss', title='Expedition Veteran', text='Complete both runs.', icon='INV_Misc_Book_09',
                 goal=2, target=3, minutes=0, points=50, amount=1, player=None, assisted=None,
                 credited=0, available=1, retired=False),
            dict(kind='card', id=301, rule_kind='instance_clear', event_filter='36,0,0,0,3,0,0,22,0,0', group_id=1,
                 type='boss', title='The Short-Handed Expedition', text='Clear Deadmines.', icon='INV_Misc_Pick_02',
                 goal=1, target=0, minutes=0, points=30, amount=1, player='2026-12-24 12:00:00', assisted=None,
                 credited=30, available=1, retired=False),
            dict(kind='card', id=302, rule_kind='instance_clear', event_filter='90,0,0,0,3,0,0,34,0,0', group_id=1,
                 type='boss', title='Occupational Hazard', text='Clear Gnomeregan.', icon='INV_Misc_Gear_01',
                 goal=1, target=0, minutes=0, points=50, amount=0, player=None, assisted=None,
                 credited=0, available=1, retired=False),
            dict(kind='def_title', id=301, title='The Short-Handed Expedition', earned=True),
            dict(kind='def_title', id=302, title='Occupational Hazard', earned=False),
        ]
        board = chronicles.board_rows(rows, 2)
        self.assertEqual([g['title'] for g in board['groups']], ['The Expedition', 'The Sunk Cost Fallacy'])
        self.assertEqual(board['groups'][0]['meta_definition_id'], 300)
        self.assertEqual(board['groups'][1]['series_mode'], 'chain')
        meta_card = next(c for c in board['cards'] if c['id'] == 300)
        self.assertEqual([(c['id'], c['label'], c['done']) for c in meta_card['criteria']], [
            (301, 'The Short-Handed Expedition', True),
            (302, 'Occupational Hazard', False),
        ])

    def test_crafted_item_sql_health_and_board_rendering(self):
        import chronicles
        sql = chronicles.snapshot_sql('Wix', 2)
        self.assertIn("WHEN 'crafted_item' THEN h.crafted_items", sql)
        self.assertIn("WHEN d.kind IN('recipe_collection','crafted_item') THEN 'professions'", sql)
        rows = [
            dict(kind='character', guid=1, name='Wix', realm=2, zone=33, level=60, totalKills=0, running=True),
            dict(kind='card', id=220, rule_kind='crafted_item', event_filter='202,4384', group_id=0,
                 type='professions', title="It's like herding sheep", text='Craft 10 Explosive Sheep.',
                 icon='Spell_Nature_Polymorph', goal=10, target=0, minutes=0, points=15, amount=10,
                 player='2026-12-27 12:00:00', assisted=None, credited=15, available=1, retired=False),
        ]
        board = chronicles.board_rows(rows, 2)
        self.assertEqual((board['points'], board['completed']), (15, 1))
        self.assertEqual(board['cards'][0]['type'], 'professions')
        self.assertEqual(board['cards'][0]['profession_id'], 202)
        self.assertEqual(board['cards'][0]['profession_name'], 'Engineering')
        self.assertEqual(board['professions'], [{'id': 202, 'name': 'Engineering'}])
        self.assertEqual(board['cards'][0]['criteria'], [])

    def test_profession_subcategories_single_vs_multi_profession(self):
        import chronicles
        rows = [
            dict(kind='character', guid=1, name='Wix', realm=2, zone=33, level=60, totalKills=0, running=True),
            dict(kind='card', id=35, rule_kind='character_state', event_filter='', group_id=0,
                 type='professions', title='Occupational Diversification',
                 text='Reach base skill 100 in Fishing, Cooking and First Aid.', icon='INV_Misc_Book_09',
                 goal=100, target=5, minutes=0, points=15, amount=100,
                 player='2026-12-20 09:00:00', assisted=None, credited=15, available=1, retired=False),
            dict(kind='card', id=220, rule_kind='crafted_item', event_filter='202,4384', group_id=0,
                 type='professions', title="It's like herding sheep", text='Craft 10 Explosive Sheep.',
                 icon='Spell_Nature_Polymorph', goal=10, target=0, minutes=0, points=15, amount=10,
                 player='2026-12-27 12:00:00', assisted=None, credited=15, available=1, retired=False),
            dict(kind='card', id=221, rule_kind='recipe_collection', event_filter='202,0', group_id=0,
                 type='professions', title='Tinker Library', text='Learn 20 Engineering recipes.',
                 icon='INV_Scroll_03', goal=20, target=0, minutes=0, points=15, amount=5,
                 player=None, assisted=None, credited=0, available=1, retired=False),
            dict(kind='card', id=222, rule_kind='recipe_collection', event_filter='171,2', group_id=0,
                 type='professions', title='Alchemist Apprentice', text='Learn 5 Alchemy vendor recipes.',
                 icon='INV_Potion_01', goal=5, target=0, minutes=0, points=10, amount=5,
                 player='2026-12-22 10:00:00', assisted=None, credited=10, available=1, retired=False),
            dict(kind='card', id=223, rule_kind='meta', event_filter='220,221', group_id=0,
                 type='professions', title='Master Engineer', text='Earn both Engineering achievements.',
                 icon='INV_Misc_Gear_01', goal=2, target=8, minutes=0, points=30, amount=1,
                 player=None, assisted=None, credited=0, available=1, retired=False),
            dict(kind='card', id=224, rule_kind='meta', event_filter='220,222', group_id=0,
                 type='professions', title='Renaissance Crafter', text='Earn Engineering and Alchemy achievements.',
                 icon='INV_Misc_Book_09', goal=2, target=8, minutes=0, points=35, amount=2,
                 player='2026-12-27 13:00:00', assisted=None, credited=35, available=1, retired=False),
            dict(kind='card', id=225, rule_kind='meta', event_filter='220,35', group_id=0,
                 type='professions', title='Jack of Trades', text='Combine Engineering with diversification.',
                 icon='INV_Misc_Book_09', goal=2, target=8, minutes=0, points=25, amount=2,
                 player=None, assisted=None, credited=0, available=1, retired=False),
            dict(kind='card', id=226, rule_kind='crafted_item', event_filter='164,0', group_id=0,
                 type='professions', title='Retired Smith', text='Old smithing achievement.',
                 icon='INV_Misc_Book_09', goal=1, target=0, minutes=0, points=5, amount=1,
                 player='2026-12-21 10:00:00', assisted=None, credited=5, available=0, retired=True),
        ]
        board = chronicles.board_rows(rows, 2)
        by_id = {c['id']: c for c in board['cards']}
        self.assertEqual((by_id[35]['profession_id'], by_id[35]['profession_name']), (0, ''))
        self.assertEqual((by_id[220]['profession_id'], by_id[220]['profession_name']), (202, 'Engineering'))
        self.assertEqual((by_id[221]['profession_id'], by_id[221]['profession_name']), (202, 'Engineering'))
        self.assertEqual((by_id[222]['profession_id'], by_id[222]['profession_name']), (171, 'Alchemy'))
        # Single-profession meta belongs to Engineering
        self.assertEqual((by_id[223]['profession_id'], by_id[223]['profession_name']), (202, 'Engineering'))
        # Multi-profession metas sit at top-level Professions (0)
        self.assertEqual((by_id[224]['profession_id'], by_id[224]['profession_name']), (0, ''))
        self.assertEqual((by_id[225]['profession_id'], by_id[225]['profession_name']), (0, ''))
        # Retired achievements stay out of active profession sub-categories
        self.assertEqual((by_id[226]['profession_id'], by_id[226]['profession_name']), (0, ''))
        self.assertEqual(board['professions'], [
            {'id': 171, 'name': 'Alchemy'},
            {'id': 202, 'name': 'Engineering'},
        ])



