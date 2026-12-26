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

    def test_inputs_and_spec(self):
        for query in [dict(page=-1),dict(sort='bad'),dict(hide_seasonal='no'),dict(id=0),dict(extra=1)]:
            with self.assertRaises(ValueError):
                self.fetch(**query)
        self.reader.assert_not_called()
        for path in PATHS:
            self.assertIn('200',build_spec()['paths'][path]['get']['responses'])
