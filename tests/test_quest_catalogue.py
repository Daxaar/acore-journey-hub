import unittest
from unittest.mock import Mock
from quest_chain import QuestChainProvider, FIELDS
from quest_catalogue import Catalogue, PATHS
from openapi_spec import build_spec


def quest(i, **values):
    fields = dict.fromkeys(FIELDS, 0)
    fields.update(id=i, title=f'Quest {i}', level=8, min_level=3)
    fields.update(values)
    return ['quest', *fields.values()]


class CatalogueTests(unittest.TestCase):
    def setUp(self):
        self.rows = [quest(1), quest(2, prev=1, title='Middle', reward_next=4),
                     quest(3, prev=2), quest(4), quest(5, prev=4), ['seasonal', 5],
                     quest(6, sort=-22, special=1), quest(7), quest(8, prev=7)]
        self.reader = Mock(return_value=self.rows)
        self.provider = QuestChainProvider(self.reader)

    def fetch(self, chains=True, **kwargs):
        return Catalogue(self.provider, PATHS[int(chains)], {k:[str(v)] for k,v in kwargs.items()},
                         ['Amber', 'Blue']).get()

    def test_faction_routes_and_character_filters(self):
        self.rows = [quest(1, race_mask=2, next=3, exclusive=5),
                     quest(2, race_mask=1, next=3, exclusive=5), quest(3),
                     quest(4, prev=1), quest(5, prev=4), quest(6, class_mask=2),
                     quest(7, race_mask=4), quest(8, reward_next=1)]
        def read(sql):
            if 'quest_template' in sql:
                return self.rows
            race = 1 if '416d626572' in sql else 2
            return [['character',1,race,1], ['reward',1,1], ['reward',2,1], ['status',3,3]]
        self.reader.side_effect = read
        self.assertEqual(self.fetch(False)['total'],8)
        self.assertEqual(self.fetch(False,id=5)['item']['quest_side'],'horde')
        self.assertIsNone(self.fetch(False,id=3)['item']['quest_side'])
        self.assertEqual(self.fetch(False,faction='alliance')['total'],5)
        self.assertEqual(self.fetch(False,faction='horde')['total'],6)
        for state, ids in [('all',[2,3,8]), ('completed',[2]), ('not_started',[8]),
                           ('in_progress',[3]), ('incomplete',[3,8])]:
            result = self.fetch(False,name='Amber',progress=state,faction='horde')
            self.assertEqual(result['faction'],'alliance')
            self.assertEqual([q['id'] for q in result['items']],ids)
        self.assertEqual(self.fetch(name='Amber',q=1)['total'],0)
        self.assertEqual(self.fetch(False,name='Blue',q=5)['total'],1)
        self.assertEqual(self.fetch(False,name='Blue')['faction'],'horde')
        with self.assertRaises(LookupError):
            self.fetch(False,name='Amber',id=4)
        self.assertFalse(self.fetch(False,name='Amber',id=8)['links'])
        chain = self.fetch(name='Amber',id=2)['item']
        self.assertEqual((chain['length'],chain['completed'],chain['quest_side']),(2,1,'alliance'))
        self.assertEqual(self.fetch(False)['total'],8)
        with self.assertRaises(ValueError):
            self.fetch(faction='invalid')
        for path in PATHS:
            params=build_spec()['paths'][path]['get']['parameters']
            self.assertEqual(next(p for p in params if p['name']=='faction')['schema']['default'],'both')

    def test_conditions_and_required_group(self):
        self.rows[:] = [quest(1,exclusive=-1),quest(2,exclusive=-1,race_mask=2),
                     quest(3,prev=1),quest(4),quest(5),
                     ['condition',4,0,6,0,67,0,0,0,0],
                     ['condition',5,0,6,0,67,0,0,0,0],
                     ['condition',5,1,16,0,1,0,0,0,0]]
        self.assertEqual([q['id'] for q in self.fetch(False,faction='alliance')['items']],[1,5])
        self.assertEqual(self.fetch(False,id=4)['item']['quest_side'],'horde')

    def test_minimum_sort(self):
        self.rows[0] = quest(1, min_level=10)
        self.rows[3] = quest(4, min_level=0)
        self.assertEqual([x['id'] for x in self.fetch(sort='minimum')['items']], [7, 1, 4])
        quests = self.fetch(False, sort='minimum')['items']
        self.assertEqual([x['id'] for x in quests], [2, 3, 5, 6, 7, 8, 1, 4])

    def test_search_sort_and_detail(self):
        hit = self.fetch(q='middle')['items'][0]
        self.assertEqual((hit['id'],hit['length'],hit['match']['id']), (1,3,2))
        self.assertEqual([x['id'] for x in self.fetch(sort='shortest')['items']], [4,7,1])
        self.assertEqual(self.fetch(sort='longest')['items'][0]['id'], 1)
        self.assertEqual(len(self.fetch(id=1,q='Middle')['item']['layers']), 3)
        self.assertTrue(any(e['target_chain']==4 for e in self.fetch(id=1)['links']))
        self.assertEqual(self.fetch(False,q='2')['items'][0]['chain_id'], 1)

    def test_seasonal_and_mixed_paths(self):
        self.assertEqual(self.fetch(hide_seasonal=1)['total'], 2)
        self.assertEqual(self.fetch(False,hide_seasonal=1)['total'], 5)
        self.assertFalse(any(e['target_chain']==4 for e in self.fetch(id=1,hide_seasonal=1)['links']))
        for chains, i in [(True,4),(False,4),(False,6)]:
            with self.assertRaises(LookupError):
                self.fetch(chains,id=i,hide_seasonal=1)
        self.assertEqual(self.fetch()['total'], 3)

    def test_unused_and_text_markers(self):
        self.rows[0] = quest(1, title='<unused> placeholder')
        self.rows[1] = quest(2, prev=1, title='Example <TxT>')
        self.assertEqual(self.fetch(False)['total'], 6)
        self.assertEqual(self.fetch()['total'], 2)
        self.assertIsNone(self.fetch(False, id=3)['item']['chain_id'])

    def test_excluded_titles(self):
        self.rows[2] = quest(3, prev=2, title=' <nYi> Old')
        self.rows[3] = quest(4, title='<DEPRECATED> Old')
        self.assertEqual(self.fetch(False)['total'], 6)
        self.assertEqual(self.fetch(False, q='Old')['total'], 0)
        self.assertEqual(self.fetch(id=1)['item']['length'], 2)
        self.assertIsNone(self.fetch(False, id=5)['item']['chain_id'])
        with self.assertRaises(LookupError):
            self.fetch(False, id=3)

    def test_level_ranges(self):
        self.rows[1] = quest(2, prev=1, min_level=5, level=10)
        self.rows[6] = quest(6, min_level=0, level=-1)
        self.assertEqual(self.fetch(False, minimum_from=5, recommended_to=10)['total'], 1)
        self.assertEqual(self.fetch(False, recommended_to=8)['total'], 6)
        self.assertEqual(self.fetch(q=2, minimum_to=3, recommended_from=8)['total'], 1)
        self.assertEqual(self.fetch(q=2, minimum_from=4)['total'], 0)
        self.assertEqual(self.fetch(id=1, minimum_from=4)['item']['length'], 3)

    def test_inputs_and_spec(self):
        for query in [dict(minimum_from=0), dict(recommended_to=256), dict(minimum_to='bad'),
                      dict(recommended_from=10, recommended_to=9), dict(page=-1),dict(sort='bad'),dict(hide_seasonal='no'),dict(id=0),dict(q='x'*101),dict(extra=1)]:
            with self.assertRaises(ValueError):
                self.fetch(**query)
        self.reader.assert_not_called()
        for path in PATHS:
            self.assertIn('200',build_spec()['paths'][path]['get']['responses'])

    def test_access_precedes_all_reads(self):
        with self.assertRaises(PermissionError):
            self.fetch(name='Other')
        with self.assertRaises(ValueError):
            self.fetch(progress='incomplete')
        self.reader.assert_not_called()

    def test_switch_filters_and_unavailable(self):
        from mysql_access import DatabaseError
        def read(sql):
            if 'quest_template' in sql:
                return self.rows
            if '416d626572' in sql:
                return [['character',1,1,1],['reward',1,1],['status',2,1],['reward',4,0]]
            return [['character',2,2,1],['reward',1,1],['reward',2,1],['reward',3,1]]
        self.reader.side_effect = read
        self.assertEqual(self.fetch(name='Amber',id=1)['item']['completed'],1)
        self.assertEqual(self.fetch(name='Blue',id=1)['item']['completed'],3)
        for value,total in [('all',3),('not_started',1),('in_progress',1),('incomplete',2),('completed',0)]:
            self.assertEqual(self.fetch(name='Amber',progress=value)['total'],total)
        self.assertEqual(self.fetch(False,name='Amber',progress='completed')['total'],1)
        self.assertEqual(self.fetch(False,name='Amber',id=6)['item']['progress'],'unknown')
        self.assertEqual(self.fetch(name='Amber',id=1)['history_available'], True)
        self.assertIsNone(self.fetch(id=1)['history_available'])
        self.reader.side_effect = DatabaseError('not available')
        detail = self.fetch(name='Amber',id=1)
        self.assertIsNone(detail['item']['completed'])
        self.assertFalse(detail['history_available'])
        self.assertFalse(self.fetch(False, name='Amber', id=1)['history_available'])
        self.assertFalse(self.fetch(name='Amber')['history_available'])
        self.assertEqual(self.fetch(name='Amber',progress='incomplete')['total'],0)

    def test_choices_and_required_groups(self):
        self.rows = [quest(1),quest(2,prev=1,exclusive=2),quest(3,prev=1,exclusive=2),
                     quest(4,exclusive=-4,next=6),quest(5,exclusive=-4,next=6),quest(6)]
        self.reader.side_effect=lambda sql:self.rows if 'quest_template' in sql else [
            ['character',1,1,1], *[['reward',i,1] for i in [1,2,4,6]]]
        item=self.fetch(name='Amber',id=1)['item']
        self.assertEqual((item['progress'],item['completed'],item['length'],item['untaken']),
                         ('completed',2,3,[3]))
        self.assertEqual(self.fetch(name='Amber',id=4)['item']['progress'],'in_progress')

    def test_paging_and_realm_isolation(self):
        self.rows = [quest(i) for i in range(1, 81)]
        self.reader.side_effect = lambda sql: self.rows if 'quest_template' in sql else [
            ['character', 1, 1, 1], *[['reward', i, 1] for i in range(2, 81, 2)]]
        page = self.fetch(False, name='Amber', progress='completed', page=1)
        self.assertEqual((page['total'], len(page['items'])), (40, 10))
        self.assertTrue(all(item['id'] % 2 == 0 for item in page['items']))
        other = QuestChainProvider(lambda sql: [quest(2, title='Other')] if 'quest_template' in sql
                                   else [['character', 1, 1, 1]])
        data = Catalogue(other, PATHS[0], {'name':['Amber'],'id':['2']}, ['Amber']).get()['item']
        self.assertEqual((data['title'], data['progress']), ('Other', 'not_started'))
        self.assertEqual(self.fetch(False, name='Amber', id=2)['item']['progress'], 'completed')

    def test_resettable_choices_and_duplicate_evidence(self):
        self.rows = [quest(1, reward_next=2), quest(2, prev=1, exclusive=2, special=1),
                     quest(3, prev=1, exclusive=2, special=1)]
        self.reader.side_effect = lambda sql: self.rows if 'quest_template' in sql else [
            ['character',1,1,1], ['reward',1,1], ['reward',2,1]]
        detail = self.fetch(name='Amber', id=1)
        self.assertEqual(detail['item']['progress'], 'unknown')
        self.assertFalse(any(e['kind']=='suggested' for e in detail['links']))
        for flag in (4096, 32768):
            self.rows = [quest(1), quest(2, prev=1, exclusive=2, flags=flag),
                         quest(3, prev=1, exclusive=2, flags=flag)]
            self.provider = QuestChainProvider(self.reader)
            self.assertEqual(self.fetch(name='Amber', id=1)['item']['progress'], 'unknown')

    def test_choice_downstream_propagation_and_convergence(self):
        self.rows = [quest(1), quest(2, prev=1, exclusive=2), quest(3, prev=1, exclusive=2),
                     quest(20, prev=2), quest(30, prev=3), quest(300, prev=30)]
        self.reader.side_effect = lambda sql: self.rows if 'quest_template' in sql else [
            ['character', 1, 1, 1], ['reward', 1, 1], ['reward', 2, 1], ['reward', 20, 1]]
        item = self.fetch(name='Amber', id=1)['item']
        self.assertEqual((item['progress'], item['completed'], item['length'], item['untaken']),
                         ('completed', 3, 6, [3, 30, 300]))

        # Convergence join after exclusive choice stays required until handed in.
        self.rows = [quest(1), quest(2, prev=1, exclusive=2, next=4),
                     quest(3, prev=1, exclusive=2, next=4), quest(4)]
        self.provider = QuestChainProvider(self.reader)
        self.reader.side_effect = lambda sql: self.rows if 'quest_template' in sql else [
            ['character', 1, 1, 1], ['reward', 1, 1], ['reward', 2, 1]]
        partial = self.fetch(name='Amber', id=1)['item']
        self.assertEqual((partial['progress'], partial['completed'], partial['untaken']),
                         ('in_progress', 2, [3]))
        self.reader.side_effect = lambda sql: self.rows if 'quest_template' in sql else [
            ['character', 1, 1, 1], ['reward', 1, 1], ['reward', 2, 1], ['reward', 4, 1]]
        done = self.fetch(name='Amber', id=1)['item']
        self.assertEqual((done['progress'], done['completed'], done['untaken']),
                         ('completed', 3, [3]))

    def test_failed_active_and_unknown_status_codes(self):
        self.rows = [quest(1), quest(2, prev=1), quest(3), quest(4, prev=3)]
        self.reader.side_effect = lambda sql: self.rows if 'quest_template' in sql else [
            ['character', 1, 1, 1], ['status', 1, 5], ['status', 3, 2]]
        self.assertEqual(self.fetch(False, name='Amber', id=1)['item']['progress'], 'in_progress')
        self.assertEqual(self.fetch(name='Amber', id=1)['item']['progress'], 'in_progress')
        self.assertEqual([x['id'] for x in self.fetch(name='Amber', progress='in_progress')['items']], [1])
        self.assertEqual([x['id'] for x in self.fetch(name='Amber', progress='incomplete')['items']], [1])
        self.assertEqual(self.fetch(False, name='Amber', id=3)['item']['progress'], 'unknown')
        self.assertEqual(self.fetch(name='Amber', id=3)['item']['progress'], 'unknown')

    def test_defensive_none_levels(self):
        self.rows[:] = [quest(1, min_level=None, level=None)]
        item = self.fetch(False, id=1)['item']
        self.assertIsNone(item['minimum'])
        self.assertIsNone(item['recommended'])
