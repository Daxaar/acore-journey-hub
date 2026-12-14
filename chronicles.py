"""Chronicles R1. Read gameplay through the existing snapshot reader.
The optional writer is a separate MySQL principal restricted to module pins.
"""
import os
from pathlib import Path
import re
import subprocess

from armory import read_inventory_sql
from mysql_access import DatabaseError
from deployment_config import container

PREFIX = """SET SESSION TRANSACTION READ ONLY;
SET SESSION MAX_EXECUTION_TIME=2500;
START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY;
SELECT JSON_OBJECT('kind','meta','read_only',@@SESSION.transaction_read_only);
"""
HEALTH = """h.touched BETWEEN UTC_TIMESTAMP() - INTERVAL 75 SECOND AND UTC_TIMESTAMP()
 AND CASE d.kind WHEN 'boss' THEN h.bosses WHEN 'fish' THEN h.fishing ELSE h.exploration END"""


def realm_id():
    value = os.environ.get('JOURNEY_HUB_CHRONICLES_REALM', os.environ.get('CHRONICLES_REALM'))
    return int(value) if value in ('2', '3') else None


def snapshot_sql(name, realm):
    if not isinstance(name, str) or not re.fullmatch('[A-Za-z]{2,12}', name) or realm not in (2, 3):
        raise ValueError('Enter a character name on this realm.')
    label = '[azeroth-2]' if realm == 2 else 'Azeroth-3'
    return PREFIX + f"""
SELECT JSON_OBJECT('kind','character','guid',c.guid,'name',c.name,'realm',i.realm,
 'zone',c.zone,'level',c.level,'pin',p.id,'tracked',COALESCE(p.tracked,CONCAT(',',p.id,','),','),'rev',COALESCE(p.rev,0),
 'last',h.touched,'running',COALESCE(h.touched BETWEEN UTC_TIMESTAMP() - INTERVAL 75 SECOND AND UTC_TIMESTAMP(),0))
FROM acore_characters.characters c
JOIN azeroth_chronicles.installation i ON i.realm={realm} AND i.version_no=1
JOIN acore_auth.realmlist r ON r.id=1 AND r.name='{label}'
LEFT JOIN azeroth_chronicles.pin p ON p.guid=c.guid
LEFT JOIN azeroth_chronicles.health h ON h.singleton=1
WHERE c.name='{name}' AND c.deleteDate IS NULL AND c.race IN(1,2,3,4,5,6,7,8,10,11) LIMIT 1;
SELECT JSON_OBJECT('kind','card','id',d.id,'type',d.kind,'title',d.title,'text',d.objective,
 'goal',d.goal,'target',d.target,'minutes',d.minutes,'points',d.points,'amount',COALESCE(v.amount,0),
 'player',a.earned_utc,'assisted',b.earned_utc,'credited',COALESCE(a.points,0),
 'available',COALESCE(({HEALTH}),0))
FROM acore_characters.characters c CROSS JOIN azeroth_chronicles.definition d
LEFT JOIN azeroth_chronicles.health h ON h.singleton=1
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
    stored = actor.get('tracked')
    if isinstance(stored, str):
        actor['tracked'] = [int(item) for item in stored.split(',') if item.isdigit()]
    elif stored is None:
        actor['tracked'] = [actor['pin']] if actor.get('pin') else []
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
                history=sorted(history, key=lambda h:h['when'], reverse=True),
                canPin=bool(os.environ.get('CHRONICLES_PIN_DEFAULTS') or
                            os.environ.get('JOURNEY_HUB_CHRONICLES_PIN_DOCKER')))


def set_pin(payload, reader=read_inventory_sql, run=subprocess.run):
    keys = set(payload)
    legacy = keys == {'name','id','rev'}
    if ((not legacy and keys != {'name','id','rev','track'})
            or any(type(payload[k]) is not int for k in ('id','rev'))
            or (not legacy and (type(payload['track']) is not bool or not 1 <= payload['id'] <= 65535))):
        raise ValueError('Invalid tracking request.')
    data = board(payload['name'], reader)
    actor, item, rev = data['character'], payload['id'], payload['rev']
    if not actor['running'] or not data['canPin']:
        raise ValueError('Tracking changes are unavailable.')
    if rev != actor['rev'] or rev < 0:
        raise ValueError('Your tracking list changed. Refresh the board.')
    tracking = payload.get('track', bool(item))
    if tracking and not any(c['id']==item and c['available'] for c in data['cards']):
        raise ValueError('That adventure is unavailable.')
    docker_secret = os.environ.get('JOURNEY_HUB_CHRONICLES_PIN_DOCKER')
    path = Path(docker_secret or os.environ['CHRONICLES_PIN_DEFAULTS'])
    if (not path.is_absolute() or path.is_symlink() or not path.is_file() or
            path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077):
        raise DatabaseError('Pin writer is not configured securely.')
    guid, realm = int(actor['guid']), int(actor['realm'])
    # Recheck the writer destination and apply the same revision guard as the game.
    guard = f"SELECT 1 FROM installation WHERE realm={realm} AND version_no=1"
    ids = actor['tracked']
    if legacy:
        ids = [item] if item else []
    elif item not in ids and tracking:
        ids = [*ids, item]
    elif not tracking:
        ids = [value for value in ids if value != item]
    if len(ids) > 16 or any(type(value) is not int or not 1 <= value <= 65535 for value in ids):
        raise ValueError('Too many tracked achievements.')
    tracked = ',' + ''.join(f'{value},' for value in ids)
    sql = (f"UPDATE pin SET tracked='{tracked}',rev=rev+1 WHERE guid={guid} AND rev={rev} AND EXISTS({guard})"
           if rev else f"INSERT INTO pin(guid,tracked) SELECT {guid},'{tracked}' WHERE EXISTS({guard})")
    request = sql + '; SELECT ROW_COUNT();'
    environment = {'PATH':'/usr/bin:/bin','HOME':'/nonexistent'}
    if docker_secret:
        # Use the same isolated Docker context as the reader. No TCP exposure,
        # root fallback, client installation or password in process arguments.
        target = container('db_container')
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', target):
            raise DatabaseError('Invalid pin writer target.')
        secret = path.read_text(encoding='ascii').strip()
        if not re.fullmatch('[0-9a-f]{64}', secret):
            raise DatabaseError('Invalid pin writer settings.')
        command = ['docker', 'exec', '-i', target, 'sh', '-c',
                   'IFS= read -r MYSQL_PWD || exit 1; export MYSQL_PWD; '
                   'exec mysql --no-defaults --user=chronicles_pins --protocol=socket '
                   '--batch --skip-column-names --connect-timeout=2 azeroth_chronicles']
        request = secret + '\n' + request
        environment['HOME'] = str(Path.home())
        for key in ('DOCKER_HOST','DOCKER_CONTEXT','DOCKER_CONFIG'):
            if key in os.environ:
                environment[key] = os.environ[key]
    else:
        command = ['mysql', f'--defaults-file={path}', '--batch', '--skip-column-names',
                   '--connect-timeout=2', 'azeroth_chronicles']
    try:
        result = run(command, input=request, capture_output=True, text=True, timeout=4,
                     env=environment)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise DatabaseError('Tracking change not confirmed. Refresh the board.') from exc
    if result.returncode or result.stdout.strip()!='1':
        raise DatabaseError('Tracking change not confirmed. Refresh the board.')
    return {'ok':True}
