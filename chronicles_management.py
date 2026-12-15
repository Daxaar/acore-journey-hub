"""Validated Chronicle catalogue requests. Only worldserver startup publishes them."""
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
    'fish_twilight': (0,),
    'fish_junk': (0,),
    'fish_filtered': (0,),
    'hunt_count': (0,),
    'hunt_distinct': (0,),
    'character_state': (1, 2, 3, 4, 5),
}


CATEGORY_NAMES = {'fish': 'Fishing', 'visit': 'Exploration', 'boss': 'Dungeons', 'quest': 'Progression',
                  'hunt': 'Combat & Hunting', 'economy': 'Commerce', 'professions': 'Professions', 'archived': 'Archived'}


def reorder_request(payload):
    category, before, after = (payload.get(key) for key in ('category', 'before', 'after'))
    if not isinstance(category, str) or category not in CATEGORY_NAMES:
        raise ValueError('Choose an achievement category.')
    for ids in (before, after):
        if (not isinstance(ids, list) or not 2 <= len(ids) <= 96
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


FILTERED_EVENTS = {'fish_filtered', 'hunt_count', 'hunt_distinct'}


def event_selector(payload, kind, goal):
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


def validated(payload):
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
        kind = payload.get('kind')
        if not isinstance(kind, str) or kind not in TYPES:
            raise ValueError('Choose a supported criterion.')
        target = bounded(payload, 'target', 0, 1440*1440-1)
        goal = bounded(payload, 'goal', 1, 1_000_000)
        if TYPES[kind] is not None and target not in TYPES[kind]:
            raise ValueError('Unknown target for this criterion.')
        if kind == 'fish_window' and target//1440 == target%1440:
            raise ValueError('Choose different start and end times.')
        caps = {'fish_zones': 200, 'fish_species': 200, 'fish': 65535, 'fish_window': 65535,
                'fish_twilight': 65535, 'fish_junk': 65535, 'fish_filtered': 65535, 'hunt_distinct': 500}
        cap = caps.get(kind, 1_000_000)
        if kind == 'character_state':
            cap = {1: 80, 5: 450}.get(target, cap)
        if goal > cap:
            raise ValueError(f'Goal must be at most {cap} for this criterion.')
        item.update(kind=kind, target=target, goal=goal, points=bounded(payload, 'points', 0, 250))
        if kind in FILTERED_EVENTS:
            item['event_filter'] = event_selector(payload, kind, goal)
    return item


def read_catalogue(reader=read_inventory_sql):
    realm = realm_id()
    if not realm:
        raise DatabaseError('Chronicles is not configured for this realm.')
    rows = reader(PREFIX + f"""
SELECT JSON_OBJECT('row','realm','id',realm) FROM azeroth_chronicles.installation WHERE singleton=1 AND realm={realm};
SELECT JSON_OBJECT('row','definition','id',d.id,'revision',d.revision,'title',d.title,'objective',d.objective,'kind',d.kind,
 'target',d.target,'goal',d.goal,'points',d.points,'icon',d.icon,'minutes',d.minutes,
 'display_order',d.display_order,'event_filter',COALESCE(f.selector,''),'retired',r.definition_id IS NOT NULL,'archived',COALESCE(r.show_archive,0))
FROM azeroth_chronicles.definition d LEFT JOIN azeroth_chronicles.event_filter f ON f.definition_id=d.id
LEFT JOIN azeroth_chronicles.catalogue_retired r ON r.definition_id=d.id
ORDER BY d.id LIMIT 96;
SELECT JSON_OBJECT('row','request','id',id,'definition_id',definition_id,'action',action,
 'title',title,'category',IF(action='reorder',kind,''),'ordering',IF(action='reorder',IF(status='pending',ordering,''),''),'status',status,'result',result,'previous_goal',previous_goal,'goal',goal,'when',submitted_utc)
FROM azeroth_chronicles.catalogue_request ORDER BY id DESC LIMIT 32;
COMMIT;""")
    if not any(row.get('row') == 'realm' and row['id'] == realm for row in rows):
        raise DatabaseError('Chronicles editor realm mismatch.')
    return {'realm': realm, 'definitions': [r for r in rows if r.get('row') == 'definition'],
            'requests': [r for r in rows if r.get('row') == 'request'],
            'canPublish': bool((os.environ.get('JOURNEY_HUB_CHRONICLES_CATALOGUE_DOCKER') or
                                os.environ.get('JOURNEY_HUB_CHRONICLES_CATALOGUE_DEFAULTS')))}


def sql_value(value):
    return str(value) if type(value) is int else "CONVERT(0x"+value.encode().hex()+" USING utf8mb4)"


def submit(payload, run=subprocess.run):
    batch = isinstance(payload, list)
    items = [validated(item) for item in (payload if batch else [payload])]
    realm = realm_id()
    if not realm:
        raise DatabaseError('The local Chronicles catalogue writer is unavailable.')
    capacity = 0 if batch else 31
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
