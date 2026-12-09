"""Bounded, realm-local crafted bag fallback. No game writes or calculated-price feedback."""
from collections import defaultdict
import json, math
from statistics import median
from pathlib import Path
from auctions import PREFIX

CAP=10_000_000 # 1,000 gold per bag; fail closed outside this range

def query(reader, sql):
    return reader(PREFIX+sql+';\nCOMMIT;')

def rarity(routes):
    return min(routes, default=1.0)

def drop_multiplier(chance, raid=False, dungeon=False):
    if not 0<chance<=100: return 1.0
    return min(2.5 if raid else 1.75 if dungeon else 1.5, 1+max(0,math.log10(100/chance))*.20)

def estimate(recipes, bags, market, vendors, raw, routes, cooldowns):
    """Never use a locally calculated candidate as an input; recurse or use independent prices."""
    def cost(item, path):
        if item in path or len(path)>=12:return None
        if item in vendors:return vendors[item]
        if item in market:return market[item]
        if item in recipes:
            estimates=[recipe_cost(r,path|{item}) for r in recipes[item]]
            valid=[e['value'] for e in estimates if e]
            if item in raw:valid.append(raw[item])
            return min(valid) if valid else None
        return raw.get(item)
    def recipe_cost(r,path):
        if not r['reagents'] or r['quantity']<=0:return None
        parts=[]
        for item,n in r['reagents']:
            value=cost(item,path)
            if not value or n<=0:return None
            parts.append({'id':item,'count':n,'unit':value})
        base=sum(x['count']*x['unit'] for x in parts)/r['quantity']
        scarcity=rarity(routes.get(r['spell'],[]))
        cooldown=min(1.35,1+cooldowns.get(r['spell'],0)/86400000*.075)
        value=math.ceil(base*1.15*scarcity*cooldown)
        return {'spell':r['spell'],'materials':round(base),'reagents':parts,'margin':1.15,'scarcity':scarcity,'cooldown':cooldown,'value':value}
    result={}
    for item in sorted(bags):
        options=[recipe_cost(r,{item}) for r in recipes.get(item,[])]
        options=[o for o in options if o and 0<o['value']<=CAP]
        if options:result[item]=min(options,key=lambda x:x['value'])
    return result

def calculate(metadata, market, reader, allowed, bot_ids, cooldown_path=None):
    meta=json.loads(Path(metadata).read_text())
    recipes=defaultdict(list)
    for group in meta['recipes'].values():
        for r in group.values():
            for o in r['outputs']:
                if o['minimum']==o['maximum'] and o['minimum']>0 and r['reagents']:
                    recipes[o['id']].append({'spell':r['id'],'quantity':o['minimum'],'reagents':r['reagents']})
    rows=query(reader,"SELECT JSON_OBJECT('id',entry,'name',name,'vendor',SellPrice) FROM acore_world.item_template WHERE class=1 AND subclass=0 AND bonding IN (0,2,3) AND ContainerSlots>0")
    names={r['id']:r['name'] for r in rows}; floors={r['id']:r['vendor'] for r in rows}; bags=set(names)&recipes.keys()
    if allowed is not None:bags &= allowed
    relevant=set(bags); frontier=set(bags)
    for _ in range(12):
        nxt={i for item in frontier for r in recipes.get(item,[]) for i,n in r['reagents']}-relevant
        relevant|=nxt; frontier=nxt
        if not frontier:break
    if not bags:return {}
    if len(relevant)>500:raise ValueError('Crafted bag material catalogue too large')
    # Scope generated outputs to realm catalogue; vendor-only materials need not be AH-stockable.
    spellids={r['spell'] for i in relevant for r in recipes.get(i,[])}
    ids=','.join(map(str,sorted(relevant))); spells=','.join(map(str,sorted(spellids))) or '0'
    vendors={r['id']:r['buy'] for r in query(reader,f"SELECT JSON_OBJECT('id',t.entry,'buy',t.BuyPrice) FROM acore_world.item_template t WHERE t.entry IN ({ids}) AND t.BuyPrice>0 AND EXISTS (SELECT 1 FROM acore_world.npc_vendor v WHERE v.item=t.entry AND v.ExtendedCost=0 AND v.maxcount=0)")}
    raw={}; safe_bots=[i for i in bot_ids if type(i) is int and i>0]
    # Only non-bag inputs from established bot listings; this policy never publishes their computed prices. Recursion preferred.
    rawids=','.join(map(str,sorted(relevant-bags))) or '0'
    if safe_bots:
        botlist=','.join(map(str,safe_bots))
        samples=defaultdict(list)
        for r in query(reader,f"SELECT JSON_OBJECT('id',i.itemEntry,'price',FLOOR(a.buyoutprice/i.count)) FROM acore_characters.auctionhouse a JOIN acore_characters.item_instance i ON i.guid=a.itemguid WHERE i.itemEntry IN ({rawids}) AND a.itemowner IN ({botlist}) AND a.buyoutprice>0 AND i.count>0 AND a.time>UNIX_TIMESTAMP() LIMIT 10000"):
            samples[r['id']].append(r['price'])
        raw={i:round(median(v)) for i,v in samples.items() if len(v)>=2}
    routes=defaultdict(list)
    for r in query(reader,f"SELECT JSON_OBJECT('spell',SpellId) FROM acore_world.trainer_spell WHERE SpellId IN ({spells}) GROUP BY SpellId"):
        routes[r['spell']].append(1.0)
    patterns=query(reader,f"SELECT JSON_OBJECT('id',entry,'spell',spellid_2,'rep',RequiredReputationRank,'faction',RequiredReputationFaction) FROM acore_world.item_template WHERE class=9 AND spellid_1=483 AND spellid_2 IN ({spells})")
    byid={r['id']:r for r in patterns}; patternids=','.join(map(str,byid)) or '0'
    for r in query(reader,f"SELECT JSON_OBJECT('id',item,'limited',maxcount,'cost',ExtendedCost) FROM acore_world.npc_vendor WHERE item IN ({patternids})"):
        p=byid[r['id']]; rep={5:1.1,6:1.2,7:1.35}.get(p['rep'],1.0) if p['faction'] else 1.0
        routes[p['spell']].append(min(1.5,rep*(1.1 if r['limited'] else 1)*(1.15 if r['cost'] else 1)))
    # Direct independent drops; grouped/reference/conditional probabilities unknown, not guessed.
    for r in query(reader,f"SELECT JSON_OBJECT('id',l.Item,'chance',MAX(l.Chance)) FROM acore_world.creature_loot_template l WHERE l.Item IN ({patternids}) AND l.Reference=0 AND l.GroupId=0 AND l.QuestRequired=0 AND l.Chance>0 GROUP BY l.Item"):
        routes[byid[r['id']]['spell']].append(drop_multiplier(r['chance']))
    cooldowns={}
    if cooldown_path:
        cooldowns={int(k):v for k,v in json.loads(Path(cooldown_path).read_text()).items() if type(v) is int and 0<=v<=604800000}
    # SQL overrides supersede extracted DBC recovery fields.
    for r in query(reader,f"SELECT JSON_OBJECT('spell',ID,'ms',GREATEST(RecoveryTime,CategoryRecoveryTime)) FROM acore_world.spell_dbc WHERE ID IN ({spells})"):
        cooldowns[r['spell']]=max(0,r['ms'])
    result=estimate(recipes,bags,market,vendors,raw,routes,cooldowns)
    for i,r in result.items():
        r['name']=names[i];r['value']=max(r['value'],floors[i]);r['materials']=max(r['materials'],floors[i])
    return result
