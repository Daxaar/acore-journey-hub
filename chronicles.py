"""Chronicles catalogue, authoritative progress, and history for Journey Hub."""
from threading import Lock
from time import monotonic_ns
import os
import re

from armory import read_inventory_sql
from mysql_access import DatabaseError

PREFIX = """SET SESSION TRANSACTION READ ONLY;
SET SESSION MAX_EXECUTION_TIME=2500;
START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY;
SELECT JSON_OBJECT('kind','meta','read_only',@@SESSION.transaction_read_only);
"""
HEALTH = """h.touched BETWEEN UTC_TIMESTAMP() - INTERVAL 75 SECOND AND UTC_TIMESTAMP()
 AND CASE d.kind WHEN 'boss' THEN h.bosses WHEN 'hunt_count' THEN h.hunting WHEN 'hunt_distinct' THEN h.hunting WHEN 'fish' THEN h.fishing WHEN 'fish_total' THEN h.fishing WHEN 'fish_zones' THEN h.fishing WHEN 'fish_species' THEN h.fishing WHEN 'fish_window' THEN h.fishing WHEN 'fish_twilight' THEN h.fishing WHEN 'fish_filtered' THEN h.fishing WHEN 'fish_junk' THEN h.fishing WHEN 'character_state' THEN h.player_facts ELSE h.exploration END"""


class ReadTelemetry:
    """Bounded aggregates for Chronicle GETs. Emit on traffic, with no background timer."""
    endpoints = {
        '/api/chronicles': 'board', '/api/chronicles/compare': 'compare',
        '/api/chronicles/manage': 'manage',
    }

    def __init__(self, realm):
        self.realm = realm
        self.lock = Lock()
        self.windows = {}

    def record(self, endpoint, status, response_bytes, started):
        now = monotonic_ns()
        elapsed_us = (now - started) // 1000
        with self.lock:
            # The caller passes an allowlisted label and never passes the URL or query.
            count, errors, total_bytes, total_us, max_us, next_emit = self.windows.get(endpoint, (0, 0, 0, 0, 0, 0))
            count += 1
            errors += status >= 400
            total_bytes += response_bytes
            total_us += elapsed_us
            max_us = max(max_us, elapsed_us)
            if now < next_emit:
                self.windows[endpoint] = (count, errors, total_bytes, total_us, max_us, next_emit)
                return
            self.windows[endpoint] = (0, 0, 0, 0, 0, now + 60_000_000_000)
        print(f'Chronicles Hub perf v=1 realm={self.realm} endpoint={endpoint} requests={count} '
              f'errors={errors} response_bytes={total_bytes} elapsed_us_sum={total_us} '
              f'elapsed_us_max={max_us}', flush=True)


def realm_id():
    value = os.environ.get('JOURNEY_HUB_CHRONICLES_REALM', os.environ.get('CHRONICLES_REALM'))
    return int(value) if value in ('2', '3') else None


def snapshot_sql(name, realm):
    if not isinstance(name, str) or not re.fullmatch('[A-Za-z]{2,12}', name) or realm not in (2, 3):
        raise ValueError('Enter a character name on this realm.')
    label = '[azeroth-2]' if realm == 2 else 'Azeroth-3'
    return PREFIX + f"""
SELECT JSON_OBJECT('kind','character','guid',c.guid,'name',c.name,'realm',i.realm,
 'zone',c.zone,'level',c.level,
 'last',h.touched,'running',COALESCE(h.touched BETWEEN UTC_TIMESTAMP() - INTERVAL 75 SECOND AND UTC_TIMESTAMP(),0))
FROM acore_characters.characters c
JOIN azeroth_chronicles.installation i ON i.realm={realm} AND i.version_no=1
JOIN acore_auth.realmlist r ON r.id=1 AND r.name='{label}'
LEFT JOIN azeroth_chronicles.health h ON h.singleton=1
WHERE c.name='{name}' AND c.deleteDate IS NULL AND c.race IN(1,2,3,4,5,6,7,8,10,11) LIMIT 1;
SELECT JSON_OBJECT('kind','card','id',d.id,'type',CASE WHEN d.kind='character_state' THEN CASE d.target WHEN 2 THEN 'economy' WHEN 5 THEN 'professions' ELSE 'quest' END WHEN d.kind IN('hunt_count','hunt_distinct') THEN 'hunt' WHEN d.kind IN('visit','boss') THEN d.kind ELSE 'fish' END,'title',d.title,'text',d.objective,'icon',d.icon,
 'goal',d.goal,'target',d.target,'minutes',d.minutes,'points',d.points,'amount',CASE WHEN d.kind='fish_total' THEN LEAST(d.goal,COALESCE(t.amount,0))
  WHEN d.kind IN('fish_zones','fish_species') THEN LEAST(d.goal,(SELECT COUNT(*)
   FROM azeroth_chronicles.fish_discovery f WHERE f.guid=c.guid AND f.dimension=IF(d.kind='fish_zones','zone','species')))
  ELSE COALESCE(v.amount,0) END,
 'player',a.earned_utc,'assisted',b.earned_utc,'credited',COALESCE(a.points,0),
 'available',COALESCE(({HEALTH}) AND retired.definition_id IS NULL,0),'retired',retired.definition_id IS NOT NULL)
FROM acore_characters.characters c CROSS JOIN azeroth_chronicles.definition d
LEFT JOIN azeroth_chronicles.health h ON h.singleton=1
LEFT JOIN azeroth_chronicles.catalogue_retired retired ON retired.definition_id=d.id
LEFT JOIN azeroth_chronicles.fish_total t ON t.guid=c.guid AND d.kind='fish_total'
LEFT JOIN azeroth_chronicles.progress v ON v.guid=c.guid AND v.id=d.id AND v.tier='Player'
LEFT JOIN azeroth_chronicles.award a ON a.guid=c.guid AND a.id=d.id AND a.tier='Player'
LEFT JOIN azeroth_chronicles.award b ON b.guid=c.guid AND b.id=d.id AND b.tier='Assisted'
WHERE c.name='{name}' AND c.deleteDate IS NULL AND (retired.definition_id IS NULL OR a.guid IS NOT NULL OR b.guid IS NOT NULL) ORDER BY d.id LIMIT 96;
SELECT JSON_OBJECT('kind','location','id',l.definition_id,'label',l.label,'visited',v.guid IS NOT NULL)
FROM acore_characters.characters c CROSS JOIN azeroth_chronicles.location l
LEFT JOIN azeroth_chronicles.visit v ON v.guid=c.guid AND v.id=l.definition_id AND v.zone=l.zone
WHERE c.name='{name}' AND c.deleteDate IS NULL ORDER BY l.definition_id,l.zone LIMIT 16;
SELECT JSON_OBJECT('kind','coverage','first',first_utc,'last',last_utc,'dropped',dropped)
FROM azeroth_chronicles.coverage_gap ORDER BY boot DESC,seq DESC LIMIT 10;
COMMIT;"""


def board(name, reader=read_inventory_sql):
    realm = realm_id()
    if not realm:
        raise DatabaseError('Chronicles is not configured for this realm.')
    rows = reader(snapshot_sql(name, realm))
    return board_rows(rows, realm)


def board_rows(rows, realm):
    actor = next((r for r in rows if r['kind']=='character'), None)
    if not actor or actor['realm'] != realm:
        raise LookupError('Character or matching realm installation not found.')
    cards, history = [], []
    for row in rows:
        if row['kind'] != 'card':
            continue
        if actor['running'] and not row['available'] and not (row['player'] or row['assisted']):
            continue
        row['locations'] = [p for p in rows if p['kind']=='location' and p['id']==row['id']]
        for tier in ('player', 'assisted'):
            if row[tier]:
                history.append(dict(title=row['title'], tier=tier.title(), when=row[tier],
                                    points=row['credited'] if tier=='player' else 0))
        cards.append(row)
    coverage = [row for row in rows if row['kind']=='coverage']
    return dict(coverage=coverage,character=actor, cards=cards, points=sum(c['credited'] for c in cards),
                completed=sum(bool(c['player']) for c in cards),
                history=sorted(history, key=lambda h:h['when'], reverse=True))



def compare(names, reader=read_inventory_sql):
    if (not 2 <= len(names) <= 5 or len({n.casefold() for n in names}) != len(names)
            or any(not re.fullmatch('[A-Za-z]{2,12}', name) for name in names)):
        raise ValueError('Choose two to five different character names.')
    realm = realm_id()
    if not realm:
        raise DatabaseError('Chronicles is not configured for this realm.')
    parts = []
    for name in names:
        sql = snapshot_sql(name, realm)
        parts.append(f"SELECT JSON_OBJECT('kind','compare_name','name','{name}');\n"
                     + sql.removeprefix(PREFIX).removesuffix('COMMIT;'))
    rows = reader(PREFIX + ''.join(parts) + 'COMMIT;')
    grouped = {}
    for row in rows:
        if row['kind'] == 'compare_name':
            current = grouped.setdefault(row['name'], [])
        else:
            current.append(row)
    players, definitions, missing = [], {}, []
    for name in names:
        try:
            board = board_rows(grouped.get(name, []), realm)
        except LookupError:
            missing.append(name)
            continue
        player = board['character']
        summary = {'name':player['name'], 'points':board['points'], 'completed':board['completed'], 'cards':{}}
        for card in board['cards']:
            definitions.setdefault(card['id'], {'id':card['id'], 'title':card['title'], 'type':card['type']})
            summary['cards'][card['id']] = {key:card[key] for key in ('amount','goal','player','assisted','available')}
        players.append(summary)
    players.sort(key=lambda p: (-p['points'], -p['completed'], p['name'].casefold()))
    previous = rank = None
    for index, player in enumerate(players, 1):
        score = (player['points'], player['completed'])
        if score != previous:
            rank = index
        player['rank'] = rank
        previous = score
    return {'realm':realm, 'players':players, 'definitions':sorted(definitions.values(), key=lambda d:d['id']),
            'missing':missing}
