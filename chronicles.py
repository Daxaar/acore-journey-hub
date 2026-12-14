"""Chronicles catalogue, authoritative progress, and history for Journey Hub."""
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
 AND CASE d.kind WHEN 'boss' THEN h.bosses WHEN 'fish' THEN h.fishing WHEN 'fish_total' THEN h.fishing WHEN 'fish_zones' THEN h.fishing WHEN 'fish_species' THEN h.fishing WHEN 'fish_window' THEN h.fishing ELSE h.exploration END"""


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
SELECT JSON_OBJECT('kind','card','id',d.id,'type',IF(d.kind IN('fish_total','fish_zones','fish_species','fish_window'),'fish',d.kind),'title',d.title,'text',d.objective,'icon',d.icon,
 'goal',d.goal,'target',d.target,'minutes',d.minutes,'points',d.points,'amount',CASE WHEN d.kind='fish_total' THEN LEAST(d.goal,COALESCE(t.amount,0))
  WHEN d.kind IN('fish_zones','fish_species') THEN LEAST(d.goal,(SELECT COUNT(*)
   FROM azeroth_chronicles.fish_discovery f WHERE f.guid=c.guid AND f.dimension=IF(d.kind='fish_zones','zone','species')))
  ELSE COALESCE(v.amount,0) END,
 'player',a.earned_utc,'assisted',b.earned_utc,'credited',COALESCE(a.points,0),
 'available',COALESCE(({HEALTH}),0))
FROM acore_characters.characters c CROSS JOIN azeroth_chronicles.definition d
LEFT JOIN azeroth_chronicles.health h ON h.singleton=1
LEFT JOIN azeroth_chronicles.fish_total t ON t.guid=c.guid AND d.kind='fish_total'
LEFT JOIN azeroth_chronicles.progress v ON v.guid=c.guid AND v.id=d.id AND v.tier='Player'
LEFT JOIN azeroth_chronicles.award a ON a.guid=c.guid AND a.id=d.id AND a.tier='Player'
LEFT JOIN azeroth_chronicles.award b ON b.guid=c.guid AND b.id=d.id AND b.tier='Assisted'
WHERE c.name='{name}' AND c.deleteDate IS NULL ORDER BY d.id LIMIT 16;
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
