"""OpenAPI 3.0.3 specification for the AzerothCore Journey Hub API."""
from pathlib import Path

from chronicles_management import RECIPE_PROFESSIONS, RECIPE_SOURCES

ROOT = Path(__file__).resolve().parent


def _read_version(root=ROOT):
    try:
        return (Path(root) / 'VERSION').read_text(encoding='utf-8').strip() or '0.1.0'
    except OSError:
        return '0.1.0'


def build_spec(server_url=None, version=None):
    """Build a valid OpenAPI 3.0.3 document suitable for Postman import and /api/docs."""
    resolved_version = version or _read_version()
    servers = []
    if server_url:
        servers.append({'url': server_url, 'description': 'Current Journey Hub instance'})
    else:
        servers.append({'url': 'http://127.0.0.1:8765', 'description': 'Local Journey Hub instance'})

    source_summary = ', '.join(f'{code}={label}' for code, label in RECIPE_SOURCES)
    prof_summary = ', '.join(f'{sid}={name}' for sid, name in sorted(RECIPE_PROFESSIONS.items(), key=lambda kv: kv[1]))

    return {
        'openapi': '3.0.3',
        'info': {
            'title': 'AzerothCore Journey Hub API',
            'version': resolved_version,
            'description': (
                'Client-agnostic HTTP/JSON API for AzerothCore Journey Hub. '
                'Static DBC-derived lookup datasets (such as profession recipes) are cached in memory '
                'by the server and served as read-only resources; game databases are never mutated. '
                'Import `/api/openapi.json` directly into Postman for isolated endpoint testing.'
            ),
        },
        'servers': servers,
        'tags': [
            {'name': 'Quests', 'description': 'Realm quest and story discovery.'},
            {'name': 'System', 'description': 'Server identity, feature capabilities, and API metadata.'},
            {'name': 'Professions', 'description': 'Character-independent profession and recipe catalogue resources.'},
            {'name': 'Chronicles', 'description': 'Azeroth Chronicles dungeon, raid, and boss catalogue resources.'},
        ],
        'paths': {
            **_quest_paths(),
            '/api/openapi.json': {
                'get': {
                    'tags': ['System'],
                    'operationId': 'getOpenApiSpec',
                    'summary': 'Get OpenAPI 3.0.3 specification',
                    'description': 'Returns this machine-readable OpenAPI 3.0.3 JSON document for Postman import and API clients.',
                    'responses': {
                        '200': {
                            'description': 'OpenAPI 3.0.3 specification document',
                            'content': {
                                'application/json': {
                                    'schema': {'type': 'object'},
                                },
                            },
                        },
                    },
                },
            },
            '/api/server-identity': {
                'get': {
                    'tags': ['System'],
                    'operationId': 'getServerIdentity',
                    'summary': 'Get realm and Hub identity',
                    'description': 'Returns the configured realm display details and server identity metadata.',
                    'responses': {
                        '200': {
                            'description': 'Server identity details',
                            'content': {
                                'application/json': {
                                    'schema': {'type': 'object', 'additionalProperties': True},
                                },
                            },
                        },
                    },
                },
            },
            '/api/capabilities': {
                'get': {
                    'tags': ['System'],
                    'operationId': 'getCapabilities',
                    'summary': 'Get optional feature capabilities',
                    'description': 'Reports read-only availability of optional Hub modules and realm features (Chronicles, Guild Tax, Market Preview, Combat Dashboard, etc.).',
                    'responses': {
                        '200': {
                            'description': 'Feature capability map',
                            'content': {
                                'application/json': {
                                    'schema': {'type': 'object', 'additionalProperties': True},
                                },
                            },
                        },
                    },
                },
            },
            '/api/professions/catalog': {
                'get': {
                    'tags': ['Professions'],
                    'operationId': 'getProfessionsCatalog',
                    'summary': 'List professions and available Chronicles recipe sources',
                    'description': (
                        'Returns all supported professions with skill IDs and cached recipe counts, '
                        'plus the approved Chronicles recipe source filters when Chronicles is configured on this realm.'
                    ),
                    'responses': {
                        '200': {
                            'description': 'Profession catalogue summary',
                            'content': {
                                'application/json': {
                                    'schema': {'$ref': '#/components/schemas/ProfessionsCatalogResponse'},
                                },
                            },
                        },
                        '503': {
                            'description': 'Local profession metadata cache unavailable',
                            'content': {
                                'application/json': {
                                    'schema': {'$ref': '#/components/schemas/ErrorResponse'},
                                },
                            },
                        },
                    },
                },
            },
            '/api/professions/recipes': {
                'get': {
                    'tags': ['Professions'],
                    'operationId': 'listProfessionRecipes',
                    'summary': 'List categorised recipes for a profession',
                    'description': (
                        'Character-independent recipe catalogue served from the server\'s in-memory '
                        'DBC-derived profession metadata cache, enriched with realm Chronicles source '
                        'eligibility when configured. Maintains the same categorised grouping and sort '
                        'order as the Professions page.'
                    ),
                    'parameters': [
                        {
                            'name': 'skill',
                            'in': 'query',
                            'required': True,
                            'description': f'Profession skill ID ({prof_summary}).',
                            'schema': {'type': 'integer', 'minimum': 1},
                            'example': 164,
                        },
                        {
                            'name': 'source',
                            'in': 'query',
                            'required': False,
                            'description': (
                                'Optional Chronicles recipe source filter. When supplied (including 0), '
                                'results are restricted to spells in the realm Chronicles recipe_catalogue '
                                f'matching the source ({source_summary}).'
                            ),
                            'schema': {'type': 'integer', 'minimum': 0, 'maximum': 13},
                            'example': 2,
                        },
                        {
                            'name': 'q',
                            'in': 'query',
                            'required': False,
                            'description': 'Optional case-insensitive search matching recipe spell name, crafted output item name, or spell ID.',
                            'schema': {'type': 'string', 'maxLength': 100},
                            'example': 'murloc',
                        },
                        {
                            'name': 'group',
                            'in': 'query',
                            'required': False,
                            'description': 'Optional recipe category / subclass filter (e.g. Plate, Leather, One-Handed Swords, Consumables, Other).',
                            'schema': {'type': 'string', 'maxLength': 80},
                            'example': 'Plate',
                        },
                        {
                            'name': 'slot',
                            'in': 'query',
                            'required': False,
                            'description': 'Optional crafted item inventory slot ID (0-28, e.g. 5=Chest, 8=Feet).',
                            'schema': {'type': 'integer', 'minimum': 0, 'maximum': 28},
                            'example': 5,
                        },
                        {
                            'name': 'quality',
                            'in': 'query',
                            'required': False,
                            'description': 'Optional crafted output item quality (0=Poor, 1=Common, 2=Uncommon, 3=Rare, 4=Epic, 5=Legendary, 6=Artifact, 7=Heirloom).',
                            'schema': {'type': 'integer', 'minimum': 0, 'maximum': 7},
                            'example': 4,
                        },
                    ],
                    'responses': {
                        '200': {
                            'description': 'Categorised recipe catalogue for the selected profession',
                            'content': {
                                'application/json': {
                                    'schema': {'$ref': '#/components/schemas/RecipeCatalogueResponse'},
                                },
                            },
                        },
                        '400': {
                            'description': 'Invalid query parameter value',
                            'content': {
                                'application/json': {
                                    'schema': {'$ref': '#/components/schemas/ErrorResponse'},
                                },
                            },
                        },
                        '503': {
                            'description': 'Profession metadata cache or Chronicles recipe catalogue unavailable',
                            'content': {
                                'application/json': {
                                    'schema': {'$ref': '#/components/schemas/ErrorResponse'},
                                },
                            },
                        },
                    },
                },
            },
            '/api/professions/crafted-items': {
                'get': {
                    'tags': ['Professions'],
                    'operationId': 'listProfessionCraftedItems',
                    'summary': 'List craftable output items for a crafting profession',
                    'description': (
                        'Character-independent, deduplicated catalogue of items produced by a crafting '
                        'profession (including Enchanting vellum scroll outputs), served from the server\'s '
                        'in-memory profession metadata cache.'
                    ),
                    'parameters': [
                        {
                            'name': 'skill',
                            'in': 'query',
                            'required': True,
                            'description': f'Crafting profession skill ID ({prof_summary}).',
                            'schema': {'type': 'integer', 'minimum': 1},
                            'example': 202,
                        },
                        {
                            'name': 'q',
                            'in': 'query',
                            'required': False,
                            'description': 'Optional case-insensitive search matching output item name, item ID, or producing recipe name/ID.',
                            'schema': {'type': 'string', 'maxLength': 100},
                            'example': 'sheep',
                        },
                        {
                            'name': 'group',
                            'in': 'query',
                            'required': False,
                            'description': 'Optional crafted item group filter (e.g. Consumables, Enchanting Scrolls, Plate, Other).',
                            'schema': {'type': 'string', 'maxLength': 80},
                            'example': 'Enchanting Scrolls',
                        },
                        {
                            'name': 'quality',
                            'in': 'query',
                            'required': False,
                            'description': 'Optional crafted item quality (0=Poor, 1=Common, 2=Uncommon, 3=Rare, 4=Epic, 5=Legendary, 6=Artifact, 7=Heirloom).',
                            'schema': {'type': 'integer', 'minimum': 0, 'maximum': 7},
                            'example': 1,
                        },
                    ],
                    'responses': {
                        '200': {
                            'description': 'Deduplicated crafted output items for the selected crafting profession',
                            'content': {
                                'application/json': {
                                    'schema': {'$ref': '#/components/schemas/CraftedItemsResponse'},
                                },
                            },
                        },
                        '400': {
                            'description': 'Invalid query parameter or unsupported (e.g. gathering) profession',
                            'content': {
                                'application/json': {
                                    'schema': {'$ref': '#/components/schemas/ErrorResponse'},
                                },
                            },
                        },
                        '503': {
                            'description': 'Profession metadata cache unavailable',
                            'content': {
                                'application/json': {
                                    'schema': {'$ref': '#/components/schemas/ErrorResponse'},
                                },
                            },
                        },
                    },
                },
            },
            '/api/chronicles': {
                'get': {
                    'tags': ['Chronicles'],
                    'operationId': 'getChroniclesBoard',
                    'summary': 'Get a character Chronicles board',
                    'description': (
                        'Returns a character\'s Chronicles achievements, derived single-profession '
                        'sub-categories (`profession_id` / `profession_name`), expansion and dungeon/raid '
                        'sub-categories (`instance_group_id` / `instance_group_name`, with `0` for '
                        'cross-expansion or mixed achievements), achievement series/chains, award history, '
                        'and realm coverage status.'
                    ),
                    'parameters': [
                        {
                            'name': 'name',
                            'in': 'query',
                            'required': True,
                            'description': 'Character name on this realm (2-12 ASCII letters).',
                            'schema': {'type': 'string', 'pattern': '^[A-Za-z]{2,12}$'},
                            'example': 'Amber',
                        },
                    ],
                    'responses': {
                        '200': {
                            'description': 'Character Chronicles board snapshot',
                            'content': {
                                'application/json': {
                                    'schema': {'$ref': '#/components/schemas/ChroniclesBoardResponse'},
                                },
                            },
                        },
                        '400': {
                            'description': 'Missing or invalid character name',
                            'content': {
                                'application/json': {
                                    'schema': {'$ref': '#/components/schemas/ErrorResponse'},
                                },
                            },
                        },
                        '404': {
                            'description': 'Character or realm installation not found',
                            'content': {
                                'application/json': {
                                    'schema': {'$ref': '#/components/schemas/ErrorResponse'},
                                },
                            },
                        },
                        '503': {
                            'description': 'Chronicles unavailable on this realm',
                            'content': {
                                'application/json': {
                                    'schema': {'$ref': '#/components/schemas/ErrorResponse'},
                                },
                            },
                        },
                    },
                },
            },
            '/api/chronicles/groups': {
                'get': {
                    'tags': ['Chronicles'],
                    'operationId': 'listChroniclesGroups',
                    'summary': 'List Chronicles achievement series and chains',
                    'description': (
                        'Returns named achievement series (`set`) and sequential milestone chains (`chain`) '
                        'configured on this realm, including optional crowning Meta-Achievement links and member IDs.'
                    ),
                    'parameters': [
                        {
                            'name': 'category',
                            'in': 'query',
                            'required': False,
                            'description': 'Optional category filter (`fish`, `visit`, `boss`, `hunt`, `pvp`, `quest`, `economy`, `professions`).',
                            'schema': {
                                'type': 'string',
                                'enum': ['fish', 'visit', 'boss', 'hunt', 'pvp', 'quest', 'economy', 'professions'],
                            },
                            'example': 'boss',
                        },
                    ],
                    'responses': {
                        '200': {
                            'description': 'Achievement series and chains on this realm',
                            'content': {
                                'application/json': {
                                    'schema': {'$ref': '#/components/schemas/ChroniclesGroupsResponse'},
                                },
                            },
                        },
                        '400': {
                            'description': 'Invalid query parameter value',
                            'content': {
                                'application/json': {
                                    'schema': {'$ref': '#/components/schemas/ErrorResponse'},
                                },
                            },
                        },
                        '503': {
                            'description': 'Chronicles series catalogue unavailable on this realm',
                            'content': {
                                'application/json': {
                                    'schema': {'$ref': '#/components/schemas/ErrorResponse'},
                                },
                            },
                        },
                    },
                },
            },
            '/api/chronicles/instances': {
                'get': {
                    'tags': ['Chronicles'],
                    'operationId': 'listChroniclesInstances',
                    'summary': 'List selectable dungeons and raids for Chronicles',
                    'description': (
                        'Returns the realm-scoped dungeon and raid catalogue (Classic, TBC, WotLK; '
                        'split multi-wing dungeons for Scarlet Monastery, Dire Maul, and Blackrock Spire) '
                        'cached in memory from `azeroth_chronicles.instance_catalogue`.'
                    ),
                    'parameters': [
                        {
                            'name': 'expansion',
                            'in': 'query',
                            'required': False,
                            'description': 'Optional expansion filter (0=Classic, 1=TBC, 2=WotLK).',
                            'schema': {'type': 'integer', 'minimum': 0, 'maximum': 2},
                            'example': 0,
                        },
                        {
                            'name': 'type',
                            'in': 'query',
                            'required': False,
                            'description': 'Optional instance type filter (`dungeon` / `1`, or `raid` / `2`).',
                            'schema': {'type': 'string', 'enum': ['dungeon', 'raid', '1', '2']},
                            'example': 'dungeon',
                        },
                        {
                            'name': 'q',
                            'in': 'query',
                            'required': False,
                            'description': 'Optional case-insensitive search matching instance or difficulty name.',
                            'schema': {'type': 'string', 'maxLength': 100},
                            'example': 'deadmines',
                        },
                    ],
                    'responses': {
                        '200': {
                            'description': 'Selectable dungeon and raid entries for this realm',
                            'content': {
                                'application/json': {
                                    'schema': {'$ref': '#/components/schemas/InstanceCatalogueResponse'},
                                },
                            },
                        },
                        '400': {
                            'description': 'Invalid query parameter value',
                            'content': {
                                'application/json': {
                                    'schema': {'$ref': '#/components/schemas/ErrorResponse'},
                                },
                            },
                        },
                        '503': {
                            'description': 'Chronicles instance catalogue unavailable on this realm',
                            'content': {
                                'application/json': {
                                    'schema': {'$ref': '#/components/schemas/ErrorResponse'},
                                },
                            },
                        },
                    },
                },
            },
            '/api/chronicles/instance-bosses': {
                'get': {
                    'tags': ['Chronicles'],
                    'operationId': 'listChroniclesInstanceBosses',
                    'summary': 'List ordered bosses for a dungeon or raid',
                    'description': (
                        'Returns the ordered boss list for a specific `(map_id, difficulty, wing_id)` entry, '
                        'including final-boss and optional-bonus-boss markers.'
                    ),
                    'parameters': [
                        {
                            'name': 'map_id',
                            'in': 'query',
                            'required': True,
                            'description': 'Instance Map.dbc ID (e.g. 36 for Deadmines, 631 for Icecrown Citadel).',
                            'schema': {'type': 'integer', 'minimum': 1, 'maximum': 65535},
                            'example': 36,
                        },
                        {
                            'name': 'difficulty',
                            'in': 'query',
                            'required': True,
                            'description': 'Instance difficulty ID (0=Normal/10N/20/40, 1=Heroic/25N, 2=10H/Vanilla-40, 3=25H).',
                            'schema': {'type': 'integer', 'minimum': 0, 'maximum': 3},
                            'example': 0,
                        },
                        {
                            'name': 'wing_id',
                            'in': 'query',
                            'required': False,
                            'description': 'Optional wing ID for split multi-wing Classic dungeons (0 for non-split instances).',
                            'schema': {'type': 'integer', 'minimum': 0, 'maximum': 65535},
                            'example': 0,
                        },
                    ],
                    'responses': {
                        '200': {
                            'description': 'Ordered boss list for the requested instance',
                            'content': {
                                'application/json': {
                                    'schema': {'$ref': '#/components/schemas/InstanceBossesResponse'},
                                },
                            },
                        },
                        '400': {
                            'description': 'Missing or invalid query parameter value',
                            'content': {
                                'application/json': {
                                    'schema': {'$ref': '#/components/schemas/ErrorResponse'},
                                },
                            },
                        },
                        '404': {
                            'description': 'Instance not found in this realm catalogue',
                            'content': {
                                'application/json': {
                                    'schema': {'$ref': '#/components/schemas/ErrorResponse'},
                                },
                            },
                        },
                        '503': {
                            'description': 'Chronicles instance catalogue unavailable on this realm',
                            'content': {
                                'application/json': {
                                    'schema': {'$ref': '#/components/schemas/ErrorResponse'},
                                },
                            },
                        },
                    },
                },
            },
        },
        'components': {
            'schemas': {
                **_quest_schemas(),
                'ErrorResponse': {
                    'type': 'object',
                    'required': ['error'],
                    'properties': {
                        'error': {'type': 'string', 'description': 'Human-readable error description.'},
                    },
                },
                'SourceOption': {
                    'type': 'object',
                    'required': ['code', 'label'],
                    'properties': {
                        'code': {'type': 'integer', 'minimum': 0, 'maximum': 13},
                        'label': {'type': 'string'},
                    },
                },
                'ProfessionSummary': {
                    'type': 'object',
                    'required': ['id', 'name', 'category', 'gathering', 'has_recipes', 'recipe_count'],
                    'properties': {
                        'id': {'type': 'integer'},
                        'name': {'type': 'string'},
                        'category': {'type': 'integer'},
                        'description': {'type': 'string'},
                        'icon': {'type': 'string', 'nullable': True},
                        'gathering': {'type': 'boolean'},
                        'has_recipes': {'type': 'boolean'},
                        'recipe_count': {'type': 'integer'},
                    },
                },
                'ProfessionsCatalogResponse': {
                    'type': 'object',
                    'required': ['professions', 'chronicles_available', 'available_sources'],
                    'properties': {
                        'professions': {
                            'type': 'array',
                            'items': {'$ref': '#/components/schemas/ProfessionSummary'},
                        },
                        'chronicles_available': {'type': 'boolean'},
                        'available_sources': {
                            'type': 'array',
                            'items': {'$ref': '#/components/schemas/SourceOption'},
                        },
                    },
                },
                'RecipeOutputItem': {
                    'type': 'object',
                    'required': ['id', 'name', 'minimum', 'maximum'],
                    'properties': {
                        'id': {'type': 'integer'},
                        'name': {'type': 'string'},
                        'quality': {'type': 'integer', 'nullable': True},
                        'slot': {'type': 'integer', 'nullable': True},
                        'class': {'type': 'integer', 'nullable': True},
                        'subclass': {'type': 'integer', 'nullable': True},
                        'icon': {'type': 'string', 'nullable': True},
                        'minimum': {'type': 'integer'},
                        'maximum': {'type': 'integer'},
                    },
                },
                'RecipeReagent': {
                    'type': 'object',
                    'required': ['id', 'name', 'required'],
                    'properties': {
                        'id': {'type': 'integer'},
                        'name': {'type': 'string'},
                        'icon': {'type': 'string', 'nullable': True},
                        'required': {'type': 'integer'},
                    },
                },
                'RecipeSummary': {
                    'type': 'object',
                    'required': ['id', 'spell_id', 'name', 'group', 'required_skill', 'outputs', 'reagents', 'sources', 'source_labels'],
                    'properties': {
                        'id': {'type': 'integer', 'description': 'Crafting spell ID (alias for spell_id).'},
                        'spell_id': {'type': 'integer', 'description': 'Crafting spell ID.'},
                        'name': {'type': 'string', 'description': 'Recipe spell name.'},
                        'rank': {'type': 'string'},
                        'description': {'type': 'string'},
                        'group': {'type': 'string', 'description': 'Categorised subclass group matching the Professions tab.'},
                        'required_skill': {'type': 'integer'},
                        'icon': {'type': 'string', 'nullable': True},
                        'cast_time_ms': {'type': 'integer', 'nullable': True},
                        'tooltip_description': {'type': 'string'},
                        'focus': {'type': 'string'},
                        'outputs': {'type': 'array', 'items': {'$ref': '#/components/schemas/RecipeOutputItem'}},
                        'reagents': {'type': 'array', 'items': {'$ref': '#/components/schemas/RecipeReagent'}},
                        'tools': {'type': 'array', 'items': {'type': 'object'}},
                        'tool_categories': {'type': 'array', 'items': {'type': 'string'}},
                        'chronicles_eligible': {'type': 'boolean', 'nullable': True},
                        'source_mask': {'type': 'integer', 'nullable': True},
                        'sources': {'type': 'array', 'items': {'type': 'integer'}},
                        'source_labels': {'type': 'array', 'items': {'type': 'string'}},
                    },
                },
                'RecipeCatalogueResponse': {
                    'type': 'object',
                    'required': ['skill', 'filters', 'chronicles_available', 'available_sources', 'total_count', 'recipes'],
                    'properties': {
                        'skill': {
                            'type': 'object',
                            'required': ['id', 'name', 'category', 'gathering'],
                            'properties': {
                                'id': {'type': 'integer'},
                                'name': {'type': 'string'},
                                'category': {'type': 'integer'},
                                'icon': {'type': 'string', 'nullable': True},
                                'gathering': {'type': 'boolean'},
                            },
                        },
                        'filters': {
                            'type': 'object',
                            'properties': {
                                'skill': {'type': 'integer'},
                                'source': {'type': 'integer', 'nullable': True},
                                'source_label': {'type': 'string', 'nullable': True},
                                'q': {'type': 'string', 'nullable': True},
                                'group': {'type': 'string', 'nullable': True},
                                'slot': {'type': 'integer', 'nullable': True},
                                'quality': {'type': 'integer', 'nullable': True},
                            },
                        },
                        'chronicles_available': {'type': 'boolean'},
                        'available_sources': {
                            'type': 'array',
                            'items': {'$ref': '#/components/schemas/SourceOption'},
                        },
                        'total_count': {'type': 'integer'},
                        'recipes': {
                            'type': 'array',
                            'items': {'$ref': '#/components/schemas/RecipeSummary'},
                        },
                    },
                },
                'CraftedItemRecipeRef': {
                    'type': 'object',
                    'required': ['spell_id', 'name', 'required_skill', 'minimum', 'maximum', 'is_vellum'],
                    'properties': {
                        'spell_id': {'type': 'integer'},
                        'name': {'type': 'string'},
                        'required_skill': {'type': 'integer'},
                        'minimum': {'type': 'integer'},
                        'maximum': {'type': 'integer'},
                        'is_vellum': {'type': 'boolean'},
                    },
                },
                'CraftedItemSummary': {
                    'type': 'object',
                    'required': ['id', 'item_id', 'name', 'group', 'required_skill', 'min_yield', 'max_yield', 'is_vellum', 'recipes'],
                    'properties': {
                        'id': {'type': 'integer', 'description': 'Crafted output item ID (alias for item_id).'},
                        'item_id': {'type': 'integer', 'description': 'Crafted output item ID.'},
                        'name': {'type': 'string'},
                        'quality': {'type': 'integer', 'nullable': True},
                        'icon': {'type': 'string', 'nullable': True},
                        'group': {'type': 'string'},
                        'required_skill': {'type': 'integer'},
                        'min_yield': {'type': 'integer'},
                        'max_yield': {'type': 'integer'},
                        'is_vellum': {'type': 'boolean', 'description': 'True for Enchanting scroll outputs produced via Armor/Weapon Vellums.'},
                        'recipes': {
                            'type': 'array',
                            'items': {'$ref': '#/components/schemas/CraftedItemRecipeRef'},
                        },
                    },
                },
                'CraftedItemsResponse': {
                    'type': 'object',
                    'required': ['skill', 'filters', 'total_count', 'items'],
                    'properties': {
                        'skill': {
                            'type': 'object',
                            'required': ['id', 'name', 'category', 'gathering'],
                            'properties': {
                                'id': {'type': 'integer'},
                                'name': {'type': 'string'},
                                'category': {'type': 'integer'},
                                'icon': {'type': 'string', 'nullable': True},
                                'gathering': {'type': 'boolean'},
                            },
                        },
                        'filters': {
                            'type': 'object',
                            'properties': {
                                'skill': {'type': 'integer'},
                                'q': {'type': 'string', 'nullable': True},
                                'group': {'type': 'string', 'nullable': True},
                                'quality': {'type': 'integer', 'nullable': True},
                            },
                        },
                        'total_count': {'type': 'integer'},
                        'items': {
                            'type': 'array',
                            'items': {'$ref': '#/components/schemas/CraftedItemSummary'},
                        },
                    },
                },
                'InstanceSummary': {
                    'type': 'object',
                    'required': [
                        'key', 'map_id', 'difficulty', 'wing_id', 'name', 'difficulty_label',
                        'instance_type', 'type_label', 'expansion', 'expansion_label',
                        'max_players', 'boss_count', 'final_boss_names', 'max_boss_level',
                    ],
                    'properties': {
                        'key': {'type': 'string', 'description': 'Composite key map_id:difficulty:wing_id.'},
                        'map_id': {'type': 'integer'},
                        'difficulty': {'type': 'integer'},
                        'wing_id': {'type': 'integer'},
                        'name': {'type': 'string'},
                        'difficulty_label': {'type': 'string'},
                        'instance_type': {'type': 'integer', 'description': '1=Dungeon, 2=Raid.'},
                        'type_label': {'type': 'string'},
                        'expansion': {'type': 'integer', 'description': '0=Classic, 1=TBC, 2=WotLK.'},
                        'expansion_label': {'type': 'string'},
                        'max_players': {'type': 'integer'},
                        'boss_count': {'type': 'integer'},
                        'final_boss_names': {'type': 'array', 'items': {'type': 'string'}},
                        'max_boss_level': {'type': 'integer', 'description': 'Highest boss level in this instance or wing.'},
                    },
                },
                'InstanceCatalogueResponse': {
                    'type': 'object',
                    'required': ['realm', 'total_count', 'instances'],
                    'properties': {
                        'realm': {'type': 'integer'},
                        'total_count': {'type': 'integer'},
                        'instances': {
                            'type': 'array',
                            'items': {'$ref': '#/components/schemas/InstanceSummary'},
                        },
                    },
                },
                'InstanceBossSummary': {
                    'type': 'object',
                    'required': [
                        'encounter_id', 'order_index', 'bit_index', 'name',
                        'credit_type', 'credit_entry', 'boss_role', 'boss_level', 'is_final_boss', 'is_bonus_boss',
                    ],
                    'properties': {
                        'encounter_id': {'type': 'integer'},
                        'order_index': {'type': 'integer'},
                        'bit_index': {'type': 'integer'},
                        'name': {'type': 'string'},
                        'credit_type': {'type': 'integer', 'description': '0=creature kill, 1=spell cast.'},
                        'credit_entry': {'type': 'integer'},
                        'boss_role': {'type': 'integer', 'description': '0=boss, 1=final boss, 2=optional bonus boss.'},
                        'boss_level': {'type': 'integer', 'description': 'Boss creature level for this difficulty.'},
                        'is_final_boss': {'type': 'boolean'},
                        'is_bonus_boss': {'type': 'boolean'},
                    },
                },
                'InstanceBossesResponse': {
                    'type': 'object',
                    'required': ['realm', 'instance', 'total_count', 'bosses'],
                    'properties': {
                        'realm': {'type': 'integer'},
                        'instance': {
                            'type': 'object',
                            'required': ['key', 'map_id', 'difficulty', 'wing_id', 'name', 'difficulty_label', 'max_players'],
                            'properties': {
                                'key': {'type': 'string'},
                                'map_id': {'type': 'integer'},
                                'difficulty': {'type': 'integer'},
                                'wing_id': {'type': 'integer'},
                                'name': {'type': 'string'},
                                'difficulty_label': {'type': 'string'},
                                'instance_type': {'type': 'integer'},
                                'type_label': {'type': 'string'},
                                'expansion': {'type': 'integer'},
                                'expansion_label': {'type': 'string'},
                                'max_players': {'type': 'integer'},
                            },
                        },
                        'total_count': {'type': 'integer'},
                        'bosses': {
                            'type': 'array',
                            'items': {'$ref': '#/components/schemas/InstanceBossSummary'},
                        },
                    },
                },
                'ChroniclesProfessionSummary': {
                    'type': 'object',
                    'required': ['id', 'name'],
                    'properties': {
                        'id': {'type': 'integer', 'description': 'WotLK crafting SkillLine ID (e.g. 202 for Engineering).'},
                        'name': {'type': 'string'},
                    },
                },
                'ChroniclesInstanceGroupSummary': {
                    'type': 'object',
                    'required': ['id', 'name', 'expansion', 'expansion_label', 'instance_type', 'type_label'],
                    'properties': {
                        'id': {'type': 'integer', 'description': 'Sub-category ID (1=Classic Dungeons, 2=Classic Raids, 3=TBC Dungeons, 4=TBC Raids, 5=WotLK Dungeons, 6=WotLK Raids).'},
                        'name': {'type': 'string'},
                        'expansion': {'type': 'integer', 'description': '0=Classic, 1=TBC, 2=WotLK.'},
                        'expansion_label': {'type': 'string'},
                        'instance_type': {'type': 'integer', 'description': '1=Dungeon, 2=Raid.'},
                        'type_label': {'type': 'string'},
                    },
                },
                'ChroniclesCriterion': {
                    'type': 'object',
                    'required': ['label', 'amount', 'goal', 'done'],
                    'properties': {
                        'id': {'type': 'integer', 'description': 'Child achievement ID for meta criteria.'},
                        'label': {'type': 'string'},
                        'amount': {'type': 'integer'},
                        'goal': {'type': 'integer'},
                        'done': {'type': 'boolean'},
                    },
                },
                'ChroniclesCard': {
                    'type': 'object',
                    'required': ['id', 'type', 'title', 'goal', 'points', 'amount', 'profession_id', 'profession_name', 'instance_group_id', 'instance_group_name', 'criteria'],
                    'properties': {
                        'id': {'type': 'integer'},
                        'rule_kind': {'type': 'string'},
                        'group_id': {'type': 'integer'},
                        'type': {'type': 'string'},
                        'profession_id': {'type': 'integer', 'description': 'Derived crafting profession SkillLine ID, or 0 for non-profession / multi-profession achievements.'},
                        'profession_name': {'type': 'string', 'description': 'Derived crafting profession display name, or empty string when profession_id is 0.'},
                        'instance_group_id': {'type': 'integer', 'description': 'Derived Dungeons & Raids sub-category ID (1..6 by expansion and Dungeon/Raid), or 0 for non-instance / cross-expansion / mixed achievements.'},
                        'instance_group_name': {'type': 'string', 'description': 'Derived Dungeons & Raids sub-category display name, or empty string when instance_group_id is 0.'},
                        'title': {'type': 'string'},
                        'text': {'type': 'string'},
                        'icon': {'type': 'string'},
                        'goal': {'type': 'integer'},
                        'target': {'type': 'integer'},
                        'minutes': {'type': 'integer'},
                        'points': {'type': 'integer'},
                        'amount': {'type': 'integer'},
                        'player': {'type': 'string', 'nullable': True},
                        'assisted': {'type': 'string', 'nullable': True},
                        'credited': {'type': 'integer'},
                        'available': {'type': 'integer'},
                        'retired': {'type': 'boolean'},
                        'criteria': {
                            'type': 'array',
                            'items': {'$ref': '#/components/schemas/ChroniclesCriterion'},
                        },
                    },
                },
                'ChroniclesBoardResponse': {
                    'type': 'object',
                    'required': ['character', 'cards', 'groups', 'professions', 'instance_groups', 'points', 'completed', 'history', 'coverage'],
                    'properties': {
                        'character': {'type': 'object'},
                        'cards': {
                            'type': 'array',
                            'items': {'$ref': '#/components/schemas/ChroniclesCard'},
                        },
                        'groups': {
                            'type': 'array',
                            'items': {'$ref': '#/components/schemas/ChroniclesGroupSummary'},
                        },
                        'professions': {
                            'type': 'array',
                            'description': 'Alphabetical list of crafting professions that have at least one active achievement on this board.',
                            'items': {'$ref': '#/components/schemas/ChroniclesProfessionSummary'},
                        },
                        'instance_groups': {
                            'type': 'array',
                            'description': 'Canonical list of expansion x Dungeon/Raid sub-categories that have at least one active achievement on this board.',
                            'items': {'$ref': '#/components/schemas/ChroniclesInstanceGroupSummary'},
                        },
                        'points': {'type': 'integer'},
                        'completed': {'type': 'integer'},
                        'history': {'type': 'array', 'items': {'type': 'object'}},
                        'coverage': {'type': 'array', 'items': {'type': 'object'}},
                    },
                },
                'ChroniclesGroupSummary': {
                    'type': 'object',
                    'required': [
                        'id', 'category', 'title', 'subtitle', 'icon',
                        'series_mode', 'meta_definition_id', 'display_order', 'member_ids',
                    ],
                    'properties': {
                        'id': {'type': 'integer'},
                        'category': {'type': 'string'},
                        'title': {'type': 'string'},
                        'subtitle': {'type': 'string'},
                        'icon': {'type': 'string'},
                        'series_mode': {'type': 'string', 'enum': ['set', 'chain']},
                        'meta_definition_id': {'type': 'integer', 'description': '0 if no crowning Meta-Achievement is linked.'},
                        'display_order': {'type': 'integer'},
                        'member_ids': {'type': 'array', 'items': {'type': 'integer'}},
                    },
                },
                'ChroniclesGroupsResponse': {
                    'type': 'object',
                    'required': ['realm', 'total_count', 'groups'],
                    'properties': {
                        'realm': {'type': 'integer'},
                        'total_count': {'type': 'integer'},
                        'groups': {
                            'type': 'array',
                            'items': {'$ref': '#/components/schemas/ChroniclesGroupSummary'},
                        },
                    },
                },
            },
        },
    }


def _quest_paths():
    from quest_catalogue import PATHS, SORTS, FILTERS
    params = [
        ('name', 'Saved group member or watched playerbot. Filters quests and chain steps by faction, race, class and mandatory prerequisites across all progress states. Temporary requirements such as level do not limit eligibility. Repeat name on detail requests. Missing history falls back to the faction filter.', 'Amber',
         dict(type='string', pattern='^[A-Za-z]{2,12}$')),
        ('faction', 'Include shared quests and quests for this faction. A known character overrides this choice.', 'both',
         dict(type='string', enum=['both','alliance','horde'], default='both')),
        ('minimum_from', 'Inclusive lower bound on minimum required level (1-255).', 10,
         dict(type='integer', minimum=1, maximum=255)),
        ('minimum_to', 'Inclusive upper bound on minimum required level (1-255).', 20,
         dict(type='integer', minimum=1, maximum=255)),
        ('recommended_from', 'Inclusive lower bound on recommended quest level (1-255).', 12,
         dict(type='integer', minimum=1, maximum=255)),
        ('recommended_to', 'Inclusive upper bound on recommended quest level (1-255).', 25,
         dict(type='integer', minimum=1, maximum=255)),
        ('progress', 'Filter results by character progress state (requires name).', 'incomplete',
         dict(type='string', enum=list(FILTERS), default='all')),
        ('q', 'Case-insensitive title fragment or exact quest ID.', 'Defias',
         dict(type='string', maxLength=100)),
        ('id', 'Fetch full detail by quest ID (catalogue) or chain ID (chains).', 65,
         dict(type='integer', minimum=1)),
        ('class', 'Restrict to quests exclusive to one WotLK class ID (0 for all).', 1,
         dict(type='integer', enum=[0,1,2,3,4,5,6,7,8,9,11])),
        ('page', 'Zero-based page index (30 entries per page).', 0,
         dict(type='integer', minimum=0, maximum=10000, default=0)),
        ('sort', 'Result ordering before pagination.', 'minimum',
         dict(type='string', enum=list(SORTS), default='title')),
        ('hide_seasonal', 'Set to 1 to exclude seasonal quests, mixed chains, and links into them.', '1',
         dict(type='string', enum=['0','1'], default='0')),
    ]
    return {path: {'get': {
        'tags': ['Quests'], 'operationId': 'get'+resource,
        'summary': 'Browse '+label+' or fetch one by ID',
        'description': 'Search any step. Titles starting with <DEPRECATED> or <NYI>, or containing <UNUSED> or <TXT>, are excluded. Inclusive level bounds apply to the quest or to one matching chain start. Unknown levels fail an active bound. Sorting by minimum orders quests or their lowest matching chain start by ascending minimum level, unknown last, then title and ID. Detail retains character eligibility and seasonal exclusions. Chain IDs refer to the filtered catalogue.',
        'parameters': [dict(name=k, description=desc, example=ex, schema=schema, **{'in':'query'})
                       for k,desc,ex,schema in params],
        'responses': {str(code): dict(description=description, content={'application/json': {
            'schema': {'$ref': '#/components/schemas/'+(resource+'Response' if code==200 else 'ErrorResponse')}
        }}) for code,description in [(200,'Page or detail'), (400,'Invalid query'),
                                    (403,'Character outside saved rosters'), (404,'Missing or excluded entry'), (503,'Realm unavailable')]}
    }} for path,resource,label in zip(PATHS, ('QuestCatalogue','QuestChains'), ('quests','chains'))}


def _quest_schemas():
    def obj(**fields):
        return dict(type='object', properties=fields)
    def array(schema):
        return dict(type='array', items=schema)
    def ref(name):
        return {'$ref': '#/components/schemas/'+name}
    number = dict(type='integer')
    optional = dict(type='integer', nullable=True)
    string = dict(type='string')
    faction = dict(type='string', enum=['both','alliance','horde'])
    base = dict(id=number, title=string, length=number,
                quest_side=dict(type='string', nullable=True, enum=['alliance','horde',None]),
                progress=dict(type='string', nullable=True, enum=['not_started','in_progress','completed','unknown',None]))
    quest = ref('QuestEntry')
    schemas = {
        'QuestEntry': obj(**base, minimum=optional, recommended=optional, seasonal=dict(type='boolean'), chain_id=optional),
        'QuestPath': obj(**base, starts=array(obj(id=number, minimum=optional, recommended=optional)),
                         completed=optional, untaken=array(number), uncertain=dict(type='boolean'), match=quest, layers=array(array(quest)),
                         unresolved=array(quest), alternatives=array(array(number)),
                         required_groups=array(array(number))),
        'QuestLink': obj(source=number, target=number, source_title=string, target_title=string,
                         source_chain=optional, target_chain=optional, kind=string, evidence=array(string)),
    }
    for name,entry in [('QuestCatalogue',quest), ('QuestChains',ref('QuestPath'))]:
        page = obj(faction=faction, history_available=dict(type='boolean', nullable=True), items=array(entry), page=number, page_size=number, total=number)
        detail = obj(faction=faction, history_available=dict(type='boolean', nullable=True), item=entry, links=array(ref('QuestLink')))
        schemas[name+'Response'] = {'oneOf':[dict(page, required=['items']),dict(detail, required=['item'])]}
    return schemas
