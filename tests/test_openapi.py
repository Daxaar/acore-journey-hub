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
from quest_chain import QuestChainProvider, FIELDS as QUEST_FIELDS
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
                      '/api/professions/catalog', '/api/professions/recipes', '/api/professions/crafted-items',
                      '/api/chronicles', '/api/chronicles/groups',
                      '/api/chronicles/instances', '/api/chronicles/instance-bosses'):
            self.assertIn(route, spec['paths'])
        chron_params = {p['name'] for p in spec['paths']['/api/chronicles']['get']['parameters']}
        self.assertEqual(chron_params, {'name'})
        params = {p['name'] for p in spec['paths']['/api/professions/recipes']['get']['parameters']}
        self.assertEqual(params, {'skill', 'source', 'q', 'group', 'slot', 'quality'})
        crafted_params = {p['name'] for p in spec['paths']['/api/professions/crafted-items']['get']['parameters']}
        self.assertEqual(crafted_params, {'skill', 'q', 'group', 'quality'})
        inst_params = {p['name'] for p in spec['paths']['/api/chronicles/instances']['get']['parameters']}
        self.assertEqual(inst_params, {'expansion', 'type', 'q'})
        boss_params = {p['name'] for p in spec['paths']['/api/chronicles/instance-bosses']['get']['parameters']}
        self.assertEqual(boss_params, {'map_id', 'difficulty', 'wing_id'})
        for schema in ('ErrorResponse', 'ProfessionsCatalogResponse', 'RecipeCatalogueResponse', 'RecipeSummary',
                       'CraftedItemRecipeRef', 'CraftedItemSummary', 'CraftedItemsResponse',
                       'ChroniclesBoardResponse', 'ChroniclesCard', 'ChroniclesCriterion',
                       'ChroniclesProfessionSummary', 'ChroniclesInstanceGroupSummary',
                       'InstanceCatalogueResponse', 'InstanceSummary', 'InstanceBossesResponse', 'InstanceBossSummary',
                       'QuestEntry', 'QuestPath', 'QuestLink', 'QuestCatalogueResponse', 'QuestChainsResponse'):
            self.assertIn(schema, spec['components']['schemas'])
        card_props = spec['components']['schemas']['ChroniclesCard']['properties']
        self.assertIn('profession_id', card_props)
        self.assertIn('profession_name', card_props)
        self.assertIn('instance_group_id', card_props)
        self.assertIn('instance_group_name', card_props)
        board_props = spec['components']['schemas']['ChroniclesBoardResponse']['properties']
        self.assertIn('professions', board_props)
        self.assertIn('instance_groups', board_props)

        # Verify Quest discovery OpenAPI parameter descriptions, examples, and response schemas
        expected_quest_params = {
            'name', 'faction', 'minimum_from', 'minimum_to', 'recommended_from', 'recommended_to',
            'progress', 'q', 'id', 'class', 'page', 'sort', 'hide_seasonal',
        }
        for route in ('/api/quest-catalogue', '/api/quest-chains'):
            qparams = spec['paths'][route]['get']['parameters']
            self.assertEqual({p['name'] for p in qparams}, expected_quest_params)
            for p in qparams:
                self.assertTrue(p.get('description'), f'{route} param {p["name"]} missing description')
                self.assertIn('example', p, f'{route} param {p["name"]} missing example')
                self.assertNotIn('description', p['schema'], f'{route} param {p["name"]} has description inside schema')
        for resp_schema in ('QuestCatalogueResponse', 'QuestChainsResponse'):
            variants = spec['components']['schemas'][resp_schema]['oneOf']
            self.assertEqual(len(variants), 2)
            for variant in variants:
                self.assertIn('history_available', variant['properties'])
                self.assertIn('faction', variant['properties'])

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

            instance_cat = {
                '36:0:0': {
                    'key': '36:0:0', 'map_id': 36, 'difficulty': 0, 'wing_id': 0,
                    'instance_type': 1, 'type_label': 'Dungeon', 'expansion': 0, 'expansion_label': 'Classic',
                    'max_players': 5, 'name': 'Deadmines', 'difficulty_label': 'Normal', 'boss_count': 2,
                    'final_boss_names': ['Edwin VanCleef'], 'max_boss_level': 20,
                    'bosses': [
                        {'encounter_id': 161, 'order_index': 0, 'bit_index': 0, 'name': "Rhahk'zor",
                         'credit_type': 0, 'credit_entry': 644, 'boss_role': 0, 'boss_level': 19,
                         'is_final_boss': False, 'is_bonus_boss': False},
                        {'encounter_id': 167, 'order_index': 6000, 'bit_index': 6, 'name': 'Edwin VanCleef',
                         'credit_type': 0, 'credit_entry': 639, 'boss_role': 1, 'boss_level': 20,
                         'is_final_boss': True, 'is_bonus_boss': False},
                    ],
                },
                '603:0:0': {
                    'key': '603:0:0', 'map_id': 603, 'difficulty': 0, 'wing_id': 0,
                    'instance_type': 2, 'type_label': 'Raid', 'expansion': 2, 'expansion_label': 'WotLK',
                    'max_players': 10, 'name': 'Ulduar', 'difficulty_label': '10-player', 'boss_count': 2,
                    'final_boss_names': ['Yogg-Saron'], 'max_boss_level': 83,
                    'bosses': [
                        {'encounter_id': 756, 'order_index': 12000, 'bit_index': 12, 'name': 'Yogg-Saron',
                         'credit_type': 0, 'credit_entry': 33288, 'boss_role': 1, 'boss_level': 83,
                         'is_final_boss': True, 'is_bonus_boss': False},
                        {'encounter_id': 757, 'order_index': 13000, 'bit_index': 13, 'name': 'Algalon the Observer',
                         'credit_type': 1, 'credit_entry': 65184, 'boss_role': 2, 'boss_level': 83,
                         'is_final_boss': False, 'is_bonus_boss': True},
                    ],
                },
            }

            groups_resp = {
                'realm': 2,
                'total_count': 1,
                'groups': [{
                    'id': 1, 'category': 'boss', 'title': 'The Expedition', 'subtitle': 'Understaffed runs',
                    'icon': 'INV_Misc_Pick_02', 'series_mode': 'set', 'meta_definition_id': 300,
                    'display_order': 100, 'member_ids': [300, 301],
                }],
            }

            with patch('dashboard.SkillsProvider', lambda: provider), \
                 patch.dict('os.environ', {'CHRONICLES_REALM': '2'}), \
                 patch('chronicles_management.read_recipe_catalogue_entries', lambda: CHRONICLES_CATALOGUE), \
                 patch('chronicles_management.read_instance_catalogue', lambda: instance_cat), \
                 patch('chronicles_management.list_groups', lambda category=None: (
                     groups_resp if category in (None, 'boss') else (
                         (_ for _ in ()).throw(ValueError('invalid category')) if category not in ('fish','visit','boss','hunt','pvp','quest','economy','professions')
                         else {'realm': 2, 'total_count': 0, 'groups': []}
                     )
                 )):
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

                    for asset in ('/api-docs.js', '/api-docs.css', '/recipe-list.js', '/recipe-list.css', '/chronicles-recipe-picker.js', '/chronicles-crafted-item-picker.js'):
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

                    crafted = json.load(urlopen(base + '/api/professions/crafted-items?skill=164&quality=4'))
                    self.assertEqual(crafted['skill']['id'], 164)
                    self.assertEqual(crafted['total_count'], 1)
                    self.assertEqual(crafted['items'][0]['quality'], 4)

                    self.assertIn('/api/chronicles/groups', spec['paths'])
                    grps = json.load(urlopen(base + '/api/chronicles/groups?category=boss'))
                    self.assertEqual(grps['total_count'], 1)
                    self.assertEqual(grps['groups'][0]['title'], 'The Expedition')

                    instances = json.load(urlopen(base + '/api/chronicles/instances'))
                    self.assertEqual(instances['total_count'], 2)
                    classic_d = json.load(urlopen(base + '/api/chronicles/instances?expansion=0&type=dungeon&q=dead'))
                    self.assertEqual([i['map_id'] for i in classic_d['instances']], [36])
                    self.assertEqual(classic_d['instances'][0]['max_boss_level'], 20)

                    bosses = json.load(urlopen(base + '/api/chronicles/instance-bosses?map_id=603&difficulty=0'))
                    self.assertEqual(bosses['total_count'], 2)
                    self.assertTrue(bosses['bosses'][0]['is_final_boss'])
                    self.assertEqual(bosses['bosses'][0]['boss_level'], 83)
                    self.assertTrue(bosses['bosses'][1]['is_bonus_boss'])

                    with self.assertRaises(HTTPError) as not_found:
                        urlopen(base + '/api/chronicles/instance-bosses?map_id=999&difficulty=0')
                    self.assertEqual(not_found.exception.code, 404)

                    for bad in (
                        '/api/professions/catalog?extra=1',
                        '/api/professions/recipes',
                        '/api/professions/recipes?skill=abc',
                        '/api/professions/recipes?skill=164&unknown=1',
                        '/api/professions/recipes?skill=164&source=99',
                        '/api/professions/recipes?skill=164&quality=9',
                        '/api/professions/crafted-items',
                        '/api/professions/crafted-items?skill=abc',
                        '/api/professions/crafted-items?skill=182',
                        '/api/professions/crafted-items?skill=164&unknown=1',
                        '/api/professions/crafted-items?skill=164&quality=9',
                        '/api/chronicles/groups?unknown=1',
                        '/api/chronicles/groups?category=invalid',
                        '/api/chronicles/instances?unknown=1',
                        '/api/chronicles/instances?expansion=9',
                        '/api/chronicles/instances?type=arena',
                        '/api/chronicles/instance-bosses',
                        '/api/chronicles/instance-bosses?map_id=36',
                        '/api/chronicles/instance-bosses?map_id=abc&difficulty=0',
                        '/api/chronicles/instance-bosses?map_id=36&difficulty=9',
                    ):
                        with self.assertRaises(HTTPError) as ctx:
                            urlopen(base + bad)
                        self.assertEqual(ctx.exception.code, 400, bad)
                finally:
                    server.shutdown()
                    server.server_close()
                    thread.join()

    def test_http_quest_discovery_endpoints_and_errors(self):
        def qrow(i, **values):
            fields = dict.fromkeys(QUEST_FIELDS, 0)
            fields.update(id=i, title=f'Quest {i}', level=18, min_level=14)
            fields.update(values)
            return ['quest', *fields.values()]

        rows = [
            qrow(65, title='The Defias Brotherhood'),
            qrow(132, prev=65, title='The Defias Brotherhood II'),
            qrow(200, title='Winter Veil Gift', sort=-22),
        ]
        fail_mode = {'catalogue': False, 'progress': False}

        def reader(sql):
            if 'quest_template' in sql:
                if fail_mode['catalogue']:
                    raise DatabaseError('Realm DB offline')
                return rows
            if fail_mode['progress']:
                raise DatabaseError('Character DB offline')
            # Aster (group member) completed 65; Galen (watched bot) has 65 failed active (status=5)
            if '4173746572' in sql:
                return [['character', 1, 1, 1], ['reward', 65, 1]]
            if '47616c656e' in sql:
                return [['character', 2, 2, 1], ['status', 65, 5]]
            return []

        quest_provider = QuestChainProvider(reader)
        with patch('dashboard.QuestChainProvider', lambda: quest_provider):
            cache = fixture_cache(reader=lambda names: [])
            server = ThreadingHTTPServer(('127.0.0.1', 0), dashboard.handler(cache, 0))
            server.RequestHandlerClass = dashboard.handler(cache, server.server_port)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f'http://127.0.0.1:{server.server_port}'
            try:
                self.assertEqual(urlopen(base + '/quest-discovery.js').status, 200)

                # 200 list and detail without character
                cat = json.load(urlopen(base + '/api/quest-catalogue?hide_seasonal=1'))
                self.assertEqual(cat['total'], 2)
                self.assertIsNone(cat['history_available'])

                chains = json.load(urlopen(base + '/api/quest-chains?q=Defias'))
                self.assertEqual(chains['total'], 1)
                self.assertEqual(chains['items'][0]['id'], 65)

                # 200 for saved group member (Aster) and watched bot (Galen)
                aster_detail = json.load(urlopen(base + '/api/quest-chains?id=65&name=Aster'))
                self.assertTrue(aster_detail['history_available'])
                self.assertEqual(aster_detail['faction'], 'alliance')
                self.assertEqual(aster_detail['item']['progress'], 'in_progress')
                self.assertEqual(aster_detail['item']['completed'], 1)

                galen_detail = json.load(urlopen(base + '/api/quest-catalogue?id=65&name=Galen'))
                self.assertTrue(galen_detail['history_available'])
                self.assertEqual(galen_detail['faction'], 'horde')
                self.assertEqual(galen_detail['item']['progress'], 'in_progress')

                # 200 with history_available=False on DB error during progress read (list + detail)
                fail_mode['progress'] = True
                unavailable_list = json.load(urlopen(base + '/api/quest-chains?name=Aster'))
                self.assertFalse(unavailable_list['history_available'])
                unavailable_detail = json.load(urlopen(base + '/api/quest-chains?id=65&name=Aster'))
                self.assertFalse(unavailable_detail['history_available'])
                self.assertEqual(unavailable_detail['item']['progress'], 'unknown')
                fail_mode['progress'] = False

                # 403 for character outside saved groups + watched bots
                with self.assertRaises(HTTPError) as forbidden:
                    urlopen(base + '/api/quest-catalogue?name=Stranger')
                self.assertEqual(forbidden.exception.code, 403)

                # 400 for invalid parameters
                for bad in (
                    '/api/quest-catalogue?unknown=1',
                    '/api/quest-catalogue?progress=completed',
                    '/api/quest-chains?minimum_from=20&minimum_to=10',
                    '/api/quest-chains?sort=invalid',
                ):
                    with self.assertRaises(HTTPError) as ctx:
                        urlopen(base + bad)
                    self.assertEqual(ctx.exception.code, 400, bad)

                # 404 for missing ID and seasonal-excluded ID
                for missing in (
                    '/api/quest-catalogue?id=9999',
                    '/api/quest-chains?id=9999',
                    '/api/quest-catalogue?id=200&hide_seasonal=1',
                ):
                    with self.assertRaises(HTTPError) as ctx:
                        urlopen(base + missing)
                    self.assertEqual(ctx.exception.code, 404, missing)

                # 503 when realm catalogue fails to load
                quest_provider.index = None
                fail_mode['catalogue'] = True
                with self.assertRaises(HTTPError) as unavailable:
                    urlopen(base + '/api/quest-catalogue')
                self.assertEqual(unavailable.exception.code, 503)
            finally:
                server.shutdown()
                server.server_close()
                thread.join()


if __name__ == '__main__':
    unittest.main()
