import unittest
from unittest.mock import patch

import chronicles
import chronicles_management as management


class ChronicleManagementTests(unittest.TestCase):
    def test_supported_creation_and_read_only_edit(self):
        draft = dict(action='create',title='An angler',objective='Catch ten fish',icon='INV_Misc_Fish_02',
                     kind='fish_total',target=0,goal=10,points=5,minutes=0)
        self.assertEqual(management.validated(draft)['kind'], 'fish_total')
        for invalid in (dict(kind='fish_filtered'),dict(title='Unexpected|field'),dict(target=True),
                        dict(kind='character_state',target=1,goal=100)):
            with self.assertRaises(ValueError):
                management.validated({**draft,**invalid})
        edit = management.validated({**draft,'action':'edit','definition_id':3})
        self.assertNotIn('goal',edit)
        self.assertNotIn('points',edit)
        self.assertNotIn('display_order', edit)
        edit_payload = {**draft, 'action': 'edit', 'definition_id': 3}
        for order in (0, 301, 10_000_000):
            self.assertEqual(management.validated({**edit_payload, 'display_order': order})['display_order'], order)
        for order in (True, -1, 10_000_001, '301'):
            with self.assertRaises(ValueError):
                management.validated({**edit_payload, 'display_order': order})


    def test_reusable_hunt_and_fish_filters(self):
        draft = dict(action='create', title='A hunt', objective='Defeat two distinct targets',
                     icon='INV_Misc_Bone_01', kind='hunt_distinct', target=0, goal=2, points=10, minutes=0)
        self.assertEqual(management.validated({**draft, 'event_filter': '12,7,1,0,448,330;10,20,4'})
                         ['event_filter'], '12,7,1,0,330,448;10,20,4')
        for invalid in ('12,7,1,0,330', '12,7,1,0,448,448', '12,7,1,0;20,10,0',
                        '12,7,1,0;1,256,4', '12,7,1,0;1,10', '12,7,2,0'):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                management.validated({**draft, 'event_filter': invalid})
        fish = {**draft, 'kind': 'fish_filtered', 'event_filter': '38,0,0,6291'}
        self.assertEqual(management.validated(fish)['event_filter'], '38,0,0,6291')
        with self.assertRaises(ValueError):
            management.validated({**fish, 'event_filter': '38,0,0,6291;10,20,0'})

    def test_optional_maximum_player_level_keeps_existing_selectors(self):
        for kind in ('hunt_count', 'hunt_distinct'):
            for entered, stored in (('0,0,0,0,448', '0,0,0,0,448'),
                                    ('0,0,0,0,448;0,0,0,11', '0,0,0,0,448;0,0,0,11'),
                                    ('0,0,0,0,448;1,20,2,0', '0,0,0,0,448;1,20,2')):
                with self.subTest(kind=kind, entered=entered):
                    self.assertEqual(management.event_selector({'event_filter': entered}, kind, 1), stored)
        for kind, levels in (('hunt_count', '0,0,0,256'), ('hunt_count', '0,0,0,-1'),
                             ('hunt_count', '0,0,0,11,12'), ('fish_filtered', '0,0,0,11')):
            with self.subTest(kind=kind, levels=levels), self.assertRaises(ValueError):
                management.event_selector({'event_filter': f'12,0,0,0;{levels}'}, kind, 1)

    def test_threshold_correction_is_revision_guarded(self):
        draft = dict(action='requirement',definition_id=26,expected_revision=1,
                     goal=60,objective='Reach level 60')
        self.assertEqual(management.validated(draft),draft)
        for invalid in (dict(expected_revision=0),dict(goal=0),dict(goal=True),dict(objective='New|text')):
            with self.assertRaises(ValueError):
                management.validated({**draft,**invalid})

    def test_duplicate_submission_keeps_source_and_new_draft_separate(self):
        draft = dict(action='duplicate',definition_id=23,expected_revision=2,
                     title='Catch twenty fish',objective='You know what to do.',icon='INV_Misc_Fish_02',
                     minutes=15,goal=20,points=10)
        self.assertEqual(management.validated(draft),draft)
        self.assertNotIn('kind',management.validated({**draft,'kind':'fish_junk'}))
        with self.assertRaises(ValueError):
            management.validated({**draft,'expected_revision':0})

    def test_reorder_requires_an_exact_permutation(self):
        draft = dict(action='reorder', category='quest', before=[26, 37, 65], after=[37, 26, 65])
        item = management.validated(draft)
        self.assertEqual(item['ordering'], '26,37,65:37,26,65')
        self.assertEqual(item['kind'], 'quest')
        for bad in (dict(category='withheld'), dict(after=[37, 65, 66]), dict(after=[37, 37, 26]),
                    dict(before=[26, True]), dict(after=[26, 37, 65])):
            with self.assertRaises(ValueError):
                management.validated({**draft, **bad})

    @patch.dict('os.environ', {'CHRONICLES_REALM':'2'})
    def test_comparison_uses_one_query_and_competition_rank(self):
        def character(name, guid):
            return dict(kind='character', name=name, guid=guid, realm=2, running=True)
        award = dict(kind='card', id=1, title='Gone Fishing', type='fish', amount=1, goal=1,
                     available=1, player='2026-12-14', assisted=None, credited=5)
        def read(sql):
            self.assertEqual(sql.count('START TRANSACTION'),1)
            return [dict(kind='compare_name',name='Pin'),character('Pin',1),award.copy(),
                    dict(kind='compare_name',name='Pal'),character('Pal',2),award.copy(),
                    dict(kind='compare_name',name='Wix'),character('Wix',3),
                    {**award,'amount':0,'player':None,'assisted':'2026-12-14','credited':0}]
        result=chronicles.compare(['Pin','Pal','Wix'],read)
        self.assertEqual([(p['name'],p['rank'],p['points']) for p in result['players']],
                         [('Pal',1,5),('Pin',1,5),('Wix',3,0)])
        self.assertTrue(result['players'][-1]['cards'][1]['assisted'])
        with self.assertRaises(ValueError):
            chronicles.compare(['Wix','wix'],read)

    def test_reusable_pvp_criteria_and_sync_to_a3(self):
        import chronicles_sync
        base = dict(action='create', title='Test PvP', objective='Win in PvP.', icon='Achievement_PVP_A_01',
                    minutes=15, target=0, points=25)
        cases = [
            dict(kind='character_state', target=6, goal=500),
            dict(kind='pvp_kill', goal=50, event_filter='0,33,0,0,0,0,0,0'),
            dict(kind='pvp_kill', goal=15, event_filter='0,0,1,1,0,0,0,0'),
            dict(kind='pvp_kill', goal=2, event_filter='6,0,0,10,0,15,0,0'),
            dict(kind='pvp_duel', goal=9, event_filter='99,0,0,0'),
            dict(kind='pvp_duel', goal=10, event_filter='0,18,0,10'),
            dict(kind='pvp_match', goal=25, event_filter='10,2,1,0,0,1'),
            dict(kind='pvp_match', goal=1, event_filter='3,0,64,50,2,0'),
            dict(kind='pvp_milestone', goal=51, event_filter='10000,50,63,0'),
            dict(kind='pvp_milestone', goal=151, event_filter='5000,25,63,1'),
            dict(kind='pvp_objective', goal=1, event_filter='1,33,18706,179697,0'),
            dict(kind='pvp_objective', goal=1, event_filter='2,0,0,0,1;29611,1748'),
            dict(kind='pvp_objective', goal=20, event_filter='3,1377,29519,0,1'),
        ]
        for case in cases:
            item = management.validated({**base, **case})
            self.assertEqual(item['kind'], case['kind'])
        # Reject invalid PvP selectors (e.g. >9 classic classes, wrong milestone goal, missing window)
        for bad in (
            dict(kind='pvp_duel', goal=10, event_filter='99,0,0,0'),
            dict(kind='pvp_milestone', goal=50, event_filter='10000,50,63,0'),
            dict(kind='pvp_kill', goal=1, event_filter='5,0,0,0,0,0,0,0'),
            dict(kind='pvp_match', goal=1, event_filter='1,2,1,0,0,0'),
        ):
            with self.assertRaises(ValueError):
                management.validated({**base, **bad})
        # Verify A2 -> A3 sync plans valid create actions for newly authored PvP achievements (and allows >96 IDs)
        source_defs = [
            dict(id=1, revision=1, title='Gone Fishing', objective='Catch a fish.', kind='fish', target=0,
                 goal=1, points=5, icon='INV_Misc_Fish_02', minutes=5, display_order=0, event_filter='', retired=False),
            dict(id=2, revision=1, title='Stranglethorn Survivor', objective='Earn 50 HKs in STV.', kind='pvp_kill',
                 target=0, goal=50, points=25, icon='Achievement_Zone_Stranglethorn_01', minutes=30, display_order=0,
                 event_filter='0,33,0,0,0,0,0,0', retired=False),
            dict(id=3, revision=1, title='First Blood', objective='First HK.', kind='character_state', target=6,
                 goal=1, points=5, icon='Achievement_PVP_A_01', minutes=0, display_order=0, event_filter='', retired=False),
        ]
        target_defs = [source_defs[0]]
        changes = chronicles_sync.plan({'definitions': source_defs, 'requests': []}, {'definitions': target_defs})
        self.assertEqual([c['id'] for c in changes], [2, 3])
        self.assertTrue(all(not c['error'] for c in changes))
        self.assertEqual(changes[0]['actions'][0]['event_filter'], '0,33,0,0,0,0,0,0')
        self.assertEqual(changes[1]['actions'][0]['target'], 6)
        # PvP kill class bitmask: single class, multi-class (cloth wearers), DK included, canonicalization, distinct checklist
        war_ow = management.validated({**base, 'kind': 'pvp_kill', 'goal': 100, 'event_filter': '0,0,0,2,0,0,0,0,1'})
        self.assertEqual(war_ow['event_filter'], '0,0,0,2,0,0,0,0,1')
        cloth_any = management.validated({**base, 'kind': 'pvp_kill', 'goal': 50, 'event_filter': '0,0,0,2,0,0,0,0,400'})
        self.assertEqual(cloth_any['event_filter'], '0,0,0,2,0,0,0,0,400')
        all10_distinct = management.validated({**base, 'kind': 'pvp_kill', 'goal': 10, 'event_filter': '0,331,0,66,0,0,0,0,1535'})
        self.assertEqual(all10_distinct['event_filter'], '0,331,0,66,0,0,0,0,1535')
        canon_any = management.validated({**base, 'kind': 'pvp_kill', 'goal': 10, 'event_filter': '0,331,0,0,0,0,0,0,0'})
        self.assertEqual(canon_any['event_filter'], '0,331,0,0,0,0,0,0')
        for bad_cls in (
            dict(kind='pvp_kill', goal=10, event_filter='0,0,0,0,0,0,0,0,512'),     # unused class 10 bit
            dict(kind='pvp_kill', goal=10, event_filter='0,0,0,0,0,0,0,0,2048'),    # out of range bit
            dict(kind='pvp_kill', goal=3, event_filter='11,0,0,0,0,0,0,0,1'),       # siege + class mask
            dict(kind='pvp_kill', goal=3, event_filter='0,0,0,64,0,0,0,0,0'),       # distinct without classes
            dict(kind='pvp_kill', goal=4, event_filter='0,0,0,64,0,0,0,0,400'),     # goal 4 > 3 cloth classes
            dict(kind='pvp_kill', goal=2, event_filter='2,0,0,64,0,0,0,0,400'),     # distinct on streak mode
        ):
            with self.assertRaises(ValueError):
                management.validated({**base, **bad_cls})
        # Sync round-trip preserves 9-field class bitmask
        cls_src = [
            source_defs[0],
            dict(id=2, revision=1, title='Ashenvale Warriors', objective='Kill 10 Warriors in Ashenvale.',
                 kind='pvp_kill', target=0, goal=10, points=15, icon='Achievement_Zone_Ashenvale_01', minutes=15,
                 display_order=0, event_filter='0,331,0,2,0,0,0,0,1', retired=False),
        ]
        cls_changes = chronicles_sync.plan({'definitions': cls_src, 'requests': []}, {'definitions': target_defs})
        self.assertEqual(len(cls_changes), 1)
        self.assertFalse(cls_changes[0]['error'])
        self.assertEqual(cls_changes[0]['actions'][0]['event_filter'], '0,331,0,2,0,0,0,0,1')
        # Reordering >96 items in a category is allowed (no arbitrary 96 cap)
        big = list(range(1, 121))
        big_reorder = management.validated(dict(action='reorder', category='pvp', before=big, after=list(reversed(big))))
        self.assertEqual(big_reorder['kind'], 'pvp')

    def test_full_edit_validates_criteria_and_keeps_display_edit_compatible(self):
        full = dict(action='edit', definition_id=120, expected_revision=1,
                    title='Dry Clean Only', objective='Kill 1 cloth wearer.', icon='INV_Misc_Book_09',
                    minutes=0, display_order=12000, kind='pvp_kill', target=0, goal=1, points=15,
                    event_filter='0,0,0,0,0,0,0,0,400')
        item = management.validated(full)
        self.assertEqual(item['kind'], 'pvp_kill')
        self.assertEqual(item['goal'], 1)
        self.assertEqual(item['points'], 15)
        self.assertEqual(item['expected_revision'], 1)
        self.assertEqual(item['event_filter'], '0,0,0,0,0,0,0,0,400')
        # Switching criterion type in-place (e.g. pvp_kill -> hunt_distinct)
        switched = management.validated({**full, 'kind': 'hunt_distinct', 'goal': 2,
                                         'event_filter': '12,7,0,0,448,330'})
        self.assertEqual(switched['kind'], 'hunt_distinct')
        self.assertEqual(switched['event_filter'], '12,7,0,0,330,448')
        # Legacy built-in visit / boss / catch_filter fish_filtered allowed without event_filter
        legacy_visit = management.validated({**full, 'kind': 'visit', 'target': 0, 'goal': 3, 'event_filter': ''})
        self.assertEqual(legacy_visit['kind'], 'visit')
        self.assertNotIn('event_filter', legacy_visit)
        legacy_fish = management.validated({**full, 'kind': 'fish_filtered', 'target': 0, 'goal': 5, 'event_filter': ''})
        self.assertEqual(legacy_fish['kind'], 'fish_filtered')
        self.assertNotIn('event_filter', legacy_fish)
        # Invalid full edit inputs are rejected
        for bad in (
            dict(expected_revision=0),
            dict(expected_revision=65535),
            dict(kind='pvp_kill', goal=4, event_filter='0,0,0,64,0,0,0,0,400'),
            dict(kind='visit', event_filter='12,0,0,0'),
            dict(kind='unknown_kind'),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                management.validated({**full, **bad})

    @patch.dict('os.environ', {'CHRONICLES_REALM': '2'})
    def test_check_progress_returns_live_status_and_validates_id(self):
        def fake_reader(sql):
            self.assertIn('WHERE d.id=120 LIMIT 1', sql)
            self.assertIn('azeroth_chronicles.award', sql)
            self.assertIn('azeroth_chronicles.pvp_discovery', sql)
            return [
                dict(row='realm', id=2),
                dict(row='progress', id=120, revision=2, has_progress=0, has_catch_filter=0),
            ]
        res = management.check_progress(120, reader=fake_reader)
        self.assertEqual(res, dict(realm=2, definition_id=120, revision=2, has_progress=False, has_catch_filter=False))
        with self.assertRaises(ValueError):
            management.check_progress(0, reader=fake_reader)
        with self.assertRaises(LookupError):
            management.check_progress(999, reader=lambda sql: [dict(row='realm', id=2)])

    def test_sync_plans_full_edit_only_when_target_has_no_progress(self):
        import chronicles_sync
        base_a2 = dict(id=121, revision=2, title='Scrap Metal Merchant', objective='Kill 5 plate wearers.',
                       kind='pvp_kill', target=0, goal=5, points=15, icon='INV_Misc_Book_09', minutes=0,
                       display_order=0, event_filter='0,0,0,0,0,0,0,0,35', retired=False, has_progress=0)
        base_a3_free = {**base_a2, 'revision': 1, 'goal': 1, 'points': 10,
                        'event_filter': '0,0,0,64,0,0,0,0,35', 'has_progress': 0}
        changes = chronicles_sync.plan({'definitions': [base_a2], 'requests': []}, {'definitions': [base_a3_free]})
        self.assertEqual(len(changes), 1)
        self.assertFalse(changes[0]['error'])
        self.assertEqual(len(changes[0]['actions']), 1)
        act = changes[0]['actions'][0]
        self.assertEqual(act['action'], 'edit')
        self.assertEqual(act['expected_revision'], 1)
        self.assertEqual(act['goal'], 5)
        self.assertEqual(act['points'], 15)
        self.assertEqual(act['event_filter'], '0,0,0,0,0,0,0,0,35')
        # When A3 has progress on that ID, sync must block criterion/point changes
        base_a3_busy = {**base_a3_free, 'has_progress': 1}
        blocked = chronicles_sync.plan({'definitions': [base_a2], 'requests': []}, {'definitions': [base_a3_busy]})
        self.assertIn('character progress', blocked[0]['error'])

    def test_recipe_collection_validation_and_a3_sync(self):
        import chronicles_sync
        base = dict(action='create', title='Vendor Smithing', objective='Learn vendor recipes.',
                    icon='INV_Scroll_03', minutes=0, kind='recipe_collection', target=0, points=15)
        # Realm A2 catalogue: 3449 Alch Vendor, 6692 Tailoring World-drop only, 6704 LW Vendor+World-drop,
        # 2153 LW Trainer, 17553 BS Trainer (Vendor on A3), 53857 BS Vendor (no source on A3),
        # 7001/7002/7003 BS Vendor on both realms.
        a2_cat = {
            '3449': [171, 2],
            '6692': [197, 256],
            '6704': [165, 2 | 256],
            '2153': [165, 1],
            '17553': [164, 1],
            '53857': [164, 2],
            '7001': [164, 2],
            '7002': [164, 2 | 256],
            '7003': [164, 256],
        }
        a3_cat = {
            '3449': [171, 2],
            '6692': [197, 256],
            '6704': [165, 2 | 256],
            '2153': [165, 1],
            '17553': [164, 2],    # Vendor on A3, Trainer on A2
            '53857': [164, 0],    # No verified source on A3
            '7001': [164, 2],
            '7002': [164, 2 | 256],
            '7003': [164, 256],
        }
        # Valid explicit list with smaller goal and multi-source (vendor+drop) spell accepted
        ok_explicit = management.validated({**base, 'goal': 1, 'event_filter': '164,2;7002,7001'}, recipe_catalogue=a2_cat)
        self.assertEqual(ok_explicit['event_filter'], '164,2;7001,7002')  # canonical sorted order
        # Valid open-ended filtered count (3 vendor BS recipes on A2: 53857, 7001, 7002)
        ok_open = management.validated({**base, 'goal': 3, 'event_filter': '164,2'}, recipe_catalogue=a2_cat)
        self.assertEqual(ok_open['event_filter'], '164,2')
        # Gathering professions (Skinning 393, Mining 186, Herbalism 182, Fishing 356) must be rejected
        for gathering in (182, 186, 393, 356):
            with self.assertRaises(ValueError):
                management.validated({**base, 'goal': 1, 'event_filter': f'{gathering},0'}, recipe_catalogue=a2_cat)
        # Drop-only ID (7003) under Vendor must be rejected even when 2 other IDs satisfy goal=2
        with self.assertRaisesRegex(ValueError, '7003.*Vendor'):
            management.validated({**base, 'goal': 2, 'event_filter': '164,2;7001,7002,7003'}, recipe_catalogue=a2_cat)
        # Every mismatched ID (unknown + wrong profession + wrong source) must be reported together
        with self.assertRaises(ValueError) as ctx:
            management.validated({**base, 'goal': 1, 'event_filter': '164,2;99999,3449,7003'}, recipe_catalogue=a2_cat)
        msg = str(ctx.exception)
        self.assertIn('99999', msg)
        self.assertIn('3449', msg)
        self.assertIn('7003', msg)
        # Duplicates, impossible goals, >100 IDs, and >768-byte selectors must be rejected
        with self.assertRaisesRegex(ValueError, 'Duplicate.*7001'):
            management.validated({**base, 'goal': 1, 'event_filter': '164,2;7001,7001'}, recipe_catalogue=a2_cat)
        with self.assertRaisesRegex(ValueError, 'exceeds'):
            management.validated({**base, 'goal': 3, 'event_filter': '164,2;7001,7002'}, recipe_catalogue=a2_cat)
        with self.assertRaisesRegex(ValueError, 'exceeds.*3 eligible'):
            management.validated({**base, 'goal': 4, 'event_filter': '164,2'}, recipe_catalogue=a2_cat)
        with self.assertRaisesRegex(ValueError, 'at most 100'):
            many = ','.join(str(10000 + i) for i in range(101))
            management.validated({**base, 'goal': 1, 'event_filter': f'164,0;{many}'})
        with self.assertRaisesRegex(ValueError, '768-byte'):
            long_ids = ','.join(str(100000000 + i) for i in range(90))
            management.validated({**base, 'goal': 1, 'event_filter': f'164,0;{long_ids}'})

        # A2 -> A3 sync: 7001+7002 passes on A3, while 53857 (Vendor on A2, no source on A3) is rejected during Review!
        a2_defs = [
            dict(id=1, revision=1, title='Gone Fishing', objective='Catch a fish.', kind='fish', target=0,
                 goal=1, points=5, icon='INV_Misc_Fish_02', minutes=5, display_order=0, event_filter='', retired=False),
            dict(id=2, revision=1, title='Shared Vendor BS', objective='Learn 2 vendor BS recipes.',
                 kind='recipe_collection', target=0, goal=2, points=15, icon='INV_Scroll_03', minutes=0,
                 display_order=0, event_filter='164,2;7001,7002', retired=False),
            dict(id=3, revision=1, title='A2 Only Vendor BS', objective='Learn 53857.',
                 kind='recipe_collection', target=0, goal=1, points=10, icon='INV_Scroll_03', minutes=0,
                 display_order=0, event_filter='164,2;53857', retired=False),
        ]
        target = {'definitions': [a2_defs[0]], 'requests': [], 'recipeCatalogue': a3_cat}
        changes = chronicles_sync.plan({'definitions': a2_defs, 'requests': []}, target)
        self.assertEqual([c['id'] for c in changes], [2, 3])
        self.assertEqual(changes[0]['error'], '')
        self.assertIn('53857', changes[1]['error'])
        self.assertEqual(chronicles_sync.category(a2_defs[1]), 'professions')

        # A3 incoming() receiver must independently reject mismatched A3 recipe sync payloads
        with patch.dict('os.environ', {'JOURNEY_HUB_CHRONICLES_REALM': '3'}), \
                patch.object(chronicles_sync, 'read_catalogue', return_value={**target, 'realm': 3}), \
                patch.object(chronicles_sync, 'submit', return_value={'ok': True}) as mock_submit:
            bad_payload = dict(target=chronicles_sync.catalogue_version({**target, 'realm': 3}),
                               actions=changes[1]['actions'])
            with self.assertRaisesRegex(ValueError, '53857'):
                chronicles_sync.incoming(bad_payload)
            mock_submit.assert_not_called()
            good_payload = dict(target=chronicles_sync.catalogue_version({**target, 'realm': 3}),
                                actions=changes[0]['actions'])
            self.assertEqual(chronicles_sync.incoming(good_payload), {'ok': True})
            mock_submit.assert_called_once()


    def test_instance_clear_validation_checklist_and_a3_sync(self):
        import chronicles_sync
        deadmines = {
            'key': '36:0:0', 'map_id': 36, 'difficulty': 0, 'wing_id': 0,
            'instance_type': 1, 'type_label': 'Dungeon', 'expansion': 0, 'expansion_label': 'Classic',
            'max_players': 5, 'name': 'Deadmines', 'difficulty_label': 'Normal', 'boss_count': 3,
            'final_boss_names': ['Edwin VanCleef'], 'max_boss_level': 20,
            'bosses': [
                {'encounter_id': 161, 'order_index': 0, 'bit_index': 0, 'name': "Rhahk'zor",
                 'credit_type': 0, 'credit_entry': 644, 'boss_role': 0, 'boss_level': 19,
                 'is_final_boss': False, 'is_bonus_boss': False},
                {'encounter_id': 164, 'order_index': 3000, 'bit_index': 3, 'name': 'Mr. Smite',
                 'credit_type': 0, 'credit_entry': 646, 'boss_role': 0, 'boss_level': 20,
                 'is_final_boss': False, 'is_bonus_boss': False},
                {'encounter_id': 167, 'order_index': 6000, 'bit_index': 6, 'name': 'Edwin VanCleef',
                 'credit_type': 0, 'credit_entry': 639, 'boss_role': 1, 'boss_level': 20,
                 'is_final_boss': True, 'is_bonus_boss': False},
            ],
        }
        sm_lib = {
            'key': '189:0:165', 'map_id': 189, 'difficulty': 0, 'wing_id': 165,
            'instance_type': 1, 'type_label': 'Dungeon', 'expansion': 0, 'expansion_label': 'Classic',
            'max_players': 5, 'name': 'Scarlet Monastery - Library', 'difficulty_label': 'Normal', 'boss_count': 2,
            'final_boss_names': ['Arcanist Doan'], 'max_boss_level': 35,
            'bosses': [
                {'encounter_id': 446, 'order_index': 2000, 'bit_index': 2, 'name': 'Houndmaster Loksey',
                 'credit_type': 0, 'credit_entry': 3974, 'boss_role': 0, 'boss_level': 34,
                 'is_final_boss': False, 'is_bonus_boss': False},
                {'encounter_id': 447, 'order_index': 3000, 'bit_index': 3, 'name': 'Arcanist Doan',
                 'credit_type': 0, 'credit_entry': 6487, 'boss_role': 1, 'boss_level': 35,
                 'is_final_boss': True, 'is_bonus_boss': False},
            ],
        }
        icc = {
            'key': '631:0:0', 'map_id': 631, 'difficulty': 0, 'wing_id': 0,
            'instance_type': 2, 'type_label': 'Raid', 'expansion': 2, 'expansion_label': 'WotLK',
            'max_players': 10, 'name': 'Icecrown Citadel', 'difficulty_label': '10-player', 'boss_count': 1,
            'final_boss_names': ['The Lich King'], 'max_boss_level': 83,
            'bosses': [
                {'encounter_id': 856, 'order_index': 11000, 'bit_index': 11, 'name': 'The Lich King',
                 'credit_type': 0, 'credit_entry': 36597, 'boss_role': 1, 'boss_level': 83,
                 'is_final_boss': True, 'is_bonus_boss': False},
            ],
        }
        a2_cat = {'36:0:0': deadmines, '189:0:165': sm_lib, '631:0:0': icc}
        a3_cat = {'36:0:0': deadmines}
        base = dict(action='create', title='Deadmines Solo', objective='Clear Deadmines solo.',
                    icon='INV_Misc_Bandana_03', minutes=30, kind='instance_clear', target=0, goal=1, points=20)

        # Valid selectors: custom max/range, within +-2, within +-0, no higher than +2, underleveled -2,
        # explicit boss subset (sorted canonically), skull raid boss +-3 and -5, split wing.
        for raw, expected in (
            ('36,0,0,1,1,1,0,22,0,0', '36,0,0,1,1,1,0,22,0,0'),
            ('36,0,0,1,1,1,18,22,0,0', '36,0,0,1,1,1,18,22,0,0'),
            ('36,0,0,0,2,17,0,0,1,2;167,161', '36,0,0,0,2,17,0,0,1,2;161,167'),
            ('36,0,0,1,1,0,0,0,1,0;161', '36,0,0,1,1,0,0,0,1,0;161'),
            ('189,0,165,0,2,0,0,0,2,2;447', '189,0,165,0,2,0,0,0,2,2;447'),
            ('36,0,0,0,2,0,0,0,3,2', '36,0,0,0,2,0,0,0,3,2'),
            ('631,0,0,0,10,0,0,0,1,3', '631,0,0,0,10,0,0,0,1,3'),
            ('631,0,0,0,10,0,0,0,3,5', '631,0,0,0,10,0,0,0,3,5'),
        ):
            with self.subTest(raw=raw):
                self.assertEqual(
                    management.validated({**base, 'event_filter': raw}, instance_catalogue=a2_cat)['event_filter'],
                    expected,
                )

        # Invalid selectors rejected cleanly
        for bad in (
            '36,0,0,2,1,0,0,0,0,0',        # invalid size_mode
            '36,0,0,0,0,0,0,0,0,0',        # group_size 0
            '36,0,0,0,6,0,0,0,0,0',        # group_size > 5 max_players for Deadmines
            '36,0,0,0,1,512,0,0,0,0',      # unused class 10 bit
            '36,0,0,0,1,0,0,81,0,0',       # max_level > 80
            '36,0,0,0,1,0,25,20,0,0',      # min_level > max_level
            '36,0,0,0,1,0,18,22,1,2',      # custom bounds combined with boss-relative mode
            '36,0,0,0,1,0,0,0,0,2',        # non-zero offset with custom mode 0
            '36,0,0,0,1,0,0,0,3,0',        # underleveled mode 3 requires offset >= 1
            '36,0,0,0,1,0,0,0,3,20',       # offset -20 on lvl 20 boss -> lvl 0
            '36,0,0,0,1,0,0,0,3,19;161',   # offset -19 on selected early boss Rhahk'zor lvl 19 -> lvl 0
            '631,0,0,0,10,0,0,0,1,2',      # lvl 83 boss within +-2 -> min 81 > 80 cap
            '36,0,0,0,1,0,0,0,0,0;167,167',# duplicate boss ID
            '36,0,0,0,1,0,0,0,0,0;999',    # boss not in Deadmines
            '999,0,0,0,1,0,0,0,0,0',       # unknown instance
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                management.validated({**base, 'event_filter': bad}, instance_catalogue=a2_cat)

        # Board boss checklist renders live in-progress boss_mask and earned state with Final boss marker
        rows = [
            dict(kind='character', guid=1, name='Hero', realm=2, running=1, totalKills=0),
            dict(kind='card', id=200, rule_kind='instance_clear', event_filter='36,0,0,1,1,1,0,0,1,2',
                 type='boss', title='Deadmines Solo', text='Clear all bosses solo.', icon='INV_Misc_Bandana_03',
                 goal=1, target=0, minutes=30, points=20, amount=0, player=None, assisted=None, credited=0,
                 available=1, retired=0),
            dict(kind='instance_run', id=200, instance_id=501, boss_mask=(1 << 0) | (1 << 3), completed=0),
            dict(kind='instance_boss_meta', map_id=36, difficulty=0, wing_id=0, encounter_id=161,
                 order_index=0, bit_index=0, name="Rhahk'zor", boss_role=0),
            dict(kind='instance_boss_meta', map_id=36, difficulty=0, wing_id=0, encounter_id=164,
                 order_index=3000, bit_index=3, name='Mr. Smite', boss_role=0),
            dict(kind='instance_boss_meta', map_id=36, difficulty=0, wing_id=0, encounter_id=167,
                 order_index=6000, bit_index=6, name='Edwin VanCleef', boss_role=1),
        ]
        board = chronicles.board_rows(rows, 2)
        crit = board['cards'][0]['criteria']
        self.assertEqual([(c['label'], c['done']) for c in crit], [
            ("Rhahk'zor", True),
            ('Mr. Smite', True),
            ('Edwin VanCleef (Final boss)', False),
        ])

        # A2 -> A3 sync validates instance_clear against A3's instanceCatalogue
        a2_defs = [
            dict(id=1, revision=1, title='Gone Fishing', objective='Catch a fish.', kind='fish', target=0,
                 goal=1, points=5, icon='INV_Misc_Fish_02', minutes=5, display_order=0, event_filter='', retired=False),
            dict(id=2, revision=1, title='Deadmines Solo', objective='Clear Deadmines solo.',
                 kind='instance_clear', target=0, goal=1, points=20, icon='INV_Misc_Bandana_03', minutes=30,
                 display_order=0, event_filter='36,0,0,1,1,1,0,0,1,2;167', retired=False),
            dict(id=3, revision=1, title='SM Library Duo', objective='Clear SM Library with 2.',
                 kind='instance_clear', target=0, goal=1, points=20, icon='INV_Misc_Book_09', minutes=30,
                 display_order=0, event_filter='189,0,165,0,2,0,0,0,2,2;447', retired=False),
        ]
        target = {'definitions': [a2_defs[0]], 'requests': [], 'instanceCatalogue': a3_cat}
        changes = chronicles_sync.plan({'definitions': a2_defs, 'requests': []}, target)
        self.assertEqual([c['id'] for c in changes], [2, 3])
        self.assertEqual(changes[0]['error'], '')
        self.assertIn('189', changes[1]['error'])
        self.assertEqual(chronicles_sync.category(a2_defs[1]), 'boss')

        with patch.dict('os.environ', {'JOURNEY_HUB_CHRONICLES_REALM': '3'}), \
                patch.object(chronicles_sync, 'read_catalogue', return_value={**target, 'realm': 3}), \
                patch.object(chronicles_sync, 'submit', return_value={'ok': True}) as mock_submit:
            bad_payload = dict(target=chronicles_sync.catalogue_version({**target, 'realm': 3}),
                               actions=changes[1]['actions'])
            with self.assertRaisesRegex(ValueError, '189'):
                chronicles_sync.incoming(bad_payload)
            mock_submit.assert_not_called()
            good_payload = dict(target=chronicles_sync.catalogue_version({**target, 'realm': 3}),
                                actions=changes[0]['actions'])
            self.assertEqual(chronicles_sync.incoming(good_payload), {'ok': True})
            mock_submit.assert_called_once()

    def test_meta_validation_groups_and_sync(self):
        import chronicles_management
        import chronicles_sync
        defs_by_id = {
            1: {'id': 1, 'kind': 'fish'},
            2: {'id': 2, 'kind': 'instance_clear'},
            3: {'id': 3, 'kind': 'instance_clear'},
            9: {'id': 9, 'kind': 'meta'},
        }
        groups_by_id = {1: {'id': 1, 'category': 'boss', 'title': 'The Expedition'}}
        # Valid Meta (All-of-N and Any-K-of-N) with group assignment
        ok = chronicles_management.validated(
            dict(action='create', title='Expedition Veteran', objective='Earn 2 expedition runs.',
                 icon='INV_Misc_Book_09', minutes=0, kind='meta', target=3, goal=2, points=50,
                 event_filter='3,2', group_id=1),
            definitions_by_id=defs_by_id, groups_by_id=groups_by_id,
        )
        self.assertEqual(ok['event_filter'], '2,3')
        self.assertEqual(ok['group_id'], 1)
        ok_any = chronicles_management.validated(
            dict(action='create', title='Expedition Novice', objective='Earn 1 of 2 runs.',
                 icon='INV_Misc_Book_09', minutes=0, kind='meta', target=3, goal=1, points=25,
                 event_filter='2,3', group_id=0),
            definitions_by_id=defs_by_id, groups_by_id=groups_by_id,
        )
        self.assertIsNone(ok_any['group_id'])
        # Invalid Metas: nested meta, unknown ID, duplicates, goal > count, self-ref, bad target
        for bad_payload, msg in (
            (dict(action='create', title='Bad', objective='Bad.', icon='INV_Misc_Book_09', minutes=0,
                  kind='meta', target=3, goal=1, points=10, event_filter='2,9'), 'depth-1'),
            (dict(action='create', title='Bad', objective='Bad.', icon='INV_Misc_Book_09', minutes=0,
                  kind='meta', target=3, goal=1, points=10, event_filter='2,99'), 'Unknown'),
            (dict(action='create', title='Bad', objective='Bad.', icon='INV_Misc_Book_09', minutes=0,
                  kind='meta', target=3, goal=1, points=10, event_filter='2,2'), 'Duplicate'),
            (dict(action='create', title='Bad', objective='Bad.', icon='INV_Misc_Book_09', minutes=0,
                  kind='meta', target=3, goal=3, points=10, event_filter='2,3'), 'exceeds'),
            (dict(action='edit', definition_id=9, expected_revision=1, title='Bad', objective='Bad.',
                  icon='INV_Misc_Book_09', minutes=0, kind='meta', target=3, goal=1, points=10,
                  event_filter='2,9'), 'itself'),
            (dict(action='create', title='Bad', objective='Bad.', icon='INV_Misc_Book_09', minutes=0,
                  kind='meta', target=9, goal=1, points=10, event_filter='2'), 'Unknown target'),
        ):
            with self.assertRaisesRegex(ValueError, msg):
                chronicles_management.validated(bad_payload, definitions_by_id=defs_by_id, groups_by_id=groups_by_id)

        # Group CRUD validation
        g_create = chronicles_management.validated(
            dict(action='group_create', category='boss', title='The Sunk Cost Fallacy',
                 subtitle='Repeatable mount farms', icon='Ability_Mount_Undeadhorse',
                 series_mode='chain', meta_definition_id=0, display_order=200),
            definitions_by_id=defs_by_id, groups_by_id=groups_by_id,
        )
        self.assertEqual((g_create['action'], g_create['kind'], g_create['target'], g_create['group_id']),
                         ('group_create', 'boss', 1, None))
        with self.assertRaisesRegex(ValueError, 'Meta-Achievement'):
            chronicles_management.validated(
                dict(action='group_create', category='boss', title='Bad Meta', series_mode='set',
                     meta_definition_id=2),
                definitions_by_id=defs_by_id, groups_by_id=groups_by_id,
            )
        g_reord = chronicles_management.validated(
            dict(action='group_reorder', category='boss', before=[1, 2], after=[2, 1])
        )
        self.assertEqual(g_reord['ordering'], '1,2:2,1')

        # A2 -> A3 sync: new group + new non-meta + new Meta linked to group
        a2_groups = [dict(id=1, category='boss', title='The Expedition', subtitle='Understaffed runs',
                          icon='INV_Misc_Pick_02', series_mode='set', meta_definition_id=3, display_order=100)]
        a2_defs = [
            dict(id=1, revision=1, title='Gone Fishing', objective='Catch a fish.', kind='fish', target=0,
                 goal=1, points=5, icon='INV_Misc_Fish_02', minutes=5, display_order=0, group_id=0, event_filter='', retired=False),
            dict(id=2, revision=1, title='Deadmines Trio', objective='Clear Deadmines with 3.', kind='fish', target=0,
                 goal=1, points=30, icon='INV_Misc_Pick_02', minutes=20, display_order=0, group_id=1, event_filter='', retired=False),
            dict(id=3, revision=1, title='Expedition Master', objective='Complete Expedition.', kind='meta', target=3,
                 goal=1, points=50, icon='INV_Misc_Book_09', minutes=0, display_order=0, group_id=1, event_filter='2', retired=False),
        ]
        target = {'realm': 3, 'definitions': [a2_defs[0]], 'groups': [], 'requests': []}
        pre, post, gdetails = chronicles_sync.group_plan({'groups': a2_groups}, target)
        self.assertEqual(len(pre), 1)
        self.assertEqual(pre[0]['meta_definition_id'], 0)
        self.assertEqual(len(post), 1)
        self.assertEqual(post[0]['meta_definition_id'], 3)
        changes = chronicles_sync.plan({'definitions': a2_defs, 'groups': a2_groups, 'requests': []}, target)
        self.assertEqual([(c['id'], c['error']) for c in changes], [(2, ''), (3, '')])
        self.assertEqual(chronicles_sync.category(a2_defs[2]), 'boss')

        batch_actions = pre + changes[0]['actions'] + changes[1]['actions'] + post
        with patch.dict('os.environ', {'JOURNEY_HUB_CHRONICLES_REALM': '3'}), \
                patch.object(chronicles_sync, 'read_catalogue', return_value=target), \
                patch.object(chronicles_sync, 'submit', return_value={'ok': True}) as mock_submit:
            payload = dict(target=chronicles_sync.catalogue_version(target), actions=batch_actions)
            self.assertEqual(chronicles_sync.incoming(payload), {'ok': True})
            mock_submit.assert_called_once()

    def test_crafted_item_validation_and_a3_sync(self):
        import chronicles_sync
        base = dict(action='create', title="It's like herding sheep", objective='Craft 10 Explosive Sheep.',
                    icon='Spell_Nature_Polymorph', minutes=0, kind='crafted_item', target=0, goal=10, points=15)
        a2_crafted = {'202': [4384, 4385], '333': [6218, 38912], '171': [118]}
        a3_crafted = {'202': [4384], '333': [6218, 38912], '171': [118]}

        # Valid single-item, Enchanting vellum scroll, and profession-wide (item=0)
        ok_single = management.validated({**base, 'event_filter': '202,4384'}, crafted_catalogue=a2_crafted)
        self.assertEqual(ok_single['event_filter'], '202,4384')
        ok_scroll = management.validated({**base, 'event_filter': '333,38912'}, crafted_catalogue=a2_crafted)
        self.assertEqual(ok_scroll['event_filter'], '333,38912')
        ok_any = management.validated({**base, 'event_filter': '202,0'}, crafted_catalogue=a2_crafted)
        self.assertEqual(ok_any['event_filter'], '202,0')

        # Gathering professions rejected
        for gathering in (182, 186, 393, 356):
            with self.assertRaises(ValueError):
                management.validated({**base, 'event_filter': f'{gathering},0'}, crafted_catalogue=a2_crafted)

        # Item not produced by the selected profession must be hard-rejected
        with self.assertRaisesRegex(ValueError, 'not crafted by Engineering'):
            management.validated({**base, 'event_filter': '202,6948'}, crafted_catalogue=a2_crafted)
        with self.assertRaisesRegex(ValueError, 'not crafted by Engineering'):
            management.validated({**base, 'event_filter': '202,118'}, crafted_catalogue=a2_crafted)
        # Malformed selectors rejected
        for bad in ('202', '202,4384;1', '202,abc', ''):
            with self.assertRaises(ValueError):
                management.validated({**base, 'event_filter': bad}, crafted_catalogue=a2_crafted)

        # A2 -> A3 sync: 4384 + profession-wide pass on A3, while 4385 (missing from A3 crafted catalogue) is flagged
        a2_defs = [
            dict(id=1, revision=1, title='Gone Fishing', objective='Catch a fish.', kind='fish', target=0,
                 goal=1, points=5, icon='INV_Misc_Fish_02', minutes=5, display_order=0, event_filter='', retired=False),
            dict(id=2, revision=1, title='Herding Sheep', objective='Craft 10 Explosive Sheep.',
                 kind='crafted_item', target=0, goal=10, points=15, icon='Spell_Nature_Polymorph', minutes=0,
                 display_order=0, event_filter='202,4384', retired=False),
            dict(id=3, revision=1, title='A2 Only Gadget', objective='Craft 4385.',
                 kind='crafted_item', target=0, goal=5, points=10, icon='INV_Misc_Gear_01', minutes=0,
                 display_order=0, event_filter='202,4385', retired=False),
        ]
        target = {'definitions': [a2_defs[0]], 'requests': [], 'craftedCatalogue': a3_crafted}
        changes = chronicles_sync.plan({'definitions': a2_defs, 'requests': []}, target)
        self.assertEqual([c['id'] for c in changes], [2, 3])
        self.assertEqual(changes[0]['error'], '')
        self.assertIn('4385', changes[1]['error'])
        self.assertEqual(chronicles_sync.category(a2_defs[1]), 'professions')

        # A3 incoming() receiver independently rejects non-A3 crafted item and accepts valid one
        with patch.dict('os.environ', {'JOURNEY_HUB_CHRONICLES_REALM': '3'}), \
                patch.object(chronicles_sync, 'read_catalogue', return_value={**target, 'realm': 3}), \
                patch.object(chronicles_sync, 'submit', return_value={'ok': True}) as mock_submit:
            bad_payload = dict(target=chronicles_sync.catalogue_version({**target, 'realm': 3}),
                               actions=changes[1]['actions'])
            with self.assertRaisesRegex(ValueError, '4385'):
                chronicles_sync.incoming(bad_payload, crafted_catalogue=a3_crafted)
            mock_submit.assert_not_called()
            good_payload = dict(target=chronicles_sync.catalogue_version({**target, 'realm': 3}),
                                actions=changes[0]['actions'])
            self.assertEqual(chronicles_sync.incoming(good_payload, crafted_catalogue=a3_crafted), {'ok': True})
            mock_submit.assert_called_once()





