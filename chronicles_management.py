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
    'crafted_item': (0,),
    'instance_clear': (0,),
    'meta': (1, 2, 3, 4, 5, 6, 7, 8),
    'character_state': (1, 2, 3, 4, 5, 6),
}

META_CATEGORIES = {
    1: 'fish',
    2: 'visit',
    3: 'boss',
    4: 'hunt',
    5: 'pvp',
    6: 'quest',
    7: 'economy',
    8: 'professions',
}
GROUP_CATEGORIES = frozenset(META_CATEGORIES.values())
SERIES_MODES = {'set': 0, 'chain': 1}
MAX_META_CHILDREN = 64
MAX_META_SELECTOR_BYTES = 768

INSTANCE_EXPANSIONS = {0: 'Classic', 1: 'TBC', 2: 'WotLK'}
INSTANCE_TYPES = {1: 'Dungeon', 2: 'Raid'}
INSTANCE_SIZE_MODES = ((0, 'At most'), (1, 'Exact'))
INSTANCE_SIZE_MODE_NAMES = dict(INSTANCE_SIZE_MODES)
INSTANCE_CLASS_MASK_ALL = 1535
MAX_INSTANCE_BOSS_IDS = 64
MAX_INSTANCE_SELECTOR_BYTES = 768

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


CATEGORY_NAMES = {'fish': 'Fishing', 'visit': 'Exploration', 'boss': 'Dungeons & Raids', 'quest': 'Progression',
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
FILTERED_EVENTS = {'fish_filtered', 'hunt_count', 'hunt_distinct', 'recipe_collection', 'crafted_item', 'instance_clear', 'meta'} | PVP_EVENTS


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


def crafted_item_selector(payload, goal, crafted_catalogue=None):
    selector = payload.get('event_filter')
    if not isinstance(selector, str) or not selector:
        raise ValueError('Choose a crafting profession and optional crafted item ID.')
    if len(selector.encode('utf-8')) > MAX_RECIPE_SELECTOR_BYTES:
        raise ValueError(f'Crafted item filter exceeds the {MAX_RECIPE_SELECTOR_BYTES}-byte server limit.')
    if ';' in selector or not re.fullmatch(r'[0-9]{1,10},[0-9]{1,10}', selector):
        raise ValueError('Choose a valid crafting profession and item ID (0 for any item).')
    skill_id, item_id = map(int, selector.split(','))
    if skill_id not in RECIPE_PROFESSIONS:
        raise ValueError('Choose a supported crafting profession (gathering professions are excluded).')
    if item_id > 4_294_967_295:
        raise ValueError('Crafted item ID is out of range.')
    if item_id > 0 and crafted_catalogue is not None:
        if not crafted_catalogue:
            raise ValueError('Crafted item catalogue is unavailable. Prepare the local profession assets first.')
        allowed = crafted_catalogue.get(skill_id)
        if allowed is None:
            allowed = crafted_catalogue.get(str(skill_id))
        if not allowed or item_id not in allowed:
            raise ValueError(f'Item #{item_id} is not crafted by {RECIPE_PROFESSIONS[skill_id]}.')
    return f'{skill_id},{item_id}'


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


def instance_key(map_id, difficulty, wing_id=0):
    return f'{int(map_id)}:{int(difficulty)}:{int(wing_id)}'


def instance_clear_selector(payload, goal, instance_catalogue=None):
    selector = payload.get('event_filter')
    if not isinstance(selector, str) or not selector:
        raise ValueError('Choose a dungeon or raid and group size rules.')
    if len(selector.encode('utf-8')) > MAX_INSTANCE_SELECTOR_BYTES:
        raise ValueError(f'Instance clear filter exceeds the {MAX_INSTANCE_SELECTOR_BYTES}-byte server limit.')
    head, sep, tail = selector.partition(';')
    if not re.fullmatch(r'[0-9]{1,10}(?:,[0-9]{1,10}){9}', head):
        raise ValueError('Choose a valid dungeon or raid, difficulty, group size, class, and level filter.')
    (map_id, difficulty, wing_id, size_mode, group_size, class_mask,
     min_level, max_level, level_mode, level_arg) = map(int, head.split(','))
    if not 1 <= map_id <= 65535:
        raise ValueError('Choose a valid dungeon or raid map.')
    if difficulty > 3:
        raise ValueError('Choose a valid instance difficulty.')
    if wing_id > 65535:
        raise ValueError('Choose a valid instance wing.')
    if size_mode not in (0, 1):
        raise ValueError('Choose either At most or Exact group size mode.')
    if not 1 <= group_size <= 40:
        raise ValueError('Group size must be between 1 and 40.')
    if (class_mask & ~INSTANCE_CLASS_MASK_ALL) != 0:
        raise ValueError('Choose valid character classes.')
    if level_mode not in (0, 1, 2, 3):
        raise ValueError('Choose a valid level rule mode.')
    if level_mode == 0:
        if level_arg != 0:
            raise ValueError('Level offset is only valid for boss-relative level modes.')
        if min_level > 80 or max_level > 80:
            raise ValueError('Custom minimum and maximum levels must be between 0 (any) and 80.')
        if min_level and max_level and min_level > max_level:
            raise ValueError('Minimum level cannot exceed maximum level.')
    else:
        if min_level != 0 or max_level != 0:
            raise ValueError('Custom min/max levels cannot be combined with a boss-relative level mode.')
        if level_arg > 79 or (level_mode == 3 and level_arg < 1):
            raise ValueError('Boss-relative level offset must be within the supported range (0-79; 1-79 below boss).')
    bosses = []
    if sep:
        if not tail or not re.fullmatch(r'[0-9]{1,10}(?:,[0-9]{1,10})*', tail):
            raise ValueError('Enter comma-separated numeric boss encounter IDs.')
        raw_bosses = list(map(int, tail.split(',')))
        if 0 in raw_bosses or any(v > 65535 for v in raw_bosses):
            raise ValueError('Boss encounter IDs must be valid positive integers.')
        seen = set()
        dupes = []
        for eid in raw_bosses:
            if eid in seen and eid not in dupes:
                dupes.append(eid)
            seen.add(eid)
        if dupes:
            raise ValueError('Duplicate boss encounter IDs are not allowed: ' + ', '.join(map(str, dupes)) + '.')
        if len(raw_bosses) > MAX_INSTANCE_BOSS_IDS:
            raise ValueError(f'Select at most {MAX_INSTANCE_BOSS_IDS} bosses.')
        bosses = sorted(raw_bosses)
    canonical = (f'{map_id},{difficulty},{wing_id},{size_mode},{group_size},{class_mask},'
                 f'{min_level},{max_level},{level_mode},{level_arg}'
                 + (';' + ','.join(map(str, bosses)) if bosses else ''))
    if len(canonical.encode('utf-8')) > MAX_INSTANCE_SELECTOR_BYTES:
        raise ValueError(f'Instance clear filter exceeds the {MAX_INSTANCE_SELECTOR_BYTES}-byte server limit.')
    if instance_catalogue is not None:
        if not instance_catalogue:
            raise ValueError('Realm instance catalogue is unavailable. Populate instance_catalogue first.')
        entry = instance_catalogue.get(instance_key(map_id, difficulty, wing_id))
        if entry is None:
            raise ValueError(
                f'Instance ({map_id}, difficulty {difficulty}, wing {wing_id}) is not available on this realm.'
            )
        max_players = int(entry['max_players'])
        if group_size > max_players:
            raise ValueError(
                f"Group size ({group_size}) exceeds the {max_players}-player limit for "
                f"{entry['name']} ({entry['difficulty_label']})."
            )
        entry_bosses = list(entry.get('bosses', ()))
        boss_by_id = {int(b['encounter_id']): b for b in entry_bosses}
        if not boss_by_id:
            raise ValueError(f"No bosses are catalogued for {entry['name']} ({entry['difficulty_label']}).")
        if bosses:
            mismatches = [str(eid) for eid in bosses if eid not in boss_by_id]
            if mismatches:
                raise ValueError(
                    f"Boss encounter IDs not in {entry['name']} ({entry['difficulty_label']}): "
                    + ', '.join(mismatches) + '.'
                )
            required_bosses = [boss_by_id[eid] for eid in bosses]
        else:
            required_bosses = entry_bosses
        if level_mode > 0:
            ref_level = max((int(b.get('boss_level', 0)) for b in required_bosses), default=0)
            if ref_level <= 0:
                raise ValueError(
                    f"Boss level metadata is unavailable for {entry['name']} ({entry['difficulty_label']})."
                )
            if level_mode == 1 and ref_level - level_arg > 80:
                raise ValueError(
                    f"Reference boss is level {ref_level}; Within ±{level_arg} requires minimum level "
                    f"{ref_level - level_arg}, above the level 80 cap. Increase the range or use a Custom level range."
                )
            if level_mode == 3 and level_arg >= ref_level:
                raise ValueError(
                    f"Offset -{level_arg} would require level {ref_level - level_arg} for a level {ref_level} reference boss."
                )
    return canonical


def meta_selector(payload, goal, definitions_by_id=None, self_id=None):
    selector = payload.get('event_filter')
    if not isinstance(selector, str) or not selector:
        raise ValueError('Choose at least one child achievement for a Meta-Achievement.')
    if len(selector.encode('utf-8')) > MAX_META_SELECTOR_BYTES:
        raise ValueError(f'Meta-Achievement filter exceeds the {MAX_META_SELECTOR_BYTES}-byte server limit.')
    if ';' in selector or not re.fullmatch(r'[0-9]{1,5}(?:,[0-9]{1,5})*', selector):
        raise ValueError('Enter comma-separated numeric child achievement IDs.')
    raw_ids = list(map(int, selector.split(',')))
    if any(not 1 <= cid <= 65535 for cid in raw_ids):
        raise ValueError('Child achievement IDs must be between 1 and 65535.')
    seen = set()
    dupes = []
    for cid in raw_ids:
        if cid in seen and cid not in dupes:
            dupes.append(cid)
        seen.add(cid)
    if dupes:
        raise ValueError('Duplicate child achievement IDs are not allowed: ' + ', '.join(map(str, dupes)) + '.')
    if len(raw_ids) > MAX_META_CHILDREN:
        raise ValueError(f'Select at most {MAX_META_CHILDREN} child achievements.')
    if self_id and self_id in seen:
        raise ValueError('A Meta-Achievement cannot reference itself.')
    if goal > len(raw_ids):
        raise ValueError(f'Goal ({goal}) exceeds the {len(raw_ids)} selected child achievements.')
    if definitions_by_id is not None:
        missing = [str(cid) for cid in raw_ids if cid not in definitions_by_id]
        if missing:
            raise ValueError('Unknown child achievement IDs: ' + ', '.join(missing) + '.')
        nested = [str(cid) for cid in raw_ids if definitions_by_id[cid].get('kind') == 'meta']
        if nested:
            raise ValueError('Meta-Achievements cannot reference other Meta-Achievements (depth-1 only): '
                             + ', '.join(nested) + '.')
    canonical = ','.join(map(str, sorted(raw_ids)))
    if len(canonical.encode('utf-8')) > MAX_META_SELECTOR_BYTES:
        raise ValueError(f'Meta-Achievement filter exceeds the {MAX_META_SELECTOR_BYTES}-byte server limit.')
    return canonical


def optional_text(payload, key, limit):
    value = payload.get(key)
    if value is None:
        return ''
    if not isinstance(value, str):
        raise ValueError(f'Enter {key} as plain text.')
    value = value.strip()
    if len(value.encode('utf-8')) > limit or any(ch in value for ch in '|\r\n\t\0'):
        raise ValueError(f'Enter {key} using up to {limit} bytes of plain text.')
    return value


def group_request(payload, definitions_by_id=None, groups_by_id=None):
    action = payload.get('action')
    if action == 'group_reorder':
        category, before, after = (payload.get(key) for key in ('category', 'before', 'after'))
        if not isinstance(category, str) or category not in GROUP_CATEGORIES:
            raise ValueError('Choose a valid category to reorder series.')
        for ids in (before, after):
            if (not isinstance(ids, list) or not 2 <= len(ids) <= 65535
                    or any(type(id_) is not int or not 1 <= id_ <= 65535 for id_ in ids)
                    or len(set(ids)) != len(ids)):
                raise ValueError('Choose a valid series order.')
        if before == after or set(before) != set(after):
            raise ValueError('Reorder the same series within one category.')
        ordering = ':'.join(','.join(map(str, ids)) for ids in (before, after))
        return dict(action='group_reorder', kind=category, title=CATEGORY_NAMES[category] + ' series order',
                    ordering=ordering)
    if action == 'group_delete':
        gid = bounded(payload, 'group_id', 1, 65535)
        if groups_by_id is not None and gid not in groups_by_id:
            raise ValueError(f'Series #{gid} does not exist.')
        return dict(action='group_delete', definition_id=0, group_id=gid)
    # group_create / group_edit
    category = payload.get('category')
    if not isinstance(category, str) or category not in GROUP_CATEGORIES:
        raise ValueError('Choose an achievement category for this series.')
    title = display_text(payload, 'title', 60)
    subtitle = optional_text(payload, 'subtitle', 160)
    icon = optional_text(payload, 'icon', 60)
    if icon and not re.fullmatch('[A-Za-z0-9_]+', icon):
        raise ValueError('Use an in-game icon texture name for the series icon.')
    mode = payload.get('series_mode', 'set')
    if mode not in SERIES_MODES:
        raise ValueError("series_mode must be 'set' or 'chain'.")
    raw_meta = payload.get('meta_definition_id', 0)
    if raw_meta is None:
        raw_meta = 0
    if type(raw_meta) is not int or not 0 <= raw_meta <= 65535:
        raise ValueError('meta_definition_id must be 0 (none) or an existing Meta-Achievement ID.')
    if raw_meta and definitions_by_id is not None:
        meta_def = definitions_by_id.get(raw_meta)
        if not meta_def or meta_def.get('kind') != 'meta':
            raise ValueError(f'Achievement #{raw_meta} is not an existing Meta-Achievement.')
    item = dict(
        action=action,
        definition_id=raw_meta,
        title=title,
        objective=subtitle,
        kind=category,
        target=SERIES_MODES[mode],
        icon=icon,
    )
    if 'display_order' in payload:
        item['display_order'] = bounded(payload, 'display_order', 0, 10_000_000)
    if action == 'group_edit':
        gid = bounded(payload, 'group_id', 1, 65535)
        if groups_by_id is not None and gid not in groups_by_id:
            raise ValueError(f'Series #{gid} does not exist.')
        item['group_id'] = gid
    else:
        item['group_id'] = None
    return item


def event_selector(payload, kind, goal, recipe_catalogue=None, instance_catalogue=None,
                   definitions_by_id=None, self_id=None, crafted_catalogue=None):
    if kind in PVP_EVENTS:
        return pvp_selector(payload, kind, goal)
    if kind == 'recipe_collection':
        return recipe_selector(payload, goal, recipe_catalogue=recipe_catalogue)
    if kind == 'crafted_item':
        return crafted_item_selector(payload, goal, crafted_catalogue=crafted_catalogue)
    if kind == 'instance_clear':
        return instance_clear_selector(payload, goal, instance_catalogue=instance_catalogue)
    if kind == 'meta':
        return meta_selector(payload, goal, definitions_by_id=definitions_by_id, self_id=self_id)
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
    " OR EXISTS(SELECT 1 FROM azeroth_chronicles.instance_run_progress irp WHERE irp.id=d.id AND (irp.boss_mask>0 OR irp.completed=1))"
    " OR (d.kind='fish_total' AND EXISTS(SELECT 1 FROM azeroth_chronicles.fish_total ft WHERE ft.amount>0))"
    " OR (d.kind='fish_zones' AND EXISTS(SELECT 1 FROM azeroth_chronicles.fish_discovery fd WHERE fd.dimension='zone'))"
    " OR (d.kind='fish_species' AND EXISTS(SELECT 1 FROM azeroth_chronicles.fish_discovery fd WHERE fd.dimension='species')))"
)


def validate_rule(payload, allow_legacy=False, recipe_catalogue=None, instance_catalogue=None,
                  definitions_by_id=None, self_id=None, crafted_catalogue=None):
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
            'fish_junk': 65535, 'fish_filtered': 65535, 'hunt_distinct': 500, 'recipe_collection': 5000,
            'instance_clear': 1000, 'meta': MAX_META_CHILDREN}
    cap = caps.get(kind, 1_000_000)
    if kind == 'character_state':
        cap = {1: 80, 5: 450}.get(target, cap)
    if goal > cap:
        raise ValueError(f'Goal must be at most {cap} for this criterion.')
    rule = dict(kind=kind, target=target, goal=goal, points=bounded(payload, 'points', 0, 250))
    if kind in FILTERED_EVENTS:
        if allow_legacy and kind == 'fish_filtered' and payload.get('event_filter') in (None, ''):
            return rule
        rule['event_filter'] = event_selector(
            payload, kind, goal,
            recipe_catalogue=recipe_catalogue,
            instance_catalogue=instance_catalogue,
            definitions_by_id=definitions_by_id,
            self_id=self_id,
            crafted_catalogue=crafted_catalogue,
        )
    return rule


def validated(payload, recipe_catalogue=None, instance_catalogue=None,
              definitions_by_id=None, groups_by_id=None, crafted_catalogue=None):
    action = payload.get('action')
    if action == 'reorder':
        return reorder_request(payload)
    if action in ('group_create', 'group_edit', 'group_delete', 'group_reorder'):
        return group_request(payload, definitions_by_id=definitions_by_id, groups_by_id=groups_by_id)
    if action not in ('create', 'edit', 'retire', 'restore', 'requirement', 'duplicate'):
        raise ValueError('Choose a catalogue action.')
    item = {'action': action, 'definition_id': 0 if action == 'create' else bounded(payload, 'definition_id', 1, 65535)}
    if action in ('create', 'edit', 'duplicate'):
        item.update(title=display_text(payload, 'title', 60), objective=display_text(payload, 'objective', 220),
                    icon=display_text(payload, 'icon', 60), minutes=bounded(payload, 'minutes', 0, 1440))
        if 'display_order' in payload:
            item['display_order'] = bounded(payload, 'display_order', 0, 10_000_000)
        if 'group_id' in payload:
            raw_gid = payload.get('group_id')
            if raw_gid is None or raw_gid == 0:
                item['group_id'] = None
            else:
                gid = bounded(payload, 'group_id', 1, 65535)
                if groups_by_id is not None and gid not in groups_by_id:
                    raise ValueError(f'Series #{gid} does not exist.')
                item['group_id'] = gid
        if not re.fullmatch('[A-Za-z0-9_]+', item['icon']):
            raise ValueError('Use an in-game icon texture name.')
    if action == 'edit' and 'expected_revision' in payload:
        item['expected_revision'] = bounded(payload, 'expected_revision', 1, 65534)
        item.update(validate_rule(payload, allow_legacy=True, recipe_catalogue=recipe_catalogue,
                                  instance_catalogue=instance_catalogue,
                                  definitions_by_id=definitions_by_id, self_id=item['definition_id'],
                                  crafted_catalogue=crafted_catalogue))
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
        item.update(validate_rule(payload, allow_legacy=False, recipe_catalogue=recipe_catalogue,
                                  instance_catalogue=instance_catalogue,
                                  definitions_by_id=definitions_by_id,
                                  crafted_catalogue=crafted_catalogue))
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


def build_instance_catalogue(rows):
    """Assemble keyed instance -> ordered bosses map from SQL JSON_OBJECT rows."""
    catalogue = {}
    for r in rows:
        if r.get('row') == 'instance':
            key = instance_key(r['map_id'], r['difficulty'], r.get('wing_id', 0))
            exp = int(r['expansion'])
            itype = int(r['instance_type'])
            catalogue[key] = {
                'key': key,
                'map_id': int(r['map_id']),
                'difficulty': int(r['difficulty']),
                'wing_id': int(r.get('wing_id', 0)),
                'instance_type': itype,
                'type_label': INSTANCE_TYPES.get(itype, 'Instance'),
                'expansion': exp,
                'expansion_label': INSTANCE_EXPANSIONS.get(exp, 'Unknown'),
                'max_players': int(r['max_players']),
                'name': str(r['name']),
                'difficulty_label': str(r['difficulty_label']),
                'bosses': [],
            }
    for r in rows:
        if r.get('row') == 'instance_boss':
            key = instance_key(r['map_id'], r['difficulty'], r.get('wing_id', 0))
            inst = catalogue.get(key)
            if inst is None:
                continue
            role = int(r.get('boss_role', 0))
            inst['bosses'].append({
                'encounter_id': int(r['encounter_id']),
                'order_index': int(r['order_index']),
                'bit_index': int(r['bit_index']),
                'name': str(r['name']),
                'credit_type': int(r['credit_type']),
                'credit_entry': int(r['credit_entry']),
                'boss_role': role,
                'boss_level': int(r.get('boss_level', 0)),
                'is_final_boss': role == 1,
                'is_bonus_boss': role == 2,
            })
    for inst in catalogue.values():
        inst['bosses'].sort(key=lambda b: (b['order_index'], b['encounter_id']))
        inst['boss_count'] = len(inst['bosses'])
        inst['final_boss_names'] = [b['name'] for b in inst['bosses'] if b['is_final_boss']]
        inst['max_boss_level'] = max((b['boss_level'] for b in inst['bosses']), default=0)
    return catalogue


def read_instance_catalogue(reader=read_inventory_sql):
    rows = reader(PREFIX + """
SELECT JSON_OBJECT('row','instance','map_id',map_id,'difficulty',difficulty,'wing_id',wing_id,
 'instance_type',instance_type,'expansion',expansion,'max_players',max_players,
 'name',name,'difficulty_label',difficulty_label)
FROM azeroth_chronicles.instance_catalogue ORDER BY expansion,instance_type,name,wing_id,difficulty;
SELECT JSON_OBJECT('row','instance_boss','map_id',map_id,'difficulty',difficulty,'wing_id',wing_id,
 'encounter_id',encounter_id,'order_index',order_index,'bit_index',bit_index,
 'name',boss_name,'credit_type',credit_type,'credit_entry',credit_entry,'boss_role',boss_role,'boss_level',boss_level)
FROM azeroth_chronicles.instance_boss_catalogue ORDER BY map_id,difficulty,wing_id,order_index,encounter_id;
COMMIT;""")
    return build_instance_catalogue(rows)


class InstanceCatalogueProvider:
    """In-memory cached read-only provider for realm dungeon/raid & boss catalogues."""

    def __init__(self, loader=None):
        self._loader = loader
        self._cache = None

    def clear_cache(self):
        self._cache = None

    def _catalogue(self):
        if self._cache is None:
            loader = self._loader or read_instance_catalogue
            self._cache = loader()
        return self._cache

    def list_instances(self, expansion=None, instance_type=None, query=None):
        realm = realm_id()
        if not realm:
            raise DatabaseError('Chronicles is not configured for this realm.')
        cat = self._catalogue()
        if expansion is not None and expansion not in INSTANCE_EXPANSIONS:
            raise ValueError('expansion must be 0 (Classic), 1 (TBC), or 2 (WotLK).')
        if instance_type is not None and instance_type not in INSTANCE_TYPES:
            raise ValueError('type must be dungeon (1) or raid (2).')
        needle = (query or '').strip().casefold()
        items = []
        for entry in cat.values():
            if expansion is not None and entry['expansion'] != expansion:
                continue
            if instance_type is not None and entry['instance_type'] != instance_type:
                continue
            if needle and needle not in entry['name'].casefold() and needle not in entry['difficulty_label'].casefold():
                continue
            items.append({
                'key': entry['key'],
                'map_id': entry['map_id'],
                'difficulty': entry['difficulty'],
                'wing_id': entry['wing_id'],
                'name': entry['name'],
                'difficulty_label': entry['difficulty_label'],
                'instance_type': entry['instance_type'],
                'type_label': entry['type_label'],
                'expansion': entry['expansion'],
                'expansion_label': entry['expansion_label'],
                'max_players': entry['max_players'],
                'boss_count': entry['boss_count'],
                'final_boss_names': entry['final_boss_names'],
                'max_boss_level': entry.get('max_boss_level', 0),
            })
        items.sort(key=lambda e: (e['expansion'], e['instance_type'], e['name'].casefold(), e['wing_id'], e['difficulty']))
        return {
            'realm': realm,
            'total_count': len(items),
            'instances': items,
        }

    def list_bosses(self, map_id, difficulty, wing_id=0):
        realm = realm_id()
        if not realm:
            raise DatabaseError('Chronicles is not configured for this realm.')
        if type(map_id) is not int or not 1 <= map_id <= 65535:
            raise ValueError('map_id must be a positive integer.')
        if type(difficulty) is not int or not 0 <= difficulty <= 3:
            raise ValueError('difficulty must be between 0 and 3.')
        if type(wing_id) is not int or not 0 <= wing_id <= 65535:
            raise ValueError('wing_id must be between 0 and 65535.')
        cat = self._catalogue()
        entry = cat.get(instance_key(map_id, difficulty, wing_id))
        if entry is None:
            raise LookupError(f'Instance ({map_id}, difficulty {difficulty}, wing {wing_id}) not found on this realm.')
        return {
            'realm': realm,
            'instance': {
                'key': entry['key'],
                'map_id': entry['map_id'],
                'difficulty': entry['difficulty'],
                'wing_id': entry['wing_id'],
                'name': entry['name'],
                'difficulty_label': entry['difficulty_label'],
                'instance_type': entry['instance_type'],
                'type_label': entry['type_label'],
                'expansion': entry['expansion'],
                'expansion_label': entry['expansion_label'],
                'max_players': entry['max_players'],
            },
            'total_count': len(entry['bosses']),
            'bosses': entry['bosses'],
        }


def list_groups(category=None, reader=read_inventory_sql):
    realm = realm_id()
    if not realm:
        raise DatabaseError('Chronicles is not configured for this realm.')
    if category is not None:
        if not isinstance(category, str) or category not in GROUP_CATEGORIES:
            raise ValueError('category must be one of: ' + ', '.join(sorted(GROUP_CATEGORIES)) + '.')
    rows = reader(PREFIX + f"""
SELECT JSON_OBJECT('row','realm','id',realm) FROM azeroth_chronicles.installation WHERE singleton=1 AND realm={realm};
SELECT JSON_OBJECT('row','group','id',g.id,'category',g.category,'title',g.title,'subtitle',g.subtitle,
 'icon',g.icon,'series_mode',g.series_mode,'meta_definition_id',COALESCE(g.meta_definition_id,0),'display_order',g.display_order)
FROM azeroth_chronicles.achievement_group g
ORDER BY COALESCE(NULLIF(g.display_order,0),g.id*100),g.id;
SELECT JSON_OBJECT('row','member','id',d.id,'group_id',d.group_id)
FROM azeroth_chronicles.definition d
LEFT JOIN azeroth_chronicles.catalogue_retired r ON r.definition_id=d.id
WHERE d.group_id IS NOT NULL AND r.definition_id IS NULL
ORDER BY COALESCE(NULLIF(d.display_order,0),d.id*100),d.id;
COMMIT;""")
    if not any(row.get('row') == 'realm' and row['id'] == realm for row in rows):
        raise DatabaseError('Chronicles group realm mismatch.')
    members_by_group = {}
    for r in rows:
        if r.get('row') == 'member':
            members_by_group.setdefault(int(r['group_id']), []).append(int(r['id']))
    items = []
    for r in rows:
        if r.get('row') != 'group':
            continue
        if category is not None and r.get('category') != category:
            continue
        gid = int(r['id'])
        items.append({
            'id': gid,
            'category': str(r['category']),
            'title': str(r['title']),
            'subtitle': str(r.get('subtitle') or ''),
            'icon': str(r.get('icon') or ''),
            'series_mode': 'chain' if r.get('series_mode') == 'chain' else 'set',
            'meta_definition_id': int(r.get('meta_definition_id') or 0),
            'display_order': int(r.get('display_order') or 0),
            'member_ids': members_by_group.get(gid, []),
        })
    return {'realm': realm, 'total_count': len(items), 'groups': items}


def read_catalogue(reader=read_inventory_sql):
    realm = realm_id()
    if not realm:
        raise DatabaseError('Chronicles is not configured for this realm.')
    rows = reader(PREFIX + f"""
SELECT JSON_OBJECT('row','realm','id',realm) FROM azeroth_chronicles.installation WHERE singleton=1 AND realm={realm};
SELECT JSON_OBJECT('row','definition','id',d.id,'revision',d.revision,'title',d.title,'objective',d.objective,'kind',d.kind,
 'target',d.target,'goal',d.goal,'points',d.points,'icon',d.icon,'minutes',d.minutes,
 'display_order',d.display_order,'group_id',COALESCE(d.group_id,0),'event_filter',COALESCE(f.selector,''),'retired',r.definition_id IS NOT NULL,'archived',COALESCE(r.show_archive,0),
 'has_progress',{PROGRESS_EXISTS_SQL},
 'has_catch_filter',EXISTS(SELECT 1 FROM azeroth_chronicles.catch_filter cf WHERE cf.definition_id=d.id))
FROM azeroth_chronicles.definition d LEFT JOIN azeroth_chronicles.event_filter f ON f.definition_id=d.id
LEFT JOIN azeroth_chronicles.catalogue_retired r ON r.definition_id=d.id
ORDER BY d.id;
SELECT JSON_OBJECT('row','group','id',g.id,'category',g.category,'title',g.title,'subtitle',g.subtitle,
 'icon',g.icon,'series_mode',g.series_mode,'meta_definition_id',COALESCE(g.meta_definition_id,0),'display_order',g.display_order)
FROM azeroth_chronicles.achievement_group g
ORDER BY COALESCE(NULLIF(g.display_order,0),g.id*100),g.id;
SELECT JSON_OBJECT('row','request','id',id,'definition_id',definition_id,'group_id',COALESCE(group_id,0),'action',action,
 'title',title,'category',IF(action IN('reorder','group_reorder'),kind,''),'ordering',IF(action IN('reorder','group_reorder'),IF(status='pending',ordering,''),''),'status',status,'result',result,'previous_goal',previous_goal,'goal',goal,'when',submitted_utc)
FROM azeroth_chronicles.catalogue_request
WHERE status='pending' OR id IN (SELECT id FROM (
 SELECT id FROM azeroth_chronicles.catalogue_request ORDER BY id DESC LIMIT 64
) recent)
ORDER BY id DESC;
SELECT JSON_OBJECT('row','recipe','id',spell_id,'skill',skill_id,'mask',source_mask)
FROM azeroth_chronicles.recipe_catalogue ORDER BY spell_id;
SELECT JSON_OBJECT('row','instance','map_id',map_id,'difficulty',difficulty,'wing_id',wing_id,
 'instance_type',instance_type,'expansion',expansion,'max_players',max_players,
 'name',name,'difficulty_label',difficulty_label)
FROM azeroth_chronicles.instance_catalogue ORDER BY expansion,instance_type,name,wing_id,difficulty;
SELECT JSON_OBJECT('row','instance_boss','map_id',map_id,'difficulty',difficulty,'wing_id',wing_id,
 'encounter_id',encounter_id,'order_index',order_index,'bit_index',bit_index,
 'name',boss_name,'credit_type',credit_type,'credit_entry',credit_entry,'boss_role',boss_role,'boss_level',boss_level)
FROM azeroth_chronicles.instance_boss_catalogue ORDER BY map_id,difficulty,wing_id,order_index,encounter_id;
COMMIT;""")
    if not any(row.get('row') == 'realm' and row['id'] == realm for row in rows):
        raise DatabaseError('Chronicles editor realm mismatch.')
    recipe_catalogue = {str(r['id']): [int(r['skill']), int(r['mask'])] for r in rows if r.get('row') == 'recipe'}
    instance_catalogue = build_instance_catalogue(rows)
    groups = [{
        'id': int(r['id']),
        'category': str(r['category']),
        'title': str(r['title']),
        'subtitle': str(r.get('subtitle') or ''),
        'icon': str(r.get('icon') or ''),
        'series_mode': 'chain' if r.get('series_mode') == 'chain' else 'set',
        'meta_definition_id': int(r.get('meta_definition_id') or 0),
        'display_order': int(r.get('display_order') or 0),
    } for r in rows if r.get('row') == 'group']
    return {'realm': realm, 'definitions': [r for r in rows if r.get('row') == 'definition'],
            'groups': groups,
            'requests': [r for r in rows if r.get('row') == 'request'],
            'recipeCatalogue': recipe_catalogue,
            'instanceCatalogue': instance_catalogue,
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
    if value is None:
        return 'NULL'
    return str(value) if type(value) is int else "CONVERT(0x"+value.encode().hex()+" USING utf8mb4)"


def submit(payload, run=subprocess.run, recipe_catalogue=None, instance_catalogue=None,
           definitions_by_id=None, groups_by_id=None, reader=read_inventory_sql, crafted_catalogue=None):
    batch = isinstance(payload, list)
    raw_items = payload if batch else [payload]
    needs_recipes = any(isinstance(item, dict) and item.get('kind') == 'recipe_collection' for item in raw_items)
    needs_crafted = any(isinstance(item, dict) and item.get('kind') == 'crafted_item' for item in raw_items)
    needs_instances = any(isinstance(item, dict) and item.get('kind') == 'instance_clear' for item in raw_items)
    needs_meta_or_groups = any(
        isinstance(item, dict) and (
            item.get('kind') == 'meta'
            or str(item.get('action') or '').startswith('group_')
            or (item.get('group_id') not in (None, 0))
        )
        for item in raw_items
    )
    if needs_recipes and recipe_catalogue is None:
        recipe_catalogue = read_recipe_catalogue(reader)
    if needs_crafted and crafted_catalogue is None:
        from professions import SkillsProvider
        crafted_catalogue = SkillsProvider().crafted_item_map()
    if needs_instances and instance_catalogue is None:
        instance_catalogue = read_instance_catalogue(reader)
    if needs_meta_or_groups and (definitions_by_id is None or groups_by_id is None):
        if reader is read_inventory_sql and not batch:
            cat = read_catalogue(reader=reader)
            if definitions_by_id is None:
                definitions_by_id = {d['id']: d for d in cat['definitions']}
            if groups_by_id is None:
                groups_by_id = {g['id']: g for g in cat.get('groups', [])}
    items = [validated(
                item,
                recipe_catalogue=recipe_catalogue if item.get('kind') == 'recipe_collection' else None,
                crafted_catalogue=crafted_catalogue if item.get('kind') == 'crafted_item' else None,
                instance_catalogue=instance_catalogue if item.get('kind') == 'instance_clear' else None,
                definitions_by_id=definitions_by_id,
                groups_by_id=groups_by_id,
             )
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
