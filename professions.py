"""Saved character skills and a server-derived profession recipe catalogue; read only."""
from datetime import datetime,timezone
import json
from pathlib import Path
import threading
import time
from armory import read_inventory_sql, ITEM_TOOLTIP_FIELDS
from chronicles_management import (
    RECIPE_PROFESSIONS, RECIPE_SOURCES, RECIPE_SOURCE_NAMES, recipe_source_codes, recipe_source_label_list,
)
from mysql_access import name_filter,DatabaseError
from item_tooltips import load_metadata
from spell_tooltips import enrich_item,spell_text

ROOT=Path(__file__).resolve().parent
CATEGORIES={7:'Class Skills',11:'Professions',9:'Secondary Skills',6:'Weapon Skills',8:'Armor Proficiencies',10:'Languages',5:'Attributes',12:'Other Skills'}
GATHERING={182,186,393,356}
SECONDARY={129,185,356}
WEAPONS={0:'One-Handed Axes',1:'Two-Handed Axes',2:'Bows',3:'Guns',4:'One-Handed Maces',5:'Two-Handed Maces',6:'Polearms',7:'One-Handed Swords',8:'Two-Handed Swords',10:'Staves',13:'Fist Weapons',15:'Daggers',16:'Thrown',18:'Crossbows',19:'Wands',20:'Fishing Poles'}
ARMOR={1:'Cloth',2:'Leather',3:'Mail',4:'Plate',6:'Shields'}

# Trainer wrapper spells for the five rank upgrades, in cap order 75..375.
# IDs from AzerothCore db_world/trainer_spell.sql; requirements come from the live server.
PROFESSION_RANK_SPELLS = {
    164:(2021,3539,9786,29845,51298), 165:(2154,3812,10663,32550,51301),
    171:(2280,3465,11612,28597,51303), 182:(2373,3571,11994,28696,50301),
    186:(2582,3568,10249,29355,50309), 197:(3912,3913,12181,26791,51308),
    202:(4040,4041,12657,30351,61464), 333:(7415,7416,13921,28030,51312),
    393:(8619,8620,10769,32679,50307), 755:(25246,28896,28899,28901,51310),
    773:(45376,45377,45378,45379,45380), 129:(3280,54254,10847,54255,50299),
    185:(3412,54257,18261,54256,51295), 356:(7734,54083,18249,54084,51293),
}
PROFESSION_CAPS = (75,150,225,300,375,450)
PROFESSION_RANKS = ('Journeyman','Expert','Artisan','Master','Grand Master')


def profession_training(skill, character, offers):
    """Next cap upgrade, only when saved base skill and character level qualify."""
    spells = PROFESSION_RANK_SPELLS.get(skill['id'])
    if not spells or skill['max'] not in PROFESSION_CAPS[:-1]:return None
    index = PROFESSION_CAPS.index(skill['max'])
    for offer in offers:
        if (offer['spell'] == spells[index] and offer['skill'] == skill['id']
                and skill['value'] >= offer['required_skill']
                and character.get('level',0) >= offer['required_level']):
            return {'rank':PROFESSION_RANKS[index], 'cap':PROFESSION_CAPS[index+1],
                    'required_skill':offer['required_skill'], 'required_level':offer['required_level']}
    return None


def skills_sql(names,recipes=False):
    if not isinstance(names,(list,tuple)) or not 1<=len(names)<=10:raise ValueError('Choose between 1 and 10 characters.')
    if any(not isinstance(n,str) for n in names):raise ValueError('Choose valid character names.')
    selected=name_filter('c',names)
    rank_spells=','.join(str(spell) for spells in PROFESSION_RANK_SPELLS.values() for spell in spells)
    extra=''
    if recipes:
        if len(names)!=1:raise ValueError('Choose one character for recipes.')
        extra=f"""SELECT JSON_OBJECT('kind','spell','guid',c.guid,'id',sp.spell)
FROM acore_characters.characters c JOIN acore_characters.character_spell sp ON sp.guid=c.guid
WHERE {selected} ORDER BY sp.spell LIMIT 20001;
SELECT JSON_OBJECT('kind','material','id',i.itemEntry,'count',SUM(i.count))
FROM acore_characters.characters c JOIN acore_characters.character_inventory v ON v.guid=c.guid
JOIN acore_characters.item_instance i ON i.guid=v.item
LEFT JOIN acore_characters.character_inventory b ON b.guid=c.guid AND b.item=v.bag AND b.bag=0 AND b.slot BETWEEN 19 AND 22
LEFT JOIN acore_characters.item_instance bi ON bi.guid=b.item
LEFT JOIN acore_world.item_template bt ON bt.entry=bi.itemEntry
WHERE {selected} AND ((v.bag=0 AND v.slot BETWEEN 23 AND 38) OR
(b.item IS NOT NULL AND v.slot<bt.ContainerSlots AND bt.ContainerSlots BETWEEN 0 AND 64))
GROUP BY i.itemEntry LIMIT 2001;"""
    return f"""SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ;
SET SESSION TRANSACTION READ ONLY;
SET SESSION MAX_EXECUTION_TIME=3000;
START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY;
SELECT JSON_OBJECT('kind','meta','read_only',@@SESSION.transaction_read_only);
SELECT JSON_OBJECT('kind','character','guid',c.guid,'name',c.name,'race',c.race,'class',c.class,'level',c.level)
FROM acore_characters.characters c WHERE {selected};
SELECT JSON_OBJECT('kind','skill','guid',c.guid,'id',s.skill,'value',s.value,'max',s.max)
FROM acore_characters.characters c JOIN acore_characters.character_skills s ON s.guid=c.guid
WHERE {selected} ORDER BY c.guid,s.skill LIMIT 2001;
SELECT JSON_OBJECT('kind','profession_training','spell',SpellId,'skill',ReqSkillLine,
'required_skill',ReqSkillRank,'required_level',MIN(ReqLevel))
FROM acore_world.trainer_spell WHERE SpellId IN ({rank_spells})
GROUP BY SpellId,ReqSkillLine,ReqSkillRank LIMIT 201;
{extra}
COMMIT;
"""


def skill_records(rows,metadata,names):
    if sum(r['kind']=='skill' for r in rows)>=2001 or sum(r['kind']=='spell' for r in rows)>=20001 or sum(r['kind']=='material' for r in rows)>=2001:
        raise DatabaseError('Skill data exceeds the dashboard limit; no partial result was displayed.')
    offers=[r for r in rows if r['kind']=='profession_training']
    if len(offers)>=201:raise DatabaseError('Profession training data exceeds the dashboard limit.')
    found={r['name'].lower():r for r in rows if r['kind']=='character'};characters=[]
    for name in names:
        c=found.get(name.lower())
        if not c:characters.append({'name':name,'found':False,'skills':[]});continue
        skills=[]
        for row in rows:
            if row['kind']!='skill' or row['guid']!=c['guid']:continue
            definition=metadata.get('skills',{}).get(str(row['id']),{})
            category=definition.get('category',0)
            skills.append({**row,'name':definition.get('name') or f"Skill #{row['id']}",
                           'description':definition.get('description',''),'category':category,'group':('Racial Skills' if 'racial' in definition.get('name','').lower() else CATEGORIES.get(category,'Other Skills')),
                           'profession':category==11 or row['id'] in SECONDARY,'gathering':row['id'] in GATHERING,'icon':definition.get('icon')})
        for skill in skills:skill['training']=profession_training(skill,c,offers) if skill['profession'] else None
        skills.sort(key=lambda s:(list(CATEGORIES).index(s['category']) if s['category'] in CATEGORIES else 99,s['name'].casefold()))
        characters.append({**c,'found':True,'skills':skills})
    return characters


def applicable(ability,c):
    race=1<<(c['race']-1);cls=1<<(c['class']-1)
    return (not ability['race'] or ability['race']&race) and (not ability['class'] or ability['class']&cls) and not ability['exclude_race']&race and not ability['exclude_class']&cls


def difficulty(value,ability,learned):
    if not learned:return 'unlearned'
    if value<ability['required']:return 'unavailable'
    gray,yellow=ability['gray'],ability['yellow']
    if gray and value>=gray:return 'gray'
    if gray and value>=(yellow+gray)//2:return 'green'
    if yellow and value>=yellow:return 'yellow'
    return 'orange'


def recipe_group(outputs):
    if not outputs:
        return 'Other'
    out = outputs[0]
    if out.get('class') == 2:
        return WEAPONS.get(out.get('subclass'), 'Weapons')
    if out.get('class') == 4:
        return ARMOR.get(out.get('subclass'), 'Armor')
    if out.get('class') == 0:
        return 'Other' if out.get('subclass') == 8 else 'Consumables'
    if out.get('class') == 7:
        return 'Materials & parts'
    return 'Other'


def recipe_sort_key(recipe):
    return (recipe['group'] != 'Other', recipe['group'], recipe['required_skill'], recipe['name'].casefold(), recipe['id'])


def recipe_records(rows,metadata,character,skill_id,tooltip_data=None):
    tooltip_data=tooltip_data or {}
    skill=next((s for s in character['skills'] if s['id']==skill_id),None);value=skill['value'] if skill else 0
    known={r['id'] for r in rows if r['kind']=='spell'};counts={r['id']:r['count'] for r in rows if r['kind']=='material'}
    items={key:dict(value) for key,value in metadata.get('items',{}).items()};recipes=[]
    for row in rows:
        if row['kind']=='profession_item':
            key=str(row['id']);items[key]={**items.get(key,{}),**{k:v for k,v in row.items() if k!='kind'}}
    details={}
    def item(entry):
        if entry not in details:details[entry]=enrich_item(items.get(str(entry),{'id':entry,'name':f'Item #{entry}','icon':None}),tooltip_data)
        return details[entry]
    for record in metadata.get('recipes',{}).get(str(skill_id),{}).values():
        matches=[a for a in record['abilities'] if applicable(a,character)]
        ability=min(matches or record['abilities'],key=lambda a:a['required'])
        explicit=record['id'] in known
        automatic=bool(skill and any(a.get('acquire')==2 or (a.get('acquire')==1 and value>=a['required']) for a in matches))
        learned=explicit or automatic
        superseded=not learned and any(a['superseded'] in known for a in record['abilities'] if a['superseded'])
        status='learned' if learned else 'superseded' if superseded else 'unlearned'
        requirements={}
        for entry,n in record['reagents']:requirements[entry]=requirements.get(entry,0)+n
        reagents=[{**item(entry),'required':n,'owned':counts.get(entry,0)} for entry,n in requirements.items()]
        outputs=[{**item(o['id']),'minimum':o['minimum'],'maximum':o['maximum']} for o in record.get('outputs',[])]
        group=recipe_group(outputs)
        material_count=min((r['owned']//r['required'] for r in reagents),default=None)
        recipes.append({'id':record['id'],'name':record['name'],'rank':record.get('rank',''),'description':record.get('description') or '',
                        'status':status,'learning_source':'Saved spellbook' if explicit else 'Granted by saved skill' if automatic else '', 'required_skill':ability['required'],'restricted':not bool(matches),'difficulty':difficulty(value,ability,learned),
                        'group':group,'outputs':outputs,'reagents':reagents,'icon':outputs[0].get('icon') if outputs else record.get('icon'),
                        'material_count':material_count,'has_materials':all(r['owned']>=r['required'] for r in reagents),
                        'tools':[item(i) for i in record['tools']],
                        'tool_categories':[metadata.get('tool_categories',{}).get(str(i),f'Tool category #{i}') for i in record['tool_categories']],
                        'focus':metadata.get('focuses',{}).get(str(record.get('focus')),f"Workstation #{record['focus']}" if record.get('focus') else ''),
                        'cast_time_ms':tooltip_data.get('casts',{}).get(str(tooltip_data.get('spells',{}).get(str(record['id']),{}).get('cast'))),
                        'tooltip_description':spell_text(record['id'],tooltip_data)[0],
                        'base':record.get('base',[])})
    recipes.sort(key=recipe_sort_key)
    return recipes


def catalogue_recipes(metadata,skill_id,tooltip_data=None,recipe_catalogue=None,source_code=None,query=None,group=None,slot=None,quality=None):
    """Build character-independent, categorised profession recipes from cached metadata."""
    tooltip_data=tooltip_data or {}
    if source_code is not None:
        if type(source_code) is not int or source_code not in RECIPE_SOURCE_NAMES:
            raise ValueError('Choose a valid recipe source code (0-13).')
        if recipe_catalogue is None:
            raise DatabaseError('Chronicles recipe catalogue is unavailable on this realm.')
    if slot is not None and (type(slot) is not int or not 0<=slot<=28):
        raise ValueError('Choose a valid equipment slot (0-28).')
    if quality is not None and (type(quality) is not int or not 0<=quality<=7):
        raise ValueError('Choose a valid item quality (0-7).')
    if query is not None:
        if not isinstance(query,str) or len(query)>100:
            raise ValueError('Search text must be at most 100 characters.')
        query=query.strip()
    if group is not None:
        if not isinstance(group,str) or len(group)>80:
            raise ValueError('Category name must be at most 80 characters.')
        group=group.strip()
    items=metadata.get('items',{})
    raw_recipes=metadata.get('recipes',{}).get(str(skill_id),{})
    details={}
    def item(entry):
        if entry not in details:
            details[entry]=enrich_item(dict(items.get(str(entry),{'id':entry,'name':f'Item #{entry}','icon':None})),tooltip_data)
        return details[entry]

    def build_entry(record,cat_entry):
        abilities=record.get('abilities') or [{'required':0}]
        required=min(a.get('required',0) for a in abilities)
        requirements={}
        for entry,n in record.get('reagents',[]):
            requirements[entry]=requirements.get(entry,0)+n
        reagents=[{**item(entry),'required':n} for entry,n in requirements.items()]
        outputs=[{**item(o['id']),'minimum':o['minimum'],'maximum':o['maximum']} for o in record.get('outputs',[])]
        grp=recipe_group(outputs)
        mask=int(cat_entry['mask']) if cat_entry is not None else (0 if recipe_catalogue is not None else None)
        eligible=(cat_entry is not None) if recipe_catalogue is not None else None
        return {
            'id':record['id'],
            'spell_id':record['id'],
            'name':record['name'],
            'rank':record.get('rank',''),
            'description':record.get('description') or '',
            'group':grp,
            'required_skill':required,
            'icon':outputs[0].get('icon') if outputs else record.get('icon'),
            'outputs':outputs,
            'reagents':reagents,
            'tools':[item(i) for i in record.get('tools',[])],
            'tool_categories':[metadata.get('tool_categories',{}).get(str(i),f'Tool category #{i}') for i in record.get('tool_categories',[])],
            'focus':metadata.get('focuses',{}).get(str(record.get('focus')),f"Workstation #{record['focus']}" if record.get('focus') else ''),
            'cast_time_ms':tooltip_data.get('casts',{}).get(str(tooltip_data.get('spells',{}).get(str(record['id']),{}).get('cast'))),
            'tooltip_description':spell_text(record['id'],tooltip_data)[0],
            'base':record.get('base',[]),
            'chronicles_eligible':eligible,
            'source_mask':mask,
            'sources':recipe_source_codes(mask) if mask is not None else [],
            'source_labels':recipe_source_label_list(mask) if mask is not None else [],
        }

    recipes=[]
    if source_code is not None:
        bit=(1<<(source_code-1)) if source_code>0 else 0
        for sid,cat_entry in recipe_catalogue.items():
            if int(cat_entry['skill'])!=skill_id:
                continue
            mask=int(cat_entry['mask'])
            if bit and not (mask&bit):
                continue
            record=raw_recipes.get(str(sid))
            if record is not None:
                recipes.append(build_entry(record,cat_entry))
            else:
                recipes.append({
                    'id':int(sid),
                    'spell_id':int(sid),
                    'name':cat_entry.get('name') or f'Spell #{sid}',
                    'rank':'',
                    'description':'',
                    'group':'Other',
                    'required_skill':0,
                    'icon':None,
                    'outputs':[],
                    'reagents':[],
                    'tools':[],
                    'tool_categories':[],
                    'focus':'',
                    'cast_time_ms':None,
                    'tooltip_description':'',
                    'base':[],
                    'chronicles_eligible':True,
                    'source_mask':mask,
                    'sources':recipe_source_codes(mask),
                    'source_labels':recipe_source_label_list(mask),
                })
    else:
        for record in raw_recipes.values():
            cat_entry=recipe_catalogue.get(int(record['id'])) if recipe_catalogue is not None else None
            if cat_entry is not None and int(cat_entry['skill'])!=skill_id:
                cat_entry=None
            recipes.append(build_entry(record,cat_entry))

    if group:
        target=group.casefold()
        recipes=[r for r in recipes if r['group'].casefold()==target]
    if slot is not None:
        recipes=[r for r in recipes if (r['outputs'][0].get('slot',0) if r['outputs'] else 0)==slot]
    if quality is not None:
        recipes=[r for r in recipes if any(o.get('quality')==quality for o in r['outputs'])]
    if query:
        terms=query.lower().split()
        recipes=[r for r in recipes if all(
            t in ' '.join((r['name'],str(r['id']),*(o.get('name','') for o in r['outputs']))).lower()
            for t in terms
        )]
    recipes.sort(key=recipe_sort_key)
    return recipes


def _recipe_crafted_outputs(record, skill_id):
    """Return list of (item_id, min_yield, max_yield, is_vellum) produced by one recipe."""
    found = []
    for out in record.get('outputs', []):
        entry = int(out.get('id') or 0)
        if entry > 0:
            found.append((entry, max(1, int(out.get('minimum') or 1)), max(1, int(out.get('maximum') or 1)), False))
    scrolls = record.get('scroll_outputs')
    if scrolls is not None:
        for out in scrolls:
            entry = int(out.get('id') or 0)
            if entry > 0:
                found.append((entry, 1, 1, True))
    elif skill_id == 333:
        effects = record.get('effects') or ()
        items = record.get('items') or ()
        for eff, entry in zip(effects, items):
            if eff == 53 and entry and int(entry) > 0:
                found.append((int(entry), 1, 1, True))
    return found


def crafted_item_ids_by_skill(metadata):
    """Map each supported crafting profession skill ID to its set of craftable output item IDs."""
    result = {}
    if not isinstance(metadata, dict):
        return result
    all_recipes = metadata.get('recipes') or {}
    for skill_id in RECIPE_PROFESSIONS:
        ids = set()
        for record in all_recipes.get(str(skill_id), {}).values():
            for entry, _, _, _ in _recipe_crafted_outputs(record, skill_id):
                ids.add(entry)
        result[skill_id] = frozenset(ids)
    return result


def crafted_items_catalogue(metadata, skill_id, tooltip_data=None, query=None, group=None, quality=None):
    """Build character-independent, deduplicated crafted items for a crafting profession."""
    tooltip_data = tooltip_data or {}
    if type(skill_id) is not int or skill_id not in RECIPE_PROFESSIONS:
        raise ValueError('Choose a supported crafting profession (gathering professions are excluded).')
    if quality is not None and (type(quality) is not int or not 0 <= quality <= 7):
        raise ValueError('Choose a valid item quality (0-7).')
    if query is not None:
        if not isinstance(query, str) or len(query) > 100:
            raise ValueError('Search text must be at most 100 characters.')
        query = query.strip()
    if group is not None:
        if not isinstance(group, str) or len(group) > 80:
            raise ValueError('Category name must be at most 80 characters.')
        group = group.strip()

    items_meta = metadata.get('items', {})
    raw_recipes = metadata.get('recipes', {}).get(str(skill_id), {})
    details = {}

    def item_info(entry):
        if entry not in details:
            base = dict(items_meta.get(str(entry), {'id': entry, 'name': f'Item #{entry}', 'icon': None}))
            details[entry] = enrich_item(base, tooltip_data)
        return details[entry]

    by_item = {}
    for record in raw_recipes.values():
        outputs = _recipe_crafted_outputs(record, skill_id)
        if not outputs:
            continue
        abilities = record.get('abilities') or [{'required': 0}]
        required = min(int(a.get('required', 0)) for a in abilities)
        recipe_id = int(record['id'])
        recipe_name = record.get('name') or f'Spell #{recipe_id}'
        for entry, min_y, max_y, is_vellum in outputs:
            info = item_info(entry)
            existing = by_item.get(entry)
            recipe_ref = {
                'spell_id': recipe_id,
                'name': recipe_name,
                'required_skill': required,
                'minimum': min_y,
                'maximum': max_y,
                'is_vellum': is_vellum,
            }
            if existing is None:
                grp = 'Enchanting Scrolls' if is_vellum else recipe_group([info])
                by_item[entry] = {
                    **info,
                    'id': entry,
                    'item_id': entry,
                    'group': grp,
                    'required_skill': required,
                    'min_yield': min_y,
                    'max_yield': max_y,
                    'is_vellum': is_vellum,
                    'recipes': [recipe_ref],
                }
            else:
                existing['min_yield'] = min(existing['min_yield'], min_y)
                existing['max_yield'] = max(existing['max_yield'], max_y)
                existing['required_skill'] = min(existing['required_skill'], required)
                existing['is_vellum'] = existing['is_vellum'] or is_vellum
                if not any(r['spell_id'] == recipe_id for r in existing['recipes']):
                    existing['recipes'].append(recipe_ref)

    crafted = list(by_item.values())
    for item in crafted:
        item['recipes'].sort(key=lambda r: (r['required_skill'], r['name'].casefold(), r['spell_id']))
    if group:
        target = group.casefold()
        crafted = [c for c in crafted if c['group'].casefold() == target]
    if quality is not None:
        crafted = [c for c in crafted if c.get('quality') == quality]
    if query:
        terms = query.lower().split()
        crafted = [c for c in crafted if all(
            t in ' '.join((
                str(c.get('name') or ''),
                str(c['item_id']),
                *(r['name'] for r in c['recipes']),
                *(str(r['spell_id']) for r in c['recipes']),
            )).lower()
            for t in terms
        )]
    crafted.sort(key=lambda c: (c['group'] != 'Other', c['group'], c['required_skill'], str(c.get('name') or '').casefold(), c['item_id']))
    return crafted


class SkillsProvider:
    def __init__(self,root=ROOT,reader=read_inventory_sql):
        self.reader=reader;self.lock=threading.Lock();self.cached={};self.chronicles_cache=None;self.tooltip_metadata=load_metadata(root)
        try:self.metadata=json.loads((root/'assets'/'profession-metadata.json').read_text())
        except (OSError,ValueError):self.metadata={}
        if not isinstance(self.metadata,dict) or not all(isinstance(self.metadata.get(k),dict) for k in ('skills','recipes','items')):self.metadata={}
        self._crafted_ids=crafted_item_ids_by_skill(self.metadata) if self.metadata else {}

    def crafted_item_map(self):
        return self._crafted_ids

    def crafted_items(self,skill_id,query=None,group=None,quality=None):
        if not self.metadata:
            raise DatabaseError('Skill catalogue is unavailable. Prepare the local profession assets first.')
        if type(skill_id) is not int or skill_id not in RECIPE_PROFESSIONS:
            raise ValueError('Choose a supported crafting profession (gathering professions are excluded).')
        skill=self.metadata.get('skills',{}).get(str(skill_id)) or {
            'id':skill_id,'name':RECIPE_PROFESSIONS[skill_id],'category':11 if skill_id not in SECONDARY else 9,'icon':None
        }
        items=crafted_items_catalogue(
            self.metadata,skill_id,tooltip_data=self.tooltip_metadata,
            query=query,group=group,quality=quality,
        )
        return {
            'skill':{
                'id':skill['id'],
                'name':skill['name'],
                'category':skill['category'],
                'icon':skill.get('icon'),
                'gathering':False,
            },
            'filters':{
                'skill':skill_id,
                'q':query.strip() if isinstance(query,str) and query.strip() else None,
                'group':group.strip() if isinstance(group,str) and group.strip() else None,
                'quality':quality,
            },
            'total_count':len(items),
            'items':items,
        }

    def _supported_skill(self,skill_id):
        if not self.metadata:
            raise DatabaseError('Skill catalogue is unavailable. Prepare the local profession assets first.')
        if type(skill_id) is not int or str(skill_id) not in self.metadata.get('skills',{}) or not (self.metadata['skills'][str(skill_id)]['category']==11 or skill_id in SECONDARY):
            raise ValueError('Choose a supported profession.')
        return self.metadata['skills'][str(skill_id)]

    def _load_chronicles_catalogue(self,loader):
        if loader is None:
            return None
        with self.lock:
            cached=self.chronicles_cache
            if cached and time.monotonic()-cached[0]<60:
                return cached[1]
        data=loader()
        with self.lock:
            self.chronicles_cache=(time.monotonic(),data)
        return data

    def catalog(self,chronicles_available=False):
        if not self.metadata:
            raise DatabaseError('Skill catalogue is unavailable. Prepare the local profession assets first.')
        professions=[]
        for skill in self.metadata['skills'].values():
            if skill['category']==11 or skill['id'] in SECONDARY:
                recipes=self.metadata.get('recipes',{}).get(str(skill['id']),{})
                professions.append({
                    'id':skill['id'],
                    'name':skill['name'],
                    'category':skill['category'],
                    'description':skill.get('description',''),
                    'icon':skill.get('icon'),
                    'gathering':skill['id'] in GATHERING,
                    'has_recipes':bool(recipes),
                    'recipe_count':len(recipes),
                })
        professions.sort(key=lambda s:(s['category']!=11,s['name']))
        return {
            'professions':professions,
            'chronicles_available':bool(chronicles_available),
            'available_sources':[{'code':code,'label':label} for code,label in RECIPE_SOURCES] if chronicles_available else [],
        }

    def recipes_catalogue(self,skill_id,source_code=None,query=None,group=None,slot=None,quality=None,chronicles_loader=None):
        skill=self._supported_skill(skill_id)
        recipe_catalogue=None
        chronicles_available=False
        if chronicles_loader is not None:
            try:
                recipe_catalogue=self._load_chronicles_catalogue(chronicles_loader)
                chronicles_available=recipe_catalogue is not None
            except DatabaseError:
                if source_code is not None:
                    raise
        recipes=catalogue_recipes(
            self.metadata,skill_id,tooltip_data=self.tooltip_metadata,
            recipe_catalogue=recipe_catalogue,source_code=source_code,
            query=query,group=group,slot=slot,quality=quality,
        )
        return {
            'skill':{
                'id':skill['id'],
                'name':skill['name'],
                'category':skill['category'],
                'icon':skill.get('icon'),
                'gathering':skill['id'] in GATHERING,
            },
            'filters':{
                'skill':skill_id,
                'source':source_code,
                'source_label':RECIPE_SOURCE_NAMES.get(source_code) if source_code is not None else None,
                'q':query.strip() if isinstance(query,str) and query.strip() else None,
                'group':group.strip() if isinstance(group,str) and group.strip() else None,
                'slot':slot,
                'quality':quality,
            },
            'chronicles_available':chronicles_available,
            'available_sources':[{'code':code,'label':label} for code,label in RECIPE_SOURCES] if chronicles_available else [],
            'total_count':len(recipes),
            'recipes':recipes,
        }

    def get(self,names,skill_id=None):
        sql=skills_sql(names,skill_id is not None)
        if not self.metadata:raise DatabaseError('Skill catalogue is unavailable. Prepare the local profession assets first.')
        if skill_id is not None:
            if type(skill_id) is not int or str(skill_id) not in self.metadata.get('skills',{}) or not (self.metadata['skills'][str(skill_id)]['category']==11 or skill_id in SECONDARY):
                raise ValueError('Choose a supported profession.')
        if skill_id is not None:
            ids=set()
            for recipe in self.metadata.get('recipes',{}).get(str(skill_id),{}).values():
                ids.update(item['id'] for item in recipe.get('outputs',[]))
                ids.update(item for item,count in recipe.get('reagents',[]))
                ids.update(recipe.get('tools',[]))
            if len(ids)>10000 or any(type(i) is not int or not 1<=i<=4294967295 for i in ids):
                raise DatabaseError('Profession item catalogue exceeds the supported limit.')
            if ids:
                fields={field:field for field in ITEM_TOOLTIP_FIELDS}
                fields.update({'id':'entry','name':'name','quality':'Quality','level':'ItemLevel',
                               'required_level':'RequiredLevel','sell_price':'SellPrice','description':'description',
                               'required_skill':'RequiredSkill','skill_rank':'RequiredSkillRank'})
                fields.update({'max_stack':'stackable'})
                fields.update({name+'_'+str(i):name+'_'+str(i) for name in ('spellid','spelltrigger') for i in range(1,6)})
                columns=','.join(f"'{key}',t.{column}" for key,column in fields.items())
                query=f"SELECT JSON_OBJECT('kind','profession_item',{columns}) FROM acore_world.item_template t WHERE t.entry IN ({','.join(map(str,sorted(ids)))}) LIMIT {len(ids)+1};\n"
                sql=sql.replace('COMMIT;',query+'COMMIT;')
        key=(tuple(n.lower() for n in names),skill_id)
        with self.lock:
            cached=self.cached.get(key)
            if cached and time.monotonic()-cached[0]<2:return cached[1]
            if not self.metadata:raise DatabaseError('Skill catalogue is unavailable. Prepare the local profession assets first.')
            rows=self.reader(sql);characters=skill_records(rows,self.metadata,names)
            data={'characters':characters,'refreshed_at':datetime.now(timezone.utc).isoformat(),
                  'professions':[dict(s,gathering=s['id'] in GATHERING,has_recipes=bool(self.metadata.get('recipes',{}).get(str(s['id'])))) for s in self.metadata['skills'].values() if s['category']==11 or s['id'] in SECONDARY]}
            data['professions'].sort(key=lambda s:(s['category']!=11,s['name']))
            if skill_id is not None:
                if not characters[0]['found']:raise LookupError('No saved character found with that name.')
                data['recipes']=recipe_records(rows,self.metadata,characters[0],skill_id,self.tooltip_metadata);data['skill_id']=skill_id
            if len(self.cached)>=64:self.cached.pop(next(iter(self.cached)))
            self.cached[key]=(time.monotonic(),data);return data
