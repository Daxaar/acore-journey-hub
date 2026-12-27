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
 AND CASE d.kind WHEN 'boss' THEN h.bosses WHEN 'instance_clear' THEN h.instance_clears WHEN 'meta' THEN h.meta WHEN 'hunt_count' THEN h.hunting WHEN 'hunt_distinct' THEN h.hunting WHEN 'pvp_kill' THEN h.pvp WHEN 'pvp_duel' THEN h.pvp WHEN 'pvp_match' THEN h.pvp WHEN 'pvp_milestone' THEN h.pvp WHEN 'pvp_objective' THEN h.pvp WHEN 'recipe_collection' THEN h.recipes WHEN 'crafted_item' THEN h.crafted_items WHEN 'fish' THEN h.fishing WHEN 'fish_total' THEN h.fishing WHEN 'fish_zones' THEN h.fishing WHEN 'fish_species' THEN h.fishing WHEN 'fish_window' THEN h.fishing WHEN 'fish_filtered' THEN h.fishing WHEN 'fish_junk' THEN h.fishing WHEN 'character_state' THEN IF(d.target=6,(h.player_facts OR h.pvp),h.player_facts) ELSE h.exploration END"""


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
 'zone',c.zone,'level',c.level,'totalKills',c.totalKills,
 'last',h.touched,'running',COALESCE(h.touched BETWEEN UTC_TIMESTAMP() - INTERVAL 75 SECOND AND UTC_TIMESTAMP(),0))
FROM acore_characters.characters c
JOIN azeroth_chronicles.installation i ON i.realm={realm} AND i.version_no=1
JOIN acore_auth.realmlist r ON r.id=1 AND r.name='{label}'
LEFT JOIN azeroth_chronicles.health h ON h.singleton=1
WHERE c.name='{name}' AND c.deleteDate IS NULL AND c.race IN(1,2,3,4,5,6,7,8,10,11) LIMIT 1;
SELECT JSON_OBJECT('kind','card','id',d.id,'rule_kind',d.kind,'event_filter',COALESCE(ef.selector,''),'group_id',COALESCE(d.group_id,0),'type',CASE WHEN d.kind='character_state' THEN CASE d.target WHEN 2 THEN 'economy' WHEN 5 THEN 'professions' WHEN 6 THEN 'pvp' ELSE 'quest' END WHEN d.kind='meta' THEN CASE d.target WHEN 1 THEN 'fish' WHEN 2 THEN 'visit' WHEN 3 THEN 'boss' WHEN 4 THEN 'hunt' WHEN 5 THEN 'pvp' WHEN 6 THEN 'quest' WHEN 7 THEN 'economy' WHEN 8 THEN 'professions' ELSE 'boss' END WHEN d.kind IN('recipe_collection','crafted_item') THEN 'professions' WHEN d.kind IN('hunt_count','hunt_distinct') THEN 'hunt' WHEN d.kind IN('pvp_kill','pvp_duel','pvp_match','pvp_milestone','pvp_objective') THEN 'pvp' WHEN d.kind='instance_clear' THEN 'boss' WHEN d.kind IN('visit','boss') THEN d.kind ELSE 'fish' END,'title',d.title,'text',d.objective,'icon',d.icon,
 'goal',d.goal,'target',d.target,'minutes',d.minutes,'points',d.points,'amount',CASE WHEN d.kind='fish_total' THEN LEAST(d.goal,COALESCE(t.amount,0))
  WHEN d.kind IN('fish_zones','fish_species') THEN LEAST(d.goal,(SELECT COUNT(*)
   FROM azeroth_chronicles.fish_discovery f WHERE f.guid=c.guid AND f.dimension=IF(d.kind='fish_zones','zone','species')))
  ELSE COALESCE(v.amount,0) END,
 'player',IF(a.guid IS NULL,NULL,COALESCE(CAST(a.earned_utc AS CHAR),'unknown')),
 'assisted',IF(b.guid IS NULL,NULL,COALESCE(CAST(b.earned_utc AS CHAR),'unknown')),'credited',COALESCE(a.points,0),
 'available',COALESCE(({HEALTH}) AND retired.definition_id IS NULL,0),'retired',retired.definition_id IS NOT NULL)
FROM acore_characters.characters c CROSS JOIN azeroth_chronicles.definition d
LEFT JOIN azeroth_chronicles.health h ON h.singleton=1
LEFT JOIN azeroth_chronicles.event_filter ef ON ef.definition_id=d.id
LEFT JOIN azeroth_chronicles.catalogue_retired retired ON retired.definition_id=d.id
LEFT JOIN azeroth_chronicles.fish_total t ON t.guid=c.guid AND d.kind='fish_total'
LEFT JOIN azeroth_chronicles.progress v ON v.guid=c.guid AND v.id=d.id AND v.tier='Player'
LEFT JOIN azeroth_chronicles.award a ON a.guid=c.guid AND a.id=d.id AND a.tier='Player'
LEFT JOIN azeroth_chronicles.award b ON b.guid=c.guid AND b.id=d.id AND b.tier='Assisted'
WHERE c.name='{name}' AND c.deleteDate IS NULL AND (retired.definition_id IS NULL OR a.guid IS NOT NULL OR b.guid IS NOT NULL) ORDER BY COALESCE(NULLIF(d.display_order,0),d.id*100),d.id;
SELECT JSON_OBJECT('kind','location','id',l.definition_id,'label',l.label,'visited',v.guid IS NOT NULL)
FROM acore_characters.characters c CROSS JOIN azeroth_chronicles.location l
LEFT JOIN azeroth_chronicles.visit v ON v.guid=c.guid AND v.id=l.definition_id AND v.zone=l.zone
WHERE c.name='{name}' AND c.deleteDate IS NULL ORDER BY l.definition_id,l.zone LIMIT 16;
SELECT JSON_OBJECT('kind','pvp_discovery','id',pd.id,'dimension',pd.dimension)
FROM acore_characters.characters c JOIN azeroth_chronicles.pvp_discovery pd ON pd.guid=c.guid
WHERE c.name='{name}' AND c.deleteDate IS NULL;
SELECT JSON_OBJECT('kind','pvp_bg_win','bg_type',bw.bg_type,'wins',bw.wins)
FROM acore_characters.characters c JOIN azeroth_chronicles.pvp_bg_wins bw ON bw.guid=c.guid
WHERE c.name='{name}' AND c.deleteDate IS NULL;
SELECT JSON_OBJECT('kind','pvp_hk','amount',hk.amount)
FROM acore_characters.characters c JOIN azeroth_chronicles.pvp_hk_total hk ON hk.guid=c.guid
WHERE c.name='{name}' AND c.deleteDate IS NULL LIMIT 1;
SELECT JSON_OBJECT('kind','pvp_target','id',tc.id,'target_guid',tc.target_guid,'amount',tc.amount,'name',COALESCE(t.name,CONCAT('Opponent #',tc.target_guid)))
FROM (
 SELECT counts.id,counts.target_guid,counts.amount,
        ROW_NUMBER() OVER (PARTITION BY counts.id ORDER BY counts.amount DESC,counts.target_guid) AS opponent_rank
 FROM acore_characters.characters c JOIN azeroth_chronicles.pvp_target_count counts ON counts.guid=c.guid
 WHERE c.name='{name}' AND c.deleteDate IS NULL
) tc LEFT JOIN acore_characters.characters t ON t.guid=tc.target_guid
WHERE tc.opponent_rank<=5 ORDER BY tc.id,tc.opponent_rank;
SELECT JSON_OBJECT('kind','recipe_known','spell_id',cs.spell)
FROM acore_characters.characters c
JOIN acore_characters.character_spell cs ON cs.guid=c.guid AND (cs.specMask & (1 << c.activeTalentGroup)) != 0
JOIN azeroth_chronicles.recipe_catalogue rc ON rc.spell_id=cs.spell
WHERE c.name='{name}' AND c.deleteDate IS NULL;
SELECT JSON_OBJECT('kind','recipe_meta','spell_id',rc.spell_id,'name',rc.spell_name)
FROM azeroth_chronicles.recipe_catalogue rc
WHERE EXISTS(
 SELECT 1 FROM azeroth_chronicles.definition d
 JOIN azeroth_chronicles.event_filter ef ON ef.definition_id=d.id
 WHERE d.kind='recipe_collection' AND LOCATE(';',ef.selector)>0
   AND FIND_IN_SET(rc.spell_id, SUBSTRING_INDEX(ef.selector,';',-1))>0
);
SELECT JSON_OBJECT('kind','instance_run','id',irp.id,'instance_id',irp.instance_id,'boss_mask',irp.boss_mask,'completed',irp.completed)
FROM (
 SELECT p.id,p.instance_id,p.boss_mask,p.completed,
        ROW_NUMBER() OVER (PARTITION BY p.id ORDER BY p.completed ASC, p.updated_utc DESC, p.instance_id DESC) AS rn
 FROM acore_characters.characters c
 JOIN azeroth_chronicles.instance_run_progress p ON p.guid=c.guid AND p.tier='Player'
 WHERE c.name='{name}' AND c.deleteDate IS NULL
) irp WHERE irp.rn=1;
SELECT JSON_OBJECT('kind','instance_boss_meta','map_id',ib.map_id,'difficulty',ib.difficulty,'wing_id',ib.wing_id,
 'encounter_id',ib.encounter_id,'order_index',ib.order_index,'bit_index',ib.bit_index,'name',ib.boss_name,'boss_role',ib.boss_role)
FROM azeroth_chronicles.instance_boss_catalogue ib
WHERE EXISTS(
 SELECT 1 FROM azeroth_chronicles.definition d
 JOIN azeroth_chronicles.event_filter ef ON ef.definition_id=d.id
 WHERE d.kind='instance_clear' AND SUBSTRING_INDEX(ef.selector,',',1)=CAST(ib.map_id AS CHAR)
)
ORDER BY ib.map_id,ib.difficulty,ib.wing_id,ib.order_index,ib.encounter_id;
SELECT JSON_OBJECT('kind','instance_meta','map_id',ic.map_id,'difficulty',ic.difficulty,'wing_id',ic.wing_id,
 'instance_type',ic.instance_type,'expansion',ic.expansion)
FROM azeroth_chronicles.instance_catalogue ic
WHERE EXISTS(
 SELECT 1 FROM azeroth_chronicles.definition d
 JOIN azeroth_chronicles.event_filter ef ON ef.definition_id=d.id
 WHERE d.kind='instance_clear' AND SUBSTRING_INDEX(ef.selector,',',1)=CAST(ic.map_id AS CHAR)
);
SELECT JSON_OBJECT('kind','boss_instance_meta','credit_entry',ib.credit_entry,
 'instance_type',ic.instance_type,'expansion',ic.expansion)
FROM azeroth_chronicles.instance_boss_catalogue ib
JOIN azeroth_chronicles.instance_catalogue ic
  ON ic.map_id=ib.map_id AND ic.difficulty=ib.difficulty AND ic.wing_id=ib.wing_id
WHERE ib.credit_type=0 AND EXISTS(
 SELECT 1 FROM azeroth_chronicles.definition d WHERE d.kind='boss' AND d.target=ib.credit_entry
);
SELECT JSON_OBJECT('kind','group','id',g.id,'category',g.category,'title',g.title,'subtitle',g.subtitle,
 'icon',g.icon,'series_mode',g.series_mode,'meta_definition_id',COALESCE(g.meta_definition_id,0),'display_order',g.display_order)
FROM azeroth_chronicles.achievement_group g
ORDER BY COALESCE(NULLIF(g.display_order,0),g.id*100),g.id;
SELECT JSON_OBJECT('kind','def_title','id',d.id,'title',d.title,'earned',a.guid IS NOT NULL)
FROM acore_characters.characters c
CROSS JOIN azeroth_chronicles.definition d
LEFT JOIN azeroth_chronicles.award a ON a.guid=c.guid AND a.id=d.id AND a.tier='Player'
WHERE c.name='{name}' AND c.deleteDate IS NULL
  AND EXISTS(SELECT 1 FROM azeroth_chronicles.definition m WHERE m.kind='meta');
SELECT JSON_OBJECT('kind','coverage','first',first_utc,'last',last_utc,'dropped',dropped)
FROM azeroth_chronicles.coverage_gap ORDER BY boot DESC,seq DESC LIMIT 10;
COMMIT;"""


def board(name, reader=read_inventory_sql):
    realm = realm_id()
    if not realm:
        raise DatabaseError('Chronicles is not configured for this realm.')
    rows = reader(snapshot_sql(name, realm))
    return board_rows(rows, realm)


CLASSIC_CLASSES = (
    (1, 'Warrior'), (2, 'Paladin'), (3, 'Hunter'), (4, 'Rogue'), (5, 'Priest'),
    (7, 'Shaman'), (8, 'Mage'), (9, 'Warlock'), (11, 'Druid'),
)
ALL_CLASSES = (
    (1, 'Warrior'), (2, 'Paladin'), (3, 'Hunter'), (4, 'Rogue'), (5, 'Priest'),
    (6, 'Death Knight'), (7, 'Shaman'), (8, 'Mage'), (9, 'Warlock'), (11, 'Druid'),
)
BG_NAMES = (
    'Warsong Gulch Wins', 'Arathi Basin Wins', 'Alterac Valley Wins',
    'Eye of the Storm Wins', 'Strand of the Ancients Wins', 'Isle of Conquest Wins',
)
CRAFTING_PROFESSIONS = {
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
INSTANCE_GROUPS = (
    (1, 'Classic Dungeons', 0, 'Classic', 1, 'Dungeon'),
    (2, 'Classic Raids', 0, 'Classic', 2, 'Raid'),
    (3, 'TBC Dungeons', 1, 'TBC', 1, 'Dungeon'),
    (4, 'TBC Raids', 1, 'TBC', 2, 'Raid'),
    (5, 'WotLK Dungeons', 2, 'WotLK', 1, 'Dungeon'),
    (6, 'WotLK Raids', 2, 'WotLK', 2, 'Raid'),
)
INSTANCE_GROUP_BY_ID = {
    gid: {
        'id': gid,
        'name': name,
        'expansion': exp,
        'expansion_label': exp_label,
        'instance_type': itype,
        'type_label': type_label,
    }
    for gid, name, exp, exp_label, itype, type_label in INSTANCE_GROUPS
}


def instance_group_id_for(expansion, instance_type):
    if expansion in (0, 1, 2) and instance_type in (1, 2):
        return expansion * 2 + instance_type
    return 0


def direct_instance_group_id(row, instance_meta, boss_instance_groups):
    rkind = row.get('rule_kind') or ''
    if rkind == 'instance_clear':
        ef = row.get('event_filter') or ''
        head = ef.split(';', 1)[0]
        parts = head.split(',')
        if len(parts) >= 3 and all(p.isdigit() for p in parts[:3]):
            meta = instance_meta.get((int(parts[0]), int(parts[1]), int(parts[2])))
            if meta:
                return instance_group_id_for(meta[0], meta[1])
    elif rkind == 'boss':
        target = int(row.get('target') or 0)
        groups = boss_instance_groups.get(target)
        if groups and len(groups) == 1:
            return next(iter(groups))
    return 0


def resolve_instance_group_id(row, direct_by_id, instance_meta, boss_instance_groups):
    if row.get('retired') or row.get('type') != 'boss':
        return 0
    rkind = row.get('rule_kind') or ''
    if rkind in ('instance_clear', 'boss'):
        return direct_instance_group_id(row, instance_meta, boss_instance_groups)
    if rkind == 'meta':
        ef = row.get('event_filter') or ''
        child_ids = [int(x) for x in ef.split(',') if x.isdigit()]
        if not child_ids:
            return 0
        groups = {direct_by_id.get(cid, 0) for cid in child_ids}
        if len(groups) == 1:
            only = next(iter(groups))
            return only if only in INSTANCE_GROUP_BY_ID else 0
    return 0


def direct_profession_id(row):
    rkind = row.get('rule_kind') or ''
    if rkind not in ('recipe_collection', 'crafted_item'):
        return 0
    ef = row.get('event_filter') or ''
    first = ef.split(';', 1)[0].split(',', 1)[0]
    if first.isdigit():
        skill_id = int(first)
        if skill_id in CRAFTING_PROFESSIONS:
            return skill_id
    return 0


def resolve_profession_id(row, direct_by_id):
    if row.get('retired') or row.get('type') != 'professions':
        return 0
    rkind = row.get('rule_kind') or ''
    if rkind in ('recipe_collection', 'crafted_item'):
        return direct_profession_id(row)
    if rkind == 'meta':
        ef = row.get('event_filter') or ''
        child_ids = [int(x) for x in ef.split(',') if x.isdigit()]
        if not child_ids:
            return 0
        skills = {direct_by_id.get(cid, 0) for cid in child_ids}
        if len(skills) == 1:
            only = next(iter(skills))
            return only if only in CRAFTING_PROFESSIONS else 0
    return 0


def pvp_criteria(row, discoveries, bg_wins, hk_total, targets):
    rkind = row.get('rule_kind') or ''
    ef = row.get('event_filter') or ''
    head = ef.split(';', 1)[0]
    nums = [int(x) for x in head.split(',') if x.isdigit()] if head else []
    if rkind == 'pvp_duel' and len(nums) >= 1 and nums[0] == 99:
        done_set = discoveries.get(row['id'], set())
        return [dict(label=label, amount=1 if cid in done_set else 0, goal=1, done=cid in done_set)
                for cid, label in CLASSIC_CLASSES]
    if rkind == 'pvp_milestone' and len(nums) == 4:
        req_hk, req_wins, bg_mask, per_bg = nums
        items = []
        if req_hk:
            amt = min(req_hk, hk_total)
            items.append(dict(label='Honorable Kills', amount=amt, goal=req_hk, done=amt >= req_hk))
        if req_wins and bg_mask:
            if per_bg:
                for bit, label in enumerate(BG_NAMES):
                    if not (bg_mask & (1 << bit)):
                        continue
                    amt = min(req_wins, bg_wins.get(bit + 1, 0))
                    items.append(dict(label=label, amount=amt, goal=req_wins, done=amt >= req_wins))
            else:
                total = sum(bg_wins.get(bit + 1, 0) for bit in range(6) if bg_mask & (1 << bit))
                amt = min(req_wins, total)
                items.append(dict(label='Battleground Wins', amount=amt, goal=req_wins, done=amt >= req_wins))
        return items
    if rkind == 'pvp_kill' and len(nums) >= 9 and (nums[3] & 64) and nums[8]:
        done_set = discoveries.get(row['id'], set())
        mask = nums[8]
        return [dict(label=label, amount=1 if cid in done_set else 0, goal=1, done=cid in done_set)
                for cid, label in ALL_CLASSES if mask & (1 << (cid - 1))]
    if rkind == 'pvp_kill' and len(nums) >= 1 and nums[0] == 4:
        goal = row['goal']
        return [dict(label=t['name'], amount=min(goal, t['amount']), goal=goal, done=t['amount'] >= goal)
                for t in targets.get(row['id'], [])[:5]]
    return []


def recipe_criteria(row, known_recipes, recipe_names):
    if row.get('rule_kind') != 'recipe_collection':
        return []
    ef = row.get('event_filter') or ''
    if ';' not in ef:
        return []
    tail = ef.split(';', 1)[1]
    spells = [int(x) for x in tail.split(',') if x.isdigit()]
    if not 1 <= len(spells) <= 10:
        return []
    return [dict(label=recipe_names.get(sid) or f'Spell #{sid}',
                 amount=1 if sid in known_recipes else 0,
                 goal=1,
                 done=sid in known_recipes)
            for sid in spells]


def instance_clear_criteria(row, instance_runs, instance_bosses):
    if row.get('rule_kind') != 'instance_clear':
        return []
    ef = row.get('event_filter') or ''
    head, sep, tail = ef.partition(';')
    nums = [int(x) for x in head.split(',') if x.isdigit()] if head else []
    if len(nums) < 7:
        return []
    key = (nums[0], nums[1], nums[2])
    bosses = instance_bosses.get(key, [])
    if not bosses:
        return []
    if sep and tail:
        selected = {int(x) for x in tail.split(',') if x.isdigit()}
        bosses = [b for b in bosses if b['encounter_id'] in selected]
    if not bosses:
        return []
    run = instance_runs.get(row['id'])
    earned = bool(row.get('player'))
    all_done = earned and (run is None or bool(run.get('completed')))
    mask = int(run.get('boss_mask', 0)) if run and not all_done else 0
    items = []
    for b in bosses:
        label = b['name']
        role = int(b.get('boss_role', 0))
        if role == 1:
            label += ' (Final boss)'
        elif role == 2:
            label += ' (Optional bonus)'
        done = True if all_done else bool(mask & (1 << int(b['bit_index'])))
        items.append(dict(label=label, amount=1 if done else 0, goal=1, done=done))
    return items


def meta_criteria(row, def_titles):
    if row.get('rule_kind') != 'meta':
        return []
    ef = row.get('event_filter') or ''
    ids = [int(x) for x in ef.split(',') if x.isdigit()]
    if not ids:
        return []
    items = []
    for cid in ids:
        info = def_titles.get(cid) or {}
        done = bool(info.get('earned'))
        items.append(dict(id=cid, label=info.get('title') or f'Achievement #{cid}',
                          amount=1 if done else 0, goal=1, done=done))
    return items


def board_rows(rows, realm):
    actor = next((r for r in rows if r['kind']=='character'), None)
    if not actor or actor['realm'] != realm:
        raise LookupError('Character or matching realm installation not found.')
    discoveries = {}
    bg_wins = {}
    targets = {}
    known_recipes = set()
    recipe_names = {}
    instance_runs = {}
    instance_bosses = {}
    instance_meta = {}
    boss_instance_groups = {}
    groups = []
    def_titles = {}
    hk_total = int(actor.get('totalKills') or 0)
    for r in rows:
        k = r.get('kind')
        if k == 'pvp_discovery':
            discoveries.setdefault(r['id'], set()).add(r['dimension'])
        elif k == 'pvp_bg_win':
            bg_wins[r['bg_type']] = r['wins']
        elif k == 'pvp_hk':
            hk_total = max(hk_total, int(r.get('amount') or 0))
        elif k == 'pvp_target':
            targets.setdefault(r['id'], []).append(r)
        elif k == 'recipe_known':
            known_recipes.add(int(r['spell_id']))
        elif k == 'recipe_meta':
            recipe_names[int(r['spell_id'])] = r.get('name') or ''
        elif k == 'instance_run':
            instance_runs[int(r['id'])] = r
        elif k == 'instance_boss_meta':
            bkey = (int(r['map_id']), int(r['difficulty']), int(r.get('wing_id', 0)))
            instance_bosses.setdefault(bkey, []).append(r)
        elif k == 'instance_meta':
            ikey = (int(r['map_id']), int(r['difficulty']), int(r.get('wing_id', 0)))
            instance_meta[ikey] = (int(r['expansion']), int(r['instance_type']))
        elif k == 'boss_instance_meta':
            gid = instance_group_id_for(int(r['expansion']), int(r['instance_type']))
            if gid:
                boss_instance_groups.setdefault(int(r['credit_entry']), set()).add(gid)
        elif k == 'group':
            groups.append({
                'id': int(r['id']),
                'category': str(r.get('category') or ''),
                'title': str(r.get('title') or ''),
                'subtitle': str(r.get('subtitle') or ''),
                'icon': str(r.get('icon') or ''),
                'series_mode': 'chain' if r.get('series_mode') == 'chain' else 'set',
                'meta_definition_id': int(r.get('meta_definition_id') or 0),
                'display_order': int(r.get('display_order') or 0),
            })
        elif k == 'def_title':
            def_titles[int(r['id'])] = {'title': str(r.get('title') or ''), 'earned': bool(r.get('earned'))}
    for blist in instance_bosses.values():
        blist.sort(key=lambda b: (int(b.get('order_index', 0)), int(b['encounter_id'])))
    direct_by_id = {}
    direct_inst_by_id = {}
    for r in rows:
        if r.get('kind') == 'card':
            rid = int(r['id'])
            if rid not in def_titles:
                def_titles[rid] = {'title': str(r.get('title') or ''), 'earned': bool(r.get('player'))}
            if not r.get('retired'):
                direct_by_id[rid] = direct_profession_id(r)
                direct_inst_by_id[rid] = direct_instance_group_id(r, instance_meta, boss_instance_groups)
    cards, history = [], []
    for row in rows:
        if row['kind'] != 'card':
            continue
        if actor['running'] and not row['available'] and not (row['player'] or row['assisted']):
            continue
        prof_id = resolve_profession_id(row, direct_by_id)
        row['profession_id'] = prof_id
        row['profession_name'] = CRAFTING_PROFESSIONS.get(prof_id, '')
        ig_id = resolve_instance_group_id(row, direct_inst_by_id, instance_meta, boss_instance_groups)
        row['instance_group_id'] = ig_id
        row['instance_group_name'] = INSTANCE_GROUP_BY_ID[ig_id]['name'] if ig_id else ''
        row['locations'] = [p for p in rows if p['kind']=='location' and p['id']==row['id']]
        if row['locations']:
            row['criteria'] = [dict(label=z['label'], amount=1 if z['visited'] else 0, goal=1, done=bool(z['visited']))
                               for z in row['locations']]
        elif row.get('rule_kind') == 'recipe_collection':
            row['criteria'] = recipe_criteria(row, known_recipes, recipe_names)
        elif row.get('rule_kind') == 'instance_clear':
            row['criteria'] = instance_clear_criteria(row, instance_runs, instance_bosses)
        elif row.get('rule_kind') == 'meta':
            row['criteria'] = meta_criteria(row, def_titles)
        else:
            row['criteria'] = pvp_criteria(row, discoveries, bg_wins, hk_total, targets)
        for tier in ('player', 'assisted'):
            if row[tier]:
                history.append(dict(title=row['title'], tier=tier.title(), when=row[tier],
                                    points=row['credited'] if tier=='player' else 0))
        cards.append(row)
    present_prof_ids = {c['profession_id'] for c in cards if c.get('profession_id')}
    professions = [
        {'id': pid, 'name': name}
        for pid, name in sorted(CRAFTING_PROFESSIONS.items(), key=lambda kv: kv[1])
        if pid in present_prof_ids
    ]
    present_ig_ids = {c['instance_group_id'] for c in cards if c.get('instance_group_id')}
    instance_groups = [
        dict(INSTANCE_GROUP_BY_ID[gid])
        for gid, *_ in INSTANCE_GROUPS
        if gid in present_ig_ids
    ]
    coverage = [row for row in rows if row['kind']=='coverage']
    return dict(coverage=coverage,character=actor, cards=cards, groups=groups,
                professions=professions, instance_groups=instance_groups,
                points=sum(c['credited'] for c in cards),
                completed=sum(bool(c['player']) for c in cards),
                history=sorted(history, key=lambda h:(h['when'] != 'unknown', str(h['when'])), reverse=True))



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
