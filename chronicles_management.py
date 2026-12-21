"""Validated Chronicle catalogue requests. Only the realm worldserver publishes them."""
import os
from pathlib import Path
import re
import subprocess

from armory import read_inventory_sql
from chronicles import PREFIX, realm_id
from deployment_config import container
from mysql_access import DatabaseError

TYPES = {
    'fish': (0, 38),
    'fish_total': (0,),
    'fish_zones': (0,),
    'fish_species': (0,),
    'fish_window': None,
    'fish_junk': (0,),
    'fish_filtered': (0,),
    'hunt_count': (0,),
    'hunt_distinct': (0,),
    'pvp_kill': (0,),
    'pvp_duel': (0,),
    'pvp_match': (0,),
    'pvp_milestone': (0,),
    'pvp_objective': (0,),
    'recipe_collection': (0,),
    'character_state': (1, 2, 3, 4, 5, 6),
}

RECIPE_PROFESSIONS = {
    171: 'Alchemy',
    164: 'Blacksmithing',
    185: 'Cooking',
    333: 'Enchanting',
    202: 'Engineering',
    129: 'First Aid',
    773: 'Inscription',
    755: 'Jewelcrafting',
    165: 'Leatherworking',
    197: 'Tailoring',
}
RECIPE_SOURCES = (
    (0, 'Any source'),
    (1, 'Trainer'),
    (2, 'Vendor'),
    (3, 'Quest'),
    (4, 'Discovery'),
    (5, 'Automatically learned'),
    (6, 'Crafted recipe'),
    (7, 'Dungeon drop'),
    (8, 'Raid drop'),
    (9, 'World drop'),
    (10, 'Chest or container'),
    (11, 'Pickpocketing'),
    (12, 'Skinning'),
    (13, 'Scripted interaction'),
)
RECIPE_SOURCE_NAMES = dict(RECIPE_SOURCES)
MAX_RECIPE_SPELL_IDS = 100
MAX_RECIPE_SELECTOR_BYTES = 768


CATEGORY_NAMES = {'fish': 'Fishing', 'visit': 'Exploration', 'boss': 'Dungeons', 'quest': 'Progression',
                  'hunt': 'Combat & Hunting', 'pvp': 'PvP', 'economy': 'Commerce', 'professions': 'Professions',
                  'archived': 'Archived'}


def reorder_request(payload):
    category, before, after = (payload.get(key) for key in ('category', 'before', 'after'))
    if not isinstance(category, str) or category not in CATEGORY_NAMES:
        raise ValueError('Choose an achievement category.')
    for ids in (before, after):
        if (not isinstance(ids, list) or not 2 <= len(ids) <= 65535
                or any(type(id_) is not int or not 1 <= id_ <= 65535 for id_ in ids)
                or len(set(ids)) != len(ids)):
            raise ValueError('Choose a valid category order.')
    if before == after or set(before) != set(after):
        raise ValueError('Reorder the same achievements within one category.')
    ordering = ':'.join(','.join(map(str, ids)) for ids in (before, after))
    return dict(action='reorder', kind=category, title=CATEGORY_NAMES[category]+' display order', ordering=ordering)


def bounded(payload, key, minimum, maximum):
    value = payload.get(key)
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f'{key} must be from {minimum} to {maximum}.')
    return value


def display_text(payload, key, limit):
    value = payload.get(key)
    if not isinstance(value, str):
        raise ValueError(f'Enter {key}.')
    value = value.strip()
    if not value or len(value.encode('utf-8')) > limit or any(ch in value for ch in '|\r\n\t\0'):
        raise ValueError(f'Enter {key} using up to {limit} bytes of plain text.')
    return value


PVP_EVENTS = {'pvp_kill', 'pvp_duel', 'pvp_match', 'pvp_milestone', 'pvp_objective'}
FILTERED_EVENTS = {'fish_filtered', 'hunt_count', 'hunt_distinct', 'recipe_collection'} | PVP_EVENTS


def recipe_source_codes(mask):
    return [code for code, _ in RECIPE_SOURCES if code > 0 and (mask & (1 << (code - 1)))]


def recipe_source_label_list(mask):
    return [name for code, name in RECIPE_SOURCES if code > 0 and (mask & (1 << (code - 1)))]


def recipe_source_labels(mask):
    labels = recipe_source_label_list(mask)
    return ', '.join(labels) if labels else 'no verified source'


def _catalogue_entry(recipe_catalogue, spell_id):
    entry = recipe_catalogue.get(spell_id)
    if entry is None:
        entry = recipe_catalogue.get(str(spell_id))
    if entry is None:
        return None
    if isinstance(entry, dict):
        return int(entry['skill']), int(entry['mask'])
    return int(entry[0]), int(entry[1])


def recipe_selector(payload, goal, recipe_catalogue=None):
    selector = payload.get('event_filter')
    if not isinstance(selector, str) or not selector:
        raise ValueError('Choose a crafting profession and source filter.')
    if len(selector.encode('utf-8')) > MAX_RECIPE_SELECTOR_BYTES:
        raise ValueError(f'Recipe filter exceeds the {MAX_RECIPE_SELECTOR_BYTES}-byte server limit.')
    head, sep, tail = selector.partition(';')
    if not re.fullmatch(r'[0-9]{1,10},[0-9]{1,10}', head):
        raise ValueError('Choose a valid crafting profession and recipe source.')
    skill_id, source_code = map(int, head.split(','))
    if skill_id not in RECIPE_PROFESSIONS:
        raise ValueError('Choose a supported crafting profession (gathering professions are excluded).')
    if source_code not in RECIPE_SOURCE_NAMES:
        raise ValueError('Choose an approved recipe source filter.')
    spells = []
    if sep:
        if not tail or not re.fullmatch(r'[0-9]{1,10}(?:,[0-9]{1,10})*', tail):
            raise ValueError('Enter comma-separated numeric recipe spell IDs.')
        raw_spells = list(map(int, tail.split(',')))
        if 0 in raw_spells or any(v > 4_294_967_295 for v in raw_spells):
            raise ValueError('Recipe spell IDs must be valid positive integers.')
        seen = set()
        dupes = []
        for sid in raw_spells:
            if sid in seen and sid not in dupes:
                dupes.append(sid)
            seen.add(sid)
        if dupes:
            raise ValueError('Duplicate recipe spell IDs are not allowed: ' + ', '.join(map(str, dupes)) + '.')
        if len(raw_spells) > MAX_RECIPE_SPELL_IDS:
            raise ValueError(f'Enter at most {MAX_RECIPE_SPELL_IDS} recipe spell IDs.')
        spells = sorted(raw_spells)
        if goal > len(spells):
            raise ValueError(f'Goal ({goal}) exceeds the {len(spells)} distinct recipe spell IDs supplied.')
    canonical = f'{skill_id},{source_code}' + (';' + ','.join(map(str, spells)) if spells else '')
    if len(canonical.encode('utf-8')) > MAX_RECIPE_SELECTOR_BYTES:
        raise ValueError(f'Recipe filter exceeds the {MAX_RECIPE_SELECTOR_BYTES}-byte server limit.')
    if recipe_catalogue is not None:
        if not recipe_catalogue:
            raise ValueError('Realm recipe catalogue is unavailable. Populate recipe_catalogue first.')
        source_bit = (1 << (source_code - 1)) if source_code > 0 else 0
        if spells:
            mismatches = []
            for sid in spells:
                info = _catalogue_entry(recipe_catalogue, sid)
                if info is None:
                    mismatches.append(f'{sid} (unknown or non-crafting spell)')
                    continue
                entry_skill, entry_mask = info
                if entry_skill != skill_id:
                    actual = RECIPE_PROFESSIONS.get(entry_skill, f'skill #{entry_skill}')
                    mismatches.append(f'{sid} (belongs to {actual}, not {RECIPE_PROFESSIONS[skill_id]})')
                    continue
                if source_bit and not (entry_mask & source_bit):
                    mismatches.append(
                        f'{sid} (not available from {RECIPE_SOURCE_NAMES[source_code]}; '
                        f'available via {recipe_source_labels(entry_mask)})'
                    )
            if mismatches:
                raise ValueError('Mismatched recipe spell IDs: ' + '; '.join(mismatches) + '.')
        else:
            eligible = 0
            for raw_entry in recipe_catalogue.values():
                entry_skill = int(raw_entry['skill']) if isinstance(raw_entry, dict) else int(raw_entry[0])
                entry_mask = int(raw_entry['mask']) if isinstance(raw_entry, dict) else int(raw_entry[1])
                if entry_skill == skill_id and (not source_bit or (entry_mask & source_bit)):
                    eligible += 1
            if goal > eligible:
                raise ValueError(
                    f'Goal ({goal}) exceeds the {eligible} eligible {RECIPE_PROFESSIONS[skill_id]} '
                    f'recipes for {RECIPE_SOURCE_NAMES[source_code]} on this realm.'
                )
    return canonical


def pvp_selector(payload, kind, goal):
    selector = payload.get('event_filter')
    if not isinstance(selector, str) or not selector or len(selector) > 768:
        raise ValueError('Choose valid PvP filters.')
    head, sep, tail = selector.partition(';')
    if not re.fullmatch(r'[0-9]{1,10}(?:,[0-9]{1,10}){3,8}', head):
        raise ValueError('Choose valid PvP filters.')
    fields = list(map(int, head.split(',')))
    if any(v > 4_294_967_295 for v in fields):
        raise ValueError('PvP filter value is out of range.')
    if kind == 'pvp_kill':
        if sep or len(fields) not in (8, 9):
            raise ValueError('PvP kill filters require 8 or 9 numeric fields.')
        mode, zone, area, flags, min_lvl, win_sec, streak, min_hp = fields[:8]
        class_mask = fields[8] if len(fields) == 9 else 0
        if (mode > 11 or flags > 127 or min_lvl > 255 or win_sec > 3600
                or streak > 255 or min_hp > 100 or ((flags & 1) and area > 4)
                or (class_mask & ~1535) != 0):
            raise ValueError('PvP kill filter values are out of range.')
        if mode == 11 and class_mask:
            raise ValueError('Opponent class filters cannot be used with siege vehicle kills.')
        if flags & 64:
            if mode not in (0, 1) or not class_mask:
                raise ValueError('Distinct class checklist requires Honorable Kills or Killing Blows and at least one selected class.')
            if not goal or goal > bin(class_mask).count('1'):
                raise ValueError('Goal cannot exceed the number of selected classes for a distinct class checklist.')
        if mode in (5, 6, 10) and not win_sec:
            raise ValueError('Enter a time window in seconds for this PvP kill mode.')
        if mode in (7, 9) and not min_hp:
            raise ValueError('Enter a target health percentage for this PvP kill mode.')
        if mode == 8 and not streak:
            raise ValueError('Enter the target kill streak for Bounty Hunter.')
        out = fields[:8] + ([class_mask] if class_mask else [])
        return ','.join(map(str, out))
    if kind == 'pvp_duel':
        if sep or len(fields) != 4:
            raise ValueError('PvP duel filters require 4 numeric fields.')
        opp_class, flags, zone, max_dmg = fields
        valid_class = opp_class in (0, 99) or (1 <= opp_class <= 11 and opp_class != 10)
        if not valid_class or flags > 63 or max_dmg > 100:
            raise ValueError('PvP duel filter values are out of range.')
        if opp_class == 99 and goal > 9:
            raise ValueError('Distinct classic classes goal cannot exceed 9.')
        return ','.join(map(str, fields))
    if kind == 'pvp_match':
        if sep or len(fields) != 6:
            raise ValueError('PvP match filters require 6 numeric fields.')
        mtype, arena_size, flags, min_hk, min_obj, min_bots = fields
        if (mtype not in (*range(7), 10, 11) or arena_size not in (0, 2, 3, 5)
                or (arena_size and mtype != 10) or flags > 127 or min_hk > 1000
                or min_obj > 100 or min_bots > 5):
            raise ValueError('PvP match filter values are out of range.')
        return ','.join(map(str, fields))
    if kind == 'pvp_milestone':
        if sep or len(fields) != 4:
            raise ValueError('PvP milestone filters require 4 numeric fields.')
        req_hk, req_wins, bg_mask, per_bg = fields
        if req_hk > 1_000_000 or req_wins > 10_000 or bg_mask > 63 or per_bg > 1:
            raise ValueError('PvP milestone values are out of range.')
        if not req_hk and (not req_wins or not bg_mask):
            raise ValueError('Enter honorable kills or battleground wins for a PvP milestone.')
        bg_count = bin(bg_mask).count('1')
        expected = (1 if req_hk else 0) + (bg_count * req_wins if per_bg else (req_wins if bg_count else 0))
        if not expected or goal != expected:
            raise ValueError(f'Goal must be {expected} for this PvP milestone.')
        return ','.join(map(str, fields))
    # pvp_objective
    if len(fields) != 5:
        raise ValueError('PvP objective filters require 5 numeric fields.')
    obj_type, zone, item_or_spell, source_entry, flags = fields
    if obj_type not in (1, 2, 3) or flags > 15:
        raise ValueError('PvP objective filter values are out of range.')
    if obj_type == 1:
        if sep or not item_or_spell:
            raise ValueError('Enter an item ID for a PvP loot objective.')
        return ','.join(map(str, fields))
    if obj_type == 2:
        if not sep or not re.fullmatch(r'[0-9]{1,10}(?:,[0-9]{1,10}){0,63}', tail):
            raise ValueError('Enter comma-separated creature IDs for a PvP raid boss objective.')
        entries = list(map(int, tail.split(',')))
        if 0 in entries or any(v > 4_294_967_295 for v in entries) or len(entries) != len(set(entries)):
            raise ValueError('Enter each valid creature ID once.')
        return ','.join(map(str, fields)) + ';' + ','.join(map(str, sorted(entries)))
    if sep or not item_or_spell:
        raise ValueError('Enter a spell ID for a Silithyst turn-in objective.')
    return ','.join(map(str, fields))


def event_selector(payload, kind, goal, recipe_catalogue=None):
    if kind in PVP_EVENTS:
        return pvp_selector(payload, kind, goal)
    if kind == 'recipe_collection':
        return recipe_selector(payload, goal, recipe_catalogue=recipe_catalogue)
    selector = payload.get('event_filter')
    if not isinstance(selector, str) or len(selector) > 768:
        raise ValueError('Choose valid zone, creature or fish filters.')
    filters, separator, levels = selector.partition(';')
    if not re.fullmatch(r'[0-9]{1,10}(?:,[0-9]{1,10}){3,67}', filters):
        raise ValueError('Choose valid zone, creature or fish filters.')
    level_filters = []
    if separator:
        if kind == 'fish_filtered' or not re.fullmatch(r'[0-9]{1,3}(?:,[0-9]{1,3}){2,3}', levels):
            raise ValueError('Enter valid hunting level filters.')
        level_filters = list(map(int, levels.split(',')))
        minimum, maximum = level_filters[:2]
        if max(level_filters) > 255 or maximum and minimum > maximum:
            raise ValueError('Enter levels from 1 to 255 and a valid creature level range.')
        if len(level_filters) == 4 and not level_filters[-1]:
            level_filters.pop()
    zone, creature_type, rare, item, *entries = map(int, filters.split(','))
    if any(value > 4_294_967_295 for value in (zone, item, *entries)):
        raise ValueError('Zone, item or creature ID is out of range.')
    if kind == 'fish_filtered':
        if creature_type or rare or entries or not (zone or item):
            raise ValueError('Choose a zone, a fish item, or both.')
    elif creature_type > 15 or rare > 1 or item or 0 in entries or len(entries) != len(set(entries)):
        raise ValueError('Choose valid creature filters and enter each creature ID once.')
    elif kind == 'hunt_distinct' and entries and goal > len(entries):
        raise ValueError('The goal exceeds the number of named creatures.')
    encoded = ','.join(map(str, (zone, creature_type, rare, item, *sorted(entries))))
    return encoded + (';' + ','.join(map(str, level_filters)) if any(level_filters) else '')


PROGRESS_EXISTS_SQL = (
    "(EXISTS(SELECT 1 FROM azeroth_chronicles.award a WHERE a.id=d.id)"
    " OR EXISTS(SELECT 1 FROM azeroth_chronicles.progress p WHERE p.id=d.id AND p.amount>0)"
    " OR EXISTS(SELECT 1 FROM azeroth_chronicles.visit v WHERE v.id=d.id)"
    " OR EXISTS(SELECT 1 FROM azeroth_chronicles.hunt_discovery hd WHERE hd.id=d.id)"
    " OR EXISTS(SELECT 1 FROM azeroth_chronicles.pvp_discovery pd WHERE pd.id=d.id)"
    " OR EXISTS(SELECT 1 FROM azeroth_chronicles.pvp_target_count pt WHERE pt.id=d.id AND pt.amount>0)"
    " OR (d.kind='fish_total' AND EXISTS(SELECT 1 FROM azeroth_chronicles.fish_total ft WHERE ft.amount>0))"
    " OR (d.kind='fish_zones' AND EXISTS(SELECT 1 FROM azeroth_chronicles.fish_discovery fd WHERE fd.dimension='zone'))"
    " OR (d.kind='fish_species' AND EXISTS(SELECT 1 FROM azeroth_chronicles.fish_discovery fd WHERE fd.dimension='species')))"
)


def validate_rule(payload, allow_legacy=False, recipe_catalogue=None):
    kind = payload.get('kind')
    if allow_legacy and kind in ('visit', 'boss'):
        if payload.get('event_filter'):
            raise ValueError('Built-in criteria do not accept event filters.')
        return dict(kind=kind, target=bounded(payload, 'target', 0, 4_294_967_295),
                    goal=bounded(payload, 'goal', 1, 1_000_000),
                    points=bounded(payload, 'points', 0, 250))
    if not isinstance(kind, str) or kind not in TYPES:
        raise ValueError('Choose a supported criterion.')
    target = bounded(payload, 'target', 0, 1440*1440-1)
    goal = bounded(payload, 'goal', 1, 1_000_000)
    if TYPES[kind] is not None and target not in TYPES[kind]:
        raise ValueError('Unknown target for this criterion.')
    if kind == 'fish_window' and target//1440 == target%1440:
        raise ValueError('Choose different start and end times.')
    caps = {'fish_zones': 200, 'fish_species': 200, 'fish': 65535, 'fish_window': 65535,
            'fish_junk': 65535, 'fish_filtered': 65535, 'hunt_distinct': 500, 'recipe_collection': 5000}
    cap = caps.get(kind, 1_000_000)
    if kind == 'character_state':
        cap = {1: 80, 5: 450}.get(target, cap)
    if goal > cap:
        raise ValueError(f'Goal must be at most {cap} for this criterion.')
    rule = dict(kind=kind, target=target, goal=goal, points=bounded(payload, 'points', 0, 250))
    if kind in FILTERED_EVENTS:
        if allow_legacy and kind == 'fish_filtered' and payload.get('event_filter') in (None, ''):
            return rule
        rule['event_filter'] = event_selector(payload, kind, goal, recipe_catalogue=recipe_catalogue)
    return rule


def validated(payload, recipe_catalogue=None):
    action = payload.get('action')
    if action == 'reorder':
        return reorder_request(payload)
    if action not in ('create', 'edit', 'retire', 'restore', 'requirement', 'duplicate'):
        raise ValueError('Choose a catalogue action.')
    item = {'action': action, 'definition_id': 0 if action == 'create' else bounded(payload, 'definition_id', 1, 65535)}
    if action in ('create', 'edit', 'duplicate'):
        item.update(title=display_text(payload, 'title', 60), objective=display_text(payload, 'objective', 220),
                    icon=display_text(payload, 'icon', 60), minutes=bounded(payload, 'minutes', 0, 1440))
        if 'display_order' in payload:
            item['display_order'] = bounded(payload, 'display_order', 0, 10_000_000)
        if not re.fullmatch('[A-Za-z0-9_]+', item['icon']):
            raise ValueError('Use an in-game icon texture name.')
    if action == 'edit' and 'expected_revision' in payload:
        item['expected_revision'] = bounded(payload, 'expected_revision', 1, 65534)
        item.update(validate_rule(payload, allow_legacy=True, recipe_catalogue=recipe_catalogue))
    if action == 'duplicate':
        item.update(goal=bounded(payload, 'goal', 1, 1_000_000),
                    points=bounded(payload, 'points', 0, 250),
                    expected_revision=bounded(payload, 'expected_revision', 1, 65535))
    if action == 'requirement':
        item.update(goal=bounded(payload, 'goal', 1, 1_000_000),
                    expected_revision=bounded(payload, 'expected_revision', 1, 65534))
        if payload.get('objective') not in (None, ''):
            item['objective'] = display_text(payload, 'objective', 220)
    if action == 'create':
        item.update(validate_rule(payload, allow_legacy=False, recipe_catalogue=recipe_catalogue))
    return item


def read_recipe_catalogue(reader=read_inventory_sql):
    rows = reader(PREFIX + """
SELECT JSON_OBJECT('row','recipe','id',spell_id,'skill',skill_id,'mask',source_mask)
FROM azeroth_chronicles.recipe_catalogue ORDER BY spell_id;
COMMIT;""")
    return {str(r['id']): [int(r['skill']), int(r['mask'])] for r in rows if r.get('row') == 'recipe'}


def read_recipe_catalogue_entries(reader=read_inventory_sql):
    rows = reader(PREFIX + """
SELECT JSON_OBJECT('row','recipe','id',spell_id,'skill',skill_id,'mask',source_mask,'name',spell_name)
FROM azeroth_chronicles.recipe_catalogue ORDER BY spell_id;
COMMIT;""")
    return {
        int(r['id']): {
            'skill': int(r['skill']),
            'mask': int(r['mask']),
            'name': str(r.get('name') or ''),
        }
        for r in rows if r.get('row') == 'recipe'
    }


def read_catalogue(reader=read_inventory_sql):
    realm = realm_id()
    if not realm:
        raise DatabaseError('Chronicles is not configured for this realm.')
    rows = reader(PREFIX + f"""
SELECT JSON_OBJECT('row','realm','id',realm) FROM azeroth_chronicles.installation WHERE singleton=1 AND realm={realm};
SELECT JSON_OBJECT('row','definition','id',d.id,'revision',d.revision,'title',d.title,'objective',d.objective,'kind',d.kind,
 'target',d.target,'goal',d.goal,'points',d.points,'icon',d.icon,'minutes',d.minutes,
 'display_order',d.display_order,'event_filter',COALESCE(f.selector,''),'retired',r.definition_id IS NOT NULL,'archived',COALESCE(r.show_archive,0),
 'has_progress',{PROGRESS_EXISTS_SQL},
 'has_catch_filter',EXISTS(SELECT 1 FROM azeroth_chronicles.catch_filter cf WHERE cf.definition_id=d.id))
FROM azeroth_chronicles.definition d LEFT JOIN azeroth_chronicles.event_filter f ON f.definition_id=d.id
LEFT JOIN azeroth_chronicles.catalogue_retired r ON r.definition_id=d.id
ORDER BY d.id;
SELECT JSON_OBJECT('row','request','id',id,'definition_id',definition_id,'action',action,
 'title',title,'category',IF(action='reorder',kind,''),'ordering',IF(action='reorder',IF(status='pending',ordering,''),''),'status',status,'result',result,'previous_goal',previous_goal,'goal',goal,'when',submitted_utc)
FROM azeroth_chronicles.catalogue_request
WHERE status='pending' OR id IN (SELECT id FROM (
 SELECT id FROM azeroth_chronicles.catalogue_request ORDER BY id DESC LIMIT 64
) recent)
ORDER BY id DESC;
SELECT JSON_OBJECT('row','recipe','id',spell_id,'skill',skill_id,'mask',source_mask)
FROM azeroth_chronicles.recipe_catalogue ORDER BY spell_id;
COMMIT;""")
    if not any(row.get('row') == 'realm' and row['id'] == realm for row in rows):
        raise DatabaseError('Chronicles editor realm mismatch.')
    recipe_catalogue = {str(r['id']): [int(r['skill']), int(r['mask'])] for r in rows if r.get('row') == 'recipe'}
    return {'realm': realm, 'definitions': [r for r in rows if r.get('row') == 'definition'],
            'requests': [r for r in rows if r.get('row') == 'request'],
            'recipeCatalogue': recipe_catalogue,
            'canPublish': bool((os.environ.get('JOURNEY_HUB_CHRONICLES_CATALOGUE_DOCKER') or
                                os.environ.get('JOURNEY_HUB_CHRONICLES_CATALOGUE_DEFAULTS')))}


def check_progress(definition_id, reader=read_inventory_sql):
    if type(definition_id) is not int or not 1 <= definition_id <= 65535:
        raise ValueError('Choose a valid achievement.')
    realm = realm_id()
    if not realm:
        raise DatabaseError('Chronicles is not configured for this realm.')
    rows = reader(PREFIX + f"""
SELECT JSON_OBJECT('row','realm','id',realm) FROM azeroth_chronicles.installation WHERE singleton=1 AND realm={realm};
SELECT JSON_OBJECT('row','progress','id',d.id,'revision',d.revision,
 'has_progress',{PROGRESS_EXISTS_SQL},
 'has_catch_filter',EXISTS(SELECT 1 FROM azeroth_chronicles.catch_filter cf WHERE cf.definition_id=d.id))
FROM azeroth_chronicles.definition d WHERE d.id={definition_id} LIMIT 1;
COMMIT;""")
    if not any(row.get('row') == 'realm' and row['id'] == realm for row in rows):
        raise DatabaseError('Chronicles editor realm mismatch.')
    row = next((r for r in rows if r.get('row') == 'progress'), None)
    if not row:
        raise LookupError('Achievement not found.')
    return {'realm': realm, 'definition_id': row['id'], 'revision': row['revision'],
            'has_progress': bool(row['has_progress']), 'has_catch_filter': bool(row['has_catch_filter'])}


def sql_value(value):
    return str(value) if type(value) is int else "CONVERT(0x"+value.encode().hex()+" USING utf8mb4)"


def submit(payload, run=subprocess.run, recipe_catalogue=None, reader=read_inventory_sql):
    batch = isinstance(payload, list)
    raw_items = payload if batch else [payload]
    needs_recipes = any(isinstance(item, dict) and item.get('kind') == 'recipe_collection' for item in raw_items)
    if needs_recipes and recipe_catalogue is None:
        recipe_catalogue = read_recipe_catalogue(reader)
    items = [validated(item, recipe_catalogue=recipe_catalogue if item.get('kind') == 'recipe_collection' else None)
             for item in raw_items]
    realm = realm_id()
    if not realm:
        raise DatabaseError('The local Chronicles catalogue writer is unavailable.')
    capacity = 0 if batch else 255
    statements = [
        "START TRANSACTION;",
        f"SET @allowed = EXISTS(SELECT 1 FROM installation WHERE singleton=1 AND realm={realm} AND version_no=1)"
        f" AND (SELECT COUNT(*) FROM catalogue_request WHERE status='pending')<={capacity};",
        "SET @queued = 0;",
    ]
    for item in items:
        statements.append('INSERT INTO catalogue_request ('+','.join(item)+') SELECT '+
                          ','.join(map(sql_value,item.values()))+' WHERE @allowed;')
        statements.append("SET @queued = @queued + ROW_COUNT();")
    sql = '\n'.join(statements + ["COMMIT;", "SELECT @queued;"])
    return write(sql, len(items), run)


def cancel(payload, run=subprocess.run):
    if set(payload) != {'action', 'request_id'}:
        raise ValueError('Choose the latest pending change.')
    request_id = bounded(payload, 'request_id', 1, 2**53-1)
    realm = realm_id()
    if not realm:
        raise DatabaseError('The local Chronicles catalogue writer is unavailable.')
    return write(f'CALL cancel_latest_catalogue_request({realm},{request_id});', 1, run,
                 'Only the most recent pending change can be cancelled. Refresh the catalogue.')


def write(sql, expected_count, run, error=None):
    realm = realm_id()
    docker_file = os.environ.get('JOURNEY_HUB_CHRONICLES_CATALOGUE_DOCKER')
    filename = docker_file or os.environ.get('JOURNEY_HUB_CHRONICLES_CATALOGUE_DEFAULTS')
    if not realm or not filename:
        raise DatabaseError('The local Chronicles catalogue writer is unavailable.')
    secret_file = Path(filename)
    if (not secret_file.is_absolute() or secret_file.is_symlink() or not secret_file.is_file()
            or secret_file.stat().st_uid != os.getuid() or secret_file.stat().st_mode & 0o077):
        raise DatabaseError('The Chronicle catalogue writer file has unsafe permissions.')
    # The separate SQL identity can queue requests and verify the realm. It cannot publish.
    env = {'PATH':'/usr/bin:/bin','HOME':str(Path.home())}
    if docker_file:
        secret = secret_file.read_text(encoding='ascii').strip()
        target = container('db_container') or ''
        if not re.fullmatch('[0-9a-f]{64}', secret) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', target):
            raise DatabaseError('The Chronicle catalogue writer is misconfigured.')
        command = ['docker','exec','-i',target,'sh','-c',
                   'IFS= read -r MYSQL_PWD || exit 1; export MYSQL_PWD; '
                   'exec mysql --no-defaults --user=chronicles_catalogue --protocol=socket '
                   '--batch --skip-column-names --connect-timeout=2 azeroth_chronicles']
        sql = secret+'\n'+sql
        for name in ('DOCKER_HOST','DOCKER_CONTEXT','DOCKER_CONFIG'):
            if name in os.environ:
                env[name] = os.environ[name]
    else:
        command = ['mysql',f'--defaults-file={secret_file}','--protocol=TCP','--batch',
                   '--skip-column-names','--connect-timeout=2','azeroth_chronicles']
    try:
        result = run(command, input=sql, capture_output=True, text=True, timeout=5, env=env)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise DatabaseError('Chronicles catalogue request could not be confirmed.') from exc
    if result.returncode or result.stdout.strip() != str(expected_count):
        raise DatabaseError(error or 'Chronicles catalogue request could not be queued. Check the realm and pending list.')
    return {'ok': True}


def live_status(folder):
    """Only advertise a fresh response from the opt-in A2 worldserver."""
    import time
    try:
        path = folder / 'status'
        if abs(time.time() - path.stat().st_mtime) > 15:
            return None
        boot, ticket, state, applied, rejected = path.read_text().split()
        if state not in ('ready', 'running', 'applied', 'failed'):
            return None
        return dict(boot=int(boot), ticket=int(ticket), state=state,
                    applied=int(applied), rejected=int(rejected))
    except (OSError, ValueError):
        return None


def apply_live(payload, folder):
    """Called under the same lock as submit, cancel and sync."""
    import secrets
    import tempfile
    import time
    if realm_id() != 2:
        raise ValueError('Live publication is only available on A2.')
    status = live_status(folder)
    if not status or status['state'] == 'running':
        raise ValueError('A2 is unavailable or busy. Refresh and retry.')
    data = read_catalogue()
    pending = [row['id'] for row in data['requests'] if row['status'] == 'pending']
    if (not data['canPublish'] or set(payload) != {'action', 'pending'} or
            payload['action'] != 'apply' or pending != payload['pending'] or len(pending) > 256):
        raise ValueError('The queue changed or is unavailable. Refresh before applying.')
    ticket = secrets.randbits(52) + 1
    request = folder / 'request'
    with tempfile.NamedTemporaryFile(mode='w', dir=folder) as temp:
        temp.write(f"{status['boot']} {ticket} {int(time.time())+20} {max(pending, default=0)} {len(pending)}\n")
        temp.flush()
        try:
            os.link(temp.name, request)
        except FileExistsError:
            raise ValueError('A2 already has a publication request. Refresh shortly.') from None
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        time.sleep(0.2)
        receipt = live_status(folder)
        if not receipt or receipt['boot'] != status['boot'] or receipt['ticket'] != ticket:
            continue
        if receipt['state'] == 'failed':
            raise ValueError('A2 could not confirm the new catalogue. Refresh and check Recent changes.')
        if receipt['state'] == 'applied':
            return receipt
    raise ValueError('A2 has not confirmed publication yet. Refresh before retrying.')
