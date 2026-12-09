import unittest
from crafted_pricing import estimate, drop_multiplier
class CraftedPricingTests(unittest.TestCase):
    def test_recursive_materials_and_rarity(self):
        recipes={1:[dict(spell=1,quantity=1,reagents=[(2,4)])],2:[dict(spell=2,quantity=1,reagents=[(3,2)])]}
        result=estimate(recipes,{1},{3:100},{},{},{1:[1.35],2:[1]}, {})
        self.assertEqual(result[1]['materials'],920)
        self.assertEqual(result[1]['value'],1429)
    def test_missing_and_cycles(self):
        self.assertEqual(estimate({1:[dict(spell=1,quantity=1,reagents=[(1,1)])]},{1},{},{},{},{},{}),{})
    def test_alternative_sources_and_bounded_drop(self):
        self.assertLessEqual(drop_multiplier(.001,raid=True),2.5)
        self.assertEqual(drop_multiplier(0),1)
        x=estimate({1:[dict(spell=1,quantity=1,reagents=[(2,1)])]},{1},{2:100},{},{},{1:[2.5,1]}, {})
        self.assertEqual(x[1]['scarcity'],1)
