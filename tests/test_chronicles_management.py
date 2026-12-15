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
