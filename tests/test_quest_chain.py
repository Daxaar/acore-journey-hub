import unittest
from quest_chain import RelationshipIndex, QuestChainProvider, FIELDS, MAX_NODES, read_rows
from mysql_access import DatabaseError
from unittest.mock import patch
from types import SimpleNamespace

def q(i,**kw):
    row={k:0 for k in FIELDS}
    row.update(id=i,title='Quest '+str(i),min_level=1)
    row.update(kw)
    return ['quest']+[row[k] for k in FIELDS]

def character(name='Tester',guid=1,level=30,race=1,cls=1):
    return ['character',name,guid,level,race,cls]

class QuestChainTests(unittest.TestCase):
    def get(self,rows,selected,progress=()):
        idx=RelationshipIndex(rows)
        return idx.progress(idx.component(selected),[character(),*progress],['Tester'])
    def status(self,g,id):
        return next(n for n in g['nodes'] if n['id']==id)['progress'][0]
    def test_linear_reverse_and_suggestion(self):
        i=RelationshipIndex([q(1,reward_next=2),q(2,prev=1),q(3,prev=2)])
        graph=i.component(3)
        self.assertEqual(graph['total'],3)
        self.assertEqual([(e['source'],e['target'],e['kind']) for e in graph['edges']],[(1,2,'required'),(2,3,'required')])
        self.assertEqual(RelationshipIndex([q(1,reward_next=2),q(2)]).component(1)['edges'][0]['kind'],'suggested')
    def test_and_exclusive_negative_group(self):
        rows=[q(1,exclusive=-3),q(2,exclusive=-3),q(3,prev=1)]
        g=self.get(rows,3,[['rewarded',1,1,1]])
        self.assertEqual(next(n for n in g['nodes'] if n['id']==3)['gate'],'AND')
        self.assertEqual(self.status(g,3)['availability'],'blocked')
        self.assertEqual(self.status(self.get(rows,3,[['rewarded',1,1,1],['rewarded',1,2,1]]),3)['availability'],'candidate')
    def test_or_inbound_next(self):
        rows=[q(1,next=3),q(2,next=3),q(3)]
        g=self.get(rows,3,[['rewarded',1,2,1]])
        self.assertEqual(next(n for n in g['nodes'] if n['id']==3)['gate'],'OR')
        self.assertEqual(self.status(g,3)['availability'],'candidate')
    def test_breadcrumb_and_exclusion(self):
        rows=[q(1,breadcrumb=2),q(2),q(3,exclusive=4),q(4,exclusive=4)]
        self.assertEqual(self.status(self.get(rows,2,[['status',1,1,3]]),2)['availability'],'blocked')
        self.assertEqual(self.status(self.get(rows,4,[['rewarded',1,3,1]]),4)['availability'],'blocked')
        self.assertEqual(self.status(self.get(rows,2),2)['availability'],'candidate')
    def test_progress_and_race_class_restrictions(self):
        rows=[q(1,next=2),q(2,class_mask=2,race_mask=2,min_level=40)]
        g=self.get(rows,1,[['status',1,1,1],['rewarded',1,1,1]])
        self.assertEqual(self.status(g,1)['state'],'ready')
        self.assertEqual(self.status(g,2)['availability'],'blocked')
    def test_inactive_reward_and_repeatable(self):
        rows=[q(1,special=1,next=2),q(2)]
        g=self.get(rows,1,[['rewarded',1,1,0]])
        self.assertEqual(self.status(g,1)['state'],'missing')
        self.assertTrue(self.status(g,1)['previously_completed'])
        self.assertEqual(self.status(g,2)['availability'],'blocked')
        g=self.get(rows,1,[['rewarded',1,1,1]])
        self.assertEqual(self.status(g,1)['state'],'missing')
        self.assertEqual(self.status(g,1)['availability'],'unknown')
        self.assertEqual(self.status(g,2)['availability'],'candidate')
    def test_conditions_and_unknown(self):
        rows=[q(1),q(2),q(3),['condition',3,0,8,0,1,0,0,0,0],['condition',3,0,9,0,2,0,0,0,0]]
        self.assertEqual(self.status(self.get(rows,3,[['rewarded',1,1,1],['status',1,2,3]]),3)['availability'],'candidate')
        self.assertEqual(self.status(self.get(rows,3,[['rewarded',1,1,1],['status',1,2,1]]),3)['availability'],'blocked')
        self.assertEqual(self.status(self.get(rows+[['condition',3,1,-7,0,0,0,0,0,0]],3),3)['availability'],'unknown')
    def test_missing_cycle_and_bounds(self):
        i=RelationshipIndex([q(1,prev=2),q(2,prev=1),q(3,prev=999)])
        self.assertEqual(i.component(1)['total'],2)
        self.assertTrue(next(n for n in i.component(3)['nodes'] if n['id']==999)['missing'])
        i=RelationshipIndex([q(i,next=i+1 if i<MAX_NODES+2 else 0) for i in range(1,MAX_NODES+3)])
        g=i.component(1)
        self.assertTrue(g['truncated']); self.assertEqual(len(g['nodes']),MAX_NODES)
    def test_batched_queries_and_catalogue_cache(self):
        calls=[]
        def read(sql):
            calls.append(sql)
            return [q(1,next=2),q(2)] if len(calls)==1 else [character()]
        p=QuestChainProvider(read)
        p.get(1,['Tester']);p.get(2,['Tester'])
        self.assertEqual(len(calls),3)
        self.assertIn('s.quest IN (1,2)',calls[1])
        self.assertIn('r.quest IN (1,2)',calls[1])
        with self.assertRaises(ValueError):p.get(1,["bad;sql"])
        self.assertEqual(len(calls),3)
    def test_read_only_transport(self):
        with patch('quest_chain.subprocess.run',return_value=SimpleNamespace(returncode=0,stdout='{"kind":"meta","read_only":0}')):
            with self.assertRaises(DatabaseError):read_rows('SELECT 1')


class DiscoveryTests(unittest.TestCase):
    def test_defias_and_side_quest(self):
        ids = [65, 132, 135, 141, 142, 155, 166]
        rows = [q(65, min_level=14, level=18)]
        rows += [q(b, prev=a, reward_next=166 if b == 155 else 0)
                 for a, b in zip(ids, ids[1:])]
        rows.append(q(214, prev=155))
        discovery = RelationshipIndex(rows).discovery
        chain = discovery.for_quest(142)
        self.assertEqual(chain['layers'], [[i] for i in ids])
        self.assertEqual(chain['starts'], [dict(id=65, minimum=14, recommended=18)])
        self.assertEqual(chain['length'], 7)
        self.assertIsNone(discovery.for_quest(214))
        self.assertEqual(chain, RelationshipIndex(rows[::-1]).discovery.for_quest(166))
        self.assertTrue(any(e['target'] == 214 for e in chain['links']))

    def test_groups_and_missing_levels(self):
        rows = [q(188, exclusive=-193, next=208, min_level=0, level=-1),
                q(193, exclusive=-193), q(197, exclusive=-193), q(208),
                q(993), q(994, prev=993, exclusive=994), q(995, prev=993, exclusive=994)]
        index = RelationshipIndex(rows).discovery
        gate = index.for_quest(208)
        self.assertEqual(gate['required_groups'], [[188, 193, 197]])
        self.assertEqual(gate['layers'], [[188, 193, 197], [208]])
        self.assertEqual(gate['starts'][0], dict(id=188, minimum=None, recommended=None))
        self.assertEqual(index.for_quest(993)['alternatives'], [[994, 995]])

    def test_unlock_join_and_evidence(self):
        rows = [q(1, reward_next=5), q(2, prev=1), q(3, prev=2, next=9),
                q(4, prev=2), q(5, breadcrumb=3), q(6, prev=5, next=9),
                q(9), q(10, prev=9), ['condition', 10, 0, 8, 0, 6, 0, 0, 0, 0]]
        index = RelationshipIndex(rows).discovery
        self.assertEqual(index.for_quest(1)['length'], 2)
        self.assertEqual(index.for_quest(9)['length'], 2)
        self.assertTrue(index.for_quest(9)['uncertain'])
        self.assertEqual(index.links_by_quest[4][0]['source'], 2)
        self.assertEqual({e['kind'] for e in index.for_quest(5)['links']},
                         {'suggested', 'breadcrumb', 'required', 'condition'})
        link = next(e for e in index.for_quest(9)['links'] if e['source'] == 6 and e['target'] == 9)
        self.assertEqual((link['source_chain'], link['target_chain'], link['evidence']),
                         (5, 9, ['NextQuestID']))

    def test_cycle_missing_and_large_chains(self):
        rows = [q(1, prev=2), q(2, prev=1), q(3, prev=999), q(4, prev=3)]
        index = RelationshipIndex(rows).discovery
        self.assertEqual(index.for_quest(1)['unresolved'], [1, 2])
        self.assertFalse(index.for_quest(1)['starts'])
        self.assertTrue(index.for_quest(4)['uncertain'])
        rows = [q(i, prev=i-1) for i in range(1, MAX_NODES+5)]
        provider = QuestChainProvider(lambda sql: rows)
        self.assertTrue(provider.get(1)['truncated'])
        index = provider.catalogue().discovery
        self.assertIs(index, provider.catalogue().discovery)
        self.assertEqual(index.for_quest(1)['length'], MAX_NODES+4)

    def test_and_required_fork_keeps_predecessor(self):
        base = [q(10), q(11, prev=10, exclusive=-11), q(12, prev=10, exclusive=-11), q(13, prev=11)]
        for rows in (base, [q(10, reward_next=11), *base[1:]]):
            index = RelationshipIndex(rows).discovery
            chain = index.for_quest(10)
            self.assertIsNotNone(chain)
            self.assertEqual(chain['id'], 10)
            self.assertEqual(chain['layers'], [[10], [11, 12], [13]])
            self.assertEqual(chain['required_groups'], [[11, 12]])
            self.assertEqual([s['id'] for s in chain['starts']], [10])
            self.assertFalse(chain['uncertain'])
            self.assertEqual(index.parents[11], frozenset({10}))
            self.assertEqual(index.parents[12], frozenset({10}))
            self.assertEqual(index.parents[13], frozenset({11, 12}))

    def test_truncated_component_prioritises_chain_members(self):
        # Hub quest 1 unlocks 205 low-ID standalone quests plus a 5-step high-ID chain.
        rows = [q(1)] + [q(i, prev=1) for i in range(2, MAX_NODES + 7)]
        rows += [q(500, prev=1), q(501, prev=500), q(502, prev=501), q(503, prev=502), q(504, prev=503)]
        graph = RelationshipIndex(rows).component(500)
        self.assertTrue(graph['truncated'])
        self.assertEqual(len(graph['nodes']), MAX_NODES)
        visible_ids = {n['id'] for n in graph['nodes']}
        self.assertTrue({500, 501, 502, 503, 504} <= visible_ids)
