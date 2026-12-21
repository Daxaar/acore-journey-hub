"""OpenAPI 3.0.3 spec, zero-CDN /api/docs explorer, and character-independent profession recipe API."""
import json
from http.server import ThreadingHTTPServer
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import dashboard
import openapi_spec
from mysql_access import DatabaseError
from professions import SkillsProvider, catalogue_recipes
from test_support import fixture_cache


def _ability(**values):
    return {
        'race': 0, 'class': 0, 'exclude_race': 0, 'exclude_class': 0,
        'required': 1, 'acquire': 0, 'superseded': 0, 'gray': 55, 'yellow': 15,
        **values,
    }


def _recipe(spell, name, **values):
    return {
        'id': spell, 'name': name, 'rank': '', 'description': '', 'base': [0, 0, 0],
        'icon': 'trade_blacksmithing', 'outputs': [], 'reagents': [[2835, 2]],
        'tools': [], 'tool_categories': [], 'focus': 0, 'abilities': [_ability()],
        **values,
    }


META = {
    'skills': {
        '164': {'id': 164, 'name': 'Blacksmithing', 'category': 11, 'description': 'Smithing', 'icon': 'trade_blacksmithing'},
        '333': {'id': 333, 'name': 'Enchanting', 'category': 11, 'description': 'Enchanting', 'icon': 'trade_engraving'},
        '182': {'id': 182, 'name': 'Herbalism', 'category': 11, 'description': 'Herbalism', 'icon': 'trade_herbalism'},
    },
    'recipes': {
        '164': {
            '7001': _recipe(7001, 'Heavy Copper Chest', outputs=[{'id': 9001, 'minimum': 1, 'maximum': 1}], abilities=[_ability(required=40)]),
            '7002': _recipe(7002, 'Crafted Plate Boots', outputs=[{'id': 9002, 'minimum': 1, 'maximum': 1}], abilities=[_ability(required=120)]),
            '7003': _recipe(7003, 'Copper Grinding Stone', outputs=[{'id': 9003, 'minimum': 1, 'maximum': 1}], abilities=[_ability(required=10)]),
            '7004': _recipe(7004, 'Non-Chronicles Utility Spell', outputs=[], abilities=[_ability(required=5)]),
        },
        '333': {
            '7418': _recipe(7418, 'Enchant Bracer - Minor Health', outputs=[], abilities=[_ability(required=1)]),
        },
    },
    'items': {
        '2835': {'id': 2835, 'name': 'Rough Stone', 'icon': 'inv_stone_06'},
        '9001': {'id': 9001, 'name': 'Gleaming Breastplate', 'class': 4, 'subclass': 4, 'slot': 5, 'quality': 2, 'icon': 'inv_chest_plate01'},
        '9002': {'id': 9002, 'name': 'Epic Greaves of Testing', 'class': 4, 'subclass': 4, 'slot': 8, 'quality': 4, 'icon': 'inv_boots_plate_01'},
        '9003': {'id': 9003, 'name': 'Rough Stone', 'class': 7, 'subclass': 0, 'slot': 0, 'quality': 1, 'icon': 'inv_stone_06'},
    },
    'tool_categories': {},
    'focuses': {},
}

CHRONICLES_CATALOGUE = {
    7001: {'skill': 164, 'mask': 1 << 0, 'name': 'Heavy Copper Chest'},        # Trainer
    7002: {'skill': 164, 'mask': (1 << 1) | (1 << 8), 'name': 'Crafted Plate Boots'},  # Vendor + World drop
    7003: {'skill': 164, 'mask': 1 << 1, 'name': 'Copper Grinding Stone'},     # Vendor
    7099: {'skill': 164, 'mask': 1 << 1, 'name': 'Fallback Vendor Spell'},     # Only in recipe_catalogue
    7418: {'skill': 333, 'mask': 1 << 0, 'name': 'Enchant Bracer - Minor Health'},
}


class RecipeCatalogueUnitTests(unittest.TestCase):
    def test_categorised_order_search_outputs_and_filters(self):
        recipes = catalogue_recipes(META, 164, recipe_catalogue=CHRONICLES_CATALOGUE, source_code=0)
        # Other comes first (same order as Professions tab: group != 'Other' False before True),
        # then alphabetical groups: Materials & parts, Plate.
        self.assertEqual([r['id'] for r in recipes], [7099, 7003, 7001, 7002])
        self.assertEqual([r['group'] for r in recipes], ['Other', 'Materials & parts', 'Plate', 'Plate'])
        # Fallback recipe from recipe_catalogue without profession-metadata.json entry is preserved
        self.assertEqual(recipes[0]['name'], 'Fallback Vendor Spell')
        self.assertEqual(recipes[0]['sources'], [2])
        self.assertEqual(recipes[0]['source_labels'], ['Vendor'])
        # Non-Chronicles spell 7004 is excluded when source_code is specified
        self.assertNotIn(7004, [r['id'] for r in recipes])

        # Source filter: Vendor (code 2)
        vendor = catalogue_recipes(META, 164, recipe_catalogue=CHRONICLES_CATALOGUE, source_code=2)
        self.assertEqual([r['id'] for r in vendor], [7099, 7003, 7002])

        # Search matches crafted output item name even when different from spell name
        by_output = catalogue_recipes(META, 164, recipe_catalogue=CHRONICLES_CATALOGUE, source_code=0, query='gleaming breastplate')
        self.assertEqual([r['id'] for r in by_output], [7001])

        # Search matches spell ID
        by_id = catalogue_recipes(META, 164, recipe_catalogue=CHRONICLES_CATALOGUE, source_code=0, query='7002')
        self.assertEqual([r['id'] for r in by_id], [7002])

        # Quality + slot + group filters
        epic = catalogue_recipes(META, 164, recipe_catalogue=CHRONICLES_CATALOGUE, source_code=0, quality=4)
        self.assertEqual([r['id'] for r in epic], [7002])
        feet = catalogue_recipes(META, 164, recipe_catalogue=CHRONICLES_CATALOGUE, source_code=0, slot=8)
        self.assertEqual([r['id'] for r in feet], [7002])
        plate = catalogue_recipes(META, 164, recipe_catalogue=CHRONICLES_CATALOGUE, source_code=0, group='plate')
        self.assertEqual([r['id'] for r in plate], [7001, 7002])

        # Enchanting spell with no crafted output remains searchable by spell name
        ench = catalogue_recipes(META, 333, recipe_catalogue=CHRONICLES_CATALOGUE, source_code=0, query='minor health')
        self.assertEqual([r['id'] for r in ench], [7418])

    def test_without_source_returns_all_metadata_recipes_annotated(self):
        recipes = catalogue_recipes(META, 164, recipe_catalogue=CHRONICLES_CATALOGUE)
        by_id = {r['id']: r for r in recipes}
        self.assertEqual(set(by_id), {7001, 7002, 7003, 7004})
        self.assertTrue(by_id[7001]['chronicles_eligible'])
        self.assertFalse(by_id[7004]['chronicles_eligible'])
        self.assertEqual(by_id[7002]['sources'], [2, 9])

    def test_validation_errors(self):
        with self.assertRaises(ValueError):
            catalogue_recipes(META, 164, recipe_catalogue=CHRONICLES_CATALOGUE, source_code=99)
        with self.assertRaises(DatabaseError):
            catalogue_recipes(META, 164, recipe_catalogue=None, source_code=2)
        with self.assertRaises(ValueError):
            catalogue_recipes(META, 164, quality=9)
        with self.assertRaises(ValueError):
            catalogue_recipes(META, 164, slot=99)

    def test_provider_caches_chronicles_catalogue_and_never_touches_character_db(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'assets').mkdir()
            (root / 'assets' / 'profession-metadata.json').write_text(json.dumps(META))
            loader_calls = []

            def fail_reader(sql):
                raise AssertionError('Character DB should not be queried: ' + sql)

            def loader():
                loader_calls.append(1)
                return CHRONICLES_CATALOGUE

            provider = SkillsProvider(root, fail_reader)
            first = provider.recipes_catalogue(164, source_code=2, chronicles_loader=loader)
            second = provider.recipes_catalogue(164, source_code=1, chronicles_loader=loader)
            self.assertEqual(len(loader_calls), 1)
            self.assertEqual(first['total_count'], 3)
            self.assertEqual(second['total_count'], 1)


class OpenApiAndHttpTests(unittest.TestCase):
    def test_openapi_spec_structure_and_zero_cdn_docs(self):
        spec = openapi_spec.build_spec('http://127.0.0.1:8765', version='0.1.24')
        self.assertEqual(spec['openapi'], '3.0.3')
        self.assertEqual(spec['servers'][0]['url'], 'http://127.0.0.1:8765')
        for route in ('/api/openapi.json', '/api/server-identity', '/api/capabilities',
                      '/api/professions/catalog', '/api/professions/recipes'):
            self.assertIn(route, spec['paths'])
        params = {p['name'] for p in spec['paths']['/api/professions/recipes']['get']['parameters']}
        self.assertEqual(params, {'skill', 'source', 'q', 'group', 'slot', 'quality'})
        for schema in ('ErrorResponse', 'ProfessionsCatalogResponse', 'RecipeCatalogueResponse', 'RecipeSummary'):
            self.assertIn(schema, spec['components']['schemas'])

        # Verify zero-CDN and CSP safety (no external URLs or inline scripts/styles)
        root = Path(__file__).resolve().parents[1]
        html = (root / 'static' / 'api-docs.html').read_text(encoding='utf-8')
        self.assertNotIn('http://', html)
        self.assertNotIn('https://', html)
        self.assertNotIn('<style', html)
        self.assertIn('/api-docs.js', html)

    def test_http_endpoints_openapi_docs_and_recipe_catalogue(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'assets').mkdir()
            (root / 'assets' / 'profession-metadata.json').write_text(json.dumps(META))
            provider = SkillsProvider(root, lambda sql: [])

            with patch('dashboard.SkillsProvider', lambda: provider), \
                 patch('chronicles.realm_id', lambda: 2), \
                 patch('chronicles_management.read_recipe_catalogue_entries', lambda: CHRONICLES_CATALOGUE):
                server = ThreadingHTTPServer(('127.0.0.1', 0), dashboard.handler(fixture_cache(reader=lambda names: []), 0))
                server.RequestHandlerClass = dashboard.handler(fixture_cache(reader=lambda names: []), server.server_port)
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                base = f'http://127.0.0.1:{server.server_port}'
                try:
                    spec = json.load(urlopen(base + '/api/openapi.json'))
                    self.assertEqual(spec['openapi'], '3.0.3')
                    self.assertEqual(spec['servers'][0]['url'], base)

                    docs_resp = urlopen(base + '/api/docs')
                    self.assertEqual(docs_resp.status, 200)
                    self.assertIn(b'AzerothCore Journey Hub API', docs_resp.read())

                    for asset in ('/api-docs.js', '/api-docs.css', '/recipe-list.js', '/recipe-list.css', '/chronicles-recipe-picker.js'):
                        self.assertEqual(urlopen(base + asset).status, 200)

                    catalog = json.load(urlopen(base + '/api/professions/catalog'))
                    self.assertTrue(catalog['chronicles_available'])
                    self.assertEqual(len(catalog['available_sources']), 14)
                    self.assertIn(164, [p['id'] for p in catalog['professions']])

                    vendor = json.load(urlopen(base + '/api/professions/recipes?skill=164&source=2'))
                    self.assertEqual(vendor['skill']['name'], 'Blacksmithing')
                    self.assertEqual(vendor['filters']['source_label'], 'Vendor')
                    self.assertEqual([r['spell_id'] for r in vendor['recipes']], [7099, 7003, 7002])

                    epic = json.load(urlopen(base + '/api/professions/recipes?skill=164&source=0&quality=4'))
                    self.assertEqual([r['spell_id'] for r in epic['recipes']], [7002])

                    for bad in (
                        '/api/professions/catalog?extra=1',
                        '/api/professions/recipes',
                        '/api/professions/recipes?skill=abc',
                        '/api/professions/recipes?skill=164&unknown=1',
                        '/api/professions/recipes?skill=164&source=99',
                        '/api/professions/recipes?skill=164&quality=9',
                    ):
                        with self.assertRaises(HTTPError) as ctx:
                            urlopen(base + bad)
                        self.assertEqual(ctx.exception.code, 400, bad)
                finally:
                    server.shutdown()
                    server.server_close()
                    thread.join()


if __name__ == '__main__':
    unittest.main()
