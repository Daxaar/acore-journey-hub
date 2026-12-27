"""Read-only, realm-local quest relationship graph and saved progression."""
from collections import defaultdict, deque
from functools import cached_property
import json
import subprocess
import threading
import time

from connection import mysql_command, database_sql, database_environment
from mysql_access import DatabaseError, name_filter
from quest_discovery import ChainIndex, restricted_quests
from quest_log import ALLIANCE_RACES, HORDE_RACES

MAX_NODES = 200
MAX_CATALOGUE = 30000
CACHE_SECONDS = 900
HEADER = """SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ;
SET SESSION TRANSACTION READ ONLY;
SET SESSION MAX_EXECUTION_TIME=3000;
START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY;
SELECT JSON_OBJECT('kind','meta','read_only',@@SESSION.transaction_read_only);
"""
CATALOGUE = """
SELECT JSON_ARRAY('quest',q.ID,q.LogTitle,q.MinLevel,q.AllowableRaces,q.RewardNextQuest,
 COALESCE(a.PrevQuestID,0),COALESCE(a.NextQuestID,0),COALESCE(a.ExclusiveGroup,0),
 COALESCE(a.BreadcrumbForQuestId,0),COALESCE(a.AllowableClasses,0),COALESCE(a.SpecialFlags,0),
 q.Flags,COALESCE(a.MaxLevel,0),COALESCE(a.RequiredSkillID,0),COALESCE(a.RequiredSkillPoints,0),
 COALESCE(a.RequiredMinRepFaction,0),COALESCE(a.RequiredMaxRepFaction,0),
 q.RequiredFactionId2,q.TimeAllowed,q.QuestSortID,IF(st.startquest IS NULL,0,1),q.QuestLevel)
FROM acore_world.quest_template q LEFT JOIN acore_world.quest_template_addon a ON a.ID=q.ID
LEFT JOIN (SELECT DISTINCT startquest FROM acore_world.item_template WHERE startquest>0) st ON st.startquest=q.ID
ORDER BY q.ID LIMIT 30001;
SELECT JSON_ARRAY('condition',SourceEntry,ElseGroup,ConditionTypeOrReference,ConditionTarget,
 ConditionValue1,ConditionValue2,ConditionValue3,NegativeCondition,IF(ScriptName='',0,1))
FROM acore_world.conditions WHERE SourceTypeOrReferenceId=19 AND SourceGroup=0 ORDER BY SourceEntry,ElseGroup LIMIT 30001;
SELECT JSON_ARRAY('seasonal', questId) FROM (
 SELECT questId FROM acore_world.game_event_seasonal_questrelation
 UNION SELECT quest FROM acore_world.game_event_creature_quest JOIN acore_world.game_event USING(eventEntry)
 WHERE holiday>0 OR description='New Year''s Eve'
 UNION SELECT quest FROM acore_world.game_event_gameobject_quest JOIN acore_world.game_event USING(eventEntry)
 WHERE holiday>0 OR description='New Year''s Eve'
) AS holiday_quests LIMIT 30001;
SELECT JSON_ARRAY('disabled',entry) FROM acore_world.disables WHERE sourceType=1 LIMIT 30001;
"""


def read_rows(sql):
    try:
        result = subprocess.run(mysql_command(), env=database_environment(),
            input=database_sql(HEADER + sql + "\nCOMMIT;"), text=True, encoding='utf-8',
            capture_output=True, timeout=15)
        if result.returncode or len(result.stdout)>10000000:
            raise ValueError
        rows=[json.loads(line) for line in result.stdout.splitlines() if line.strip()]
        if not rows or rows[0] != {'kind':'meta','read_only':1}:
            raise ValueError
        return rows[1:]
    except (OSError, subprocess.TimeoutExpired, ValueError, TypeError) as exc:
        raise DatabaseError('Quest chain data unavailable from the read-only realm connection.') from exc


FIELDS = ('id','title','min_level','race_mask','reward_next','prev','next','exclusive','breadcrumb',
          'class_mask','special','flags','max_level','skill','skill_points','rep_min','rep_max','rep_objective','timed','sort','item_start','level')
QUEST_CONDITIONS = {8,9,14,28,47,48,101}
SEASONAL_SORTS = {-22,-284,-366,-369,-370,-374,-376}
def seasonal(row): return row.get('sort') in SEASONAL_SORTS and not row.get('special',0)&1

class RelationshipIndex:
    def __init__(self, rows):
        self.nodes={}
        self.conditions=defaultdict(list)
        self.disabled=set()
        self.seasonal_ids=set()
        self.prev=defaultdict(list)
        self.reward_prev=defaultdict(set)
        self.breadcrumb_prev=defaultdict(set)
        self.groups=defaultdict(list)
        self.adj=defaultdict(set)
        self.edges={}
        counts=defaultdict(int)
        for row in rows:
            counts[row[0]]+=1
            if row[0]=='quest':
                q=dict(zip(FIELDS,row[1:]))
                q['title']=q['title'] or 'Quest #'+str(q['id'])
                self.nodes[q['id']]=q
                if q['exclusive']: self.groups[q['exclusive']].append(q['id'])
                if q['sort'] in SEASONAL_SORTS:
                    self.seasonal_ids.add(q['id'])
            elif row[0]=='seasonal':
                self.seasonal_ids.add(row[1])
            elif row[0]=='condition': self.conditions[row[1]].append(tuple(row[2:]))
            elif row[0]=='disabled': self.disabled.add(row[1])
        if not self.nodes or any(n>MAX_CATALOGUE for n in counts.values()):
            raise DatabaseError('Quest catalogue is empty or exceeds its safety limit.')
        # Preserve the loader order: iterate templates in stable ID order; exact mixed negative-group
        # early-return order may depend on the core hash-table iteration, so availability is unknown.
        for q in self.nodes.values():
            i=q['id']
            if q['prev']:
                self.previous(abs(q['prev']),i,q['prev'],'PrevQuestID')
            if q['next']:
                self.previous(i,q['next'],i,'NextQuestID')
            if q['reward_next']:
                self.reward_prev[q['reward_next']].add(i)
                self.link(i,q['reward_next'],'suggested','RewardNextQuest')
            if q['breadcrumb']:
                self.breadcrumb_prev[q['breadcrumb']].add(i)
                self.link(i,q['breadcrumb'],'breadcrumb','BreadcrumbForQuestId')
        for group, members in self.groups.items():
            # Star links provide connected component membership, not an invented dependency.
            for member in members[1:]:
                self.link(members[0],member,'exclusive' if group>0 else 'group','ExclusiveGroup')
        for target, clauses in self.conditions.items():
            for elsewhere,kind,subject,val,v2,v3,neg,script in clauses:
                if kind in QUEST_CONDITIONS and val>0:
                    self.link(val,target,'condition','Condition '+str(kind))
        self.progression=any(66000<=k<=66030 for k in self.nodes)

    @cached_property
    def faction_blocks(self):
        """Exclude a quest only when every playable race on that side is blocked."""
        return {side: set.intersection(*(restricted_quests(self, race, None)
                                         for race in range(1, 12) if mask & (1 << (race - 1))))
                for side, mask in [('alliance', ALLIANCE_RACES), ('horde', HORDE_RACES)]}

    @cached_property
    def discovery(self):
        return ChainIndex(self)

    def previous(self, source,target,signed,field):
        if signed not in self.prev[target]:
            self.prev[target].append(signed)
        kind='active' if signed<0 else 'required'
        self.link(source,target,kind,field)

    def link(self,a,b,kind,source):
        if not a or not b: return
        self.adj[a].add(b); self.adj[b].add(a)
        k=(a,b,kind)
        if k not in self.edges:
            self.edges[k]=set()
        self.edges[k].add(source)

    def component(self,selected):
        if selected not in self.nodes:
            raise LookupError('Quest not found.')
        seen={selected}; queue=deque([selected]); traversal=[]
        while queue:
            q=queue.popleft(); traversal.append(q)
            for other in sorted(self.adj[q]-seen):
                seen.add(other); queue.append(other)
        if len(traversal)>MAX_NODES:
            chain=self.discovery.for_quest(selected)
            if chain:
                members={i for layer in chain['layers'] for i in layer}|set(chain['unresolved'])
                prioritised=[q for q in traversal if q in members][:MAX_NODES]
                remaining=MAX_NODES-len(prioritised)
                visible=set(prioritised)|set([q for q in traversal if q not in members][:remaining])
            else:
                visible=set(traversal[:MAX_NODES])
        else:
            visible=set(traversal)
        edges=[]
        for (a,b,kind), sources in self.edges.items():
            if a not in visible or b not in visible:continue
            if kind=='suggested' and (a,b,'required') in self.edges: continue
            edges.append(dict(source=a,target=b,kind=kind,provenance=sorted(sources)))
        nodes=[]
        for i in sorted(visible):
            q=self.nodes.get(i)
            if q is None:
                nodes.append(dict(id=i,title='Missing quest #'+str(i),missing=True,previous=[],gate='unknown'))
                continue
            prev=self.prev[i]
            alternatives=[]
            for p in prev:
                source=self.nodes.get(abs(p),{})
                group=source.get('exclusive',0)
                members=list(self.groups[group]) if group<0 else [abs(p)]
                alternatives.append(dict(ids=members,kind='active' if p<0 else 'rewarded',
                                         all=group<0,anomaly=p<0 and group<0))
            gate='OR' if len(alternatives)>1 else 'AND' if alternatives and alternatives[0]['all'] else ''
            nodes.append(dict(id=i,title=q['title'],min_level=q['min_level'],max_level=q['max_level'],
                race_mask=q['race_mask'],class_mask=q['class_mask'],repeatable=bool(q['special']&1),
                exclusive=q['exclusive'],item_start=bool(q['item_start']),previous=alternatives,gate=gate,
                conditions=bool(self.conditions[i]),disabled=i in self.disabled))
        # Expand required negative-group members directly into the gate, even if they are
        # only related by their shared group in the raw world data.
        known={(e['source'],e['target'],e['kind']) for e in edges}
        for n in nodes:
            for alt in n['previous']:
                if alt['all']:
                    for source in alt['ids']:
                        kind='active' if alt['kind']=='active' else 'required'
                        k=(source,n['id'],kind)
                        if source in visible and k not in known:
                            edges.append(dict(source=source,target=n['id'],kind=kind,provenance=['ExclusiveGroup']))
                            known.add(k)
        return dict(selected=selected,nodes=nodes,edges=edges,total=len(seen),truncated=len(seen)>len(visible),
                    schema=1,has_chain=bool(self.adj[selected]),progression_realm=self.progression)

    def required_ids(self, graph):
        ids={n['id'] for n in graph['nodes']}
        for n in graph['nodes']:
            q=self.nodes.get(n['id'])
            if not q:continue
            ids.update(abs(p) for p in self.prev[q['id']])
            for p in self.prev[q['id']]:
                pinfo=self.nodes.get(abs(p),{})
                if pinfo.get('exclusive',0)<0: ids.update(self.groups[pinfo['exclusive']])
            ids.update(self.groups[q['exclusive']]); ids.update(self.reward_prev[q['id']])
            ids.update(self.breadcrumb_prev[q['id']])
            ids.update(x for x in (q['reward_next'],q['breadcrumb']) if x)
            ids.update(v for _,k,_,v,*_ in self.conditions[q['id']] if k in QUEST_CONDITIONS and v>0)
        return ids

    def availability(self,qid,c,active,rewarded,skills):
        q=self.nodes.get(qid)
        if not q or not c:return 'unknown',['Missing quest or character data']
        reasons=[]; unknown=[]
        if qid in self.disabled: unknown.append('Quest disable rule')
        if not (1<=c['class']<=32 and 1<=c['race']<=32):return 'unknown',['Unknown character race/class']
        if c['level']<q['min_level'] or q['max_level'] and c['level']>q['max_level']: reasons.append('Level restriction')
        if q['race_mask'] not in (0,-1,4294967295) and not q['race_mask'] & (1<<(c['race']-1)): reasons.append('Race / faction restriction')
        if q['class_mask'] not in (0,-1,4294967295) and not q['class_mask'] & (1<<(c['class']-1)): reasons.append('Class restriction')
        if q['skill'] and skills.get(q['skill'],0)<q['skill_points']: reasons.append('Required skill')
        def effective(i):
            row=self.nodes.get(i)
            if row is None: return None
            if i in active:return active[i]!=0
            if seasonal(row):return None
            if row['special']&1:return False
            return i in rewarded
        prev=self.prev[qid]
        gates=[]
        for p in prev:
            info=self.nodes.get(abs(p))
            if not info: gates.append(None); continue
            group=info['exclusive']
            vals=list(self.groups[group]) if group<0 else [abs(p)]
            if p<0 and group<0:
                gates.append(None); continue
            # Seasonal/daily/repeatable reward validity is not unconditionally established.
            results=[]
            for v in vals:
                if p<0: results.append(effective(v))
                elif seasonal(self.nodes.get(v,{})):
                    results.append(None)
                else: results.append(v in rewarded)
            gates.append(False if False in results else None if None in results else True)
        if gates:
            mixed_groups=len(gates)>1 and any(self.nodes.get(abs(p),{}).get('exclusive',0)<0 for p in prev)
            if all(v is False for v in gates):reasons.append('Previous quest requirements not met')
            elif mixed_groups or not any(v is True for v in gates):unknown.append('Complex prerequisite alternatives')
        if q['exclusive']>0:
            for i in self.groups[q['exclusive']]:
                if i==qid:continue
                other=self.nodes.get(i,{})
                if active.get(i,0)!=0 or (i in rewarded and not (q['special']&1 and other.get('special',0)&1)):
                    if seasonal(other) or other.get('special',0)&1 or other.get('flags',0)&(4096|32768):
                        unknown.append('Repeatable exclusive alternative')
                    else:reasons.append('Mutually exclusive quest already started or handed in')
        if q['reward_next'] and effective(q['reward_next']) is True:reasons.append('Later chain quest already started or handed in')
        if any(active.get(i,0)!=0 for i in self.reward_prev[qid]):reasons.append('Previous suggested chain quest still active')
        if q['breadcrumb'] and (effective(q['breadcrumb']) is True or q['breadcrumb'] in rewarded):reasons.append('Breadcrumb destination already started or handed in')
        if any(active.get(i) in (1,3,5) for i in self.breadcrumb_prev[qid]):reasons.append('Active breadcrumb must be resolved')
        # Conditions: tri-state, AND throughout a clause and OR between ElseGroups.
        clauses=defaultdict(list)
        for group,kind,target,val,v2,v3,negative,script in self.conditions[qid]:
            answer=None
            if not script and target==0 and val in self.nodes:
                if kind==8: answer=None if seasonal(self.nodes[val]) else val in rewarded and not self.nodes[val]['special']&1
                elif kind==9: answer=active.get(val)==3
                elif kind==14: e=effective(val); answer=None if e is None else not e
                elif kind==28: answer=None if seasonal(self.nodes[val]) else active.get(val)==1 and (val not in rewarded or bool(self.nodes[val]['special']&1))
                elif kind==47:
                    status=active.get(val,0)
                    if not status and val in rewarded and not self.nodes[val]['special']&1:status=6
                    answer=None if seasonal(self.nodes[val]) else bool((v2&(1<<status)) or (v2&64 and val in rewarded and not self.nodes[val]['special']&1))
            if negative and answer is not None:answer=not answer
            clauses[group].append(answer)
        if clauses:
            evaluated=[False if False in v else None if None in v else True for v in clauses.values()]
            if all(v is False for v in evaluated):reasons.append('Additional quest conditions not met')
            elif not any(v is True for v in evaluated):unknown.append('Additional conditions require runtime evaluation')
        if q['rep_min'] or q['rep_max'] or q['rep_objective']:unknown.append('Reputation requirement')
        if seasonal(q) or q['flags']&(4096|32768) or q['special']&1:unknown.append('Repeatable / seasonal / reset availability')
        if q['timed']:unknown.append('Timed quest restrictions')
        if q['item_start']:unknown.append('Quest-starting item possession not checked')
        if self.progression:unknown.append('Individual Progression / realm phase not evaluated')
        if reasons:return 'blocked',list(dict.fromkeys(reasons+unknown))
        return ('unknown' if unknown else 'candidate'),list(dict.fromkeys(unknown))

    def progress(self, graph, rows, names):
        characters={r[1].lower():dict(guid=r[2],name=r[1],level=r[3],race=r[4],**{'class':r[5]}) for r in rows if r[0]=='character'}
        active=defaultdict(dict); rewards=defaultdict(set); history=defaultdict(set); skills=defaultdict(dict)
        for row in rows:
            if row[0]=='status':active[row[1]][row[2]]=row[3]
            elif row[0]=='rewarded':
                history[row[1]].add(row[2])
                if row[3]:rewards[row[1]].add(row[2])
            elif row[0]=='skill':skills[row[1]][row[2]]=row[3]
        roster=[]
        for name in names:
            c=characters.get(name.lower()); roster.append(c or {'name':name,'class':None,'guid':None})
        for n in graph['nodes']:
            n['progress']=[]
            for c in roster:
                guid=c['guid']; qid=n['id']; status=active[guid].get(qid)
                state={1:'ready',3:'active',5:'failed'}.get(status)
                if not state:
                    state='unknown' if guid is None or n.get('missing') or status not in (None,0) else 'completed' if qid in rewards[guid] and not n.get('repeatable') else 'missing'
                availability,reasons=('not_applicable',[])
                if state=='missing':
                    availability,reasons=self.availability(qid,c,active[guid],rewards[guid],skills[guid])
                if state=='unknown':availability='unknown'
                n['progress'].append(dict(name=c['name'],level=c.get('level'),**{'class':c.get('class')},
                    state=state,availability=availability,reasons=reasons,previously_completed=qid in history[guid]))
        graph['characters']=roster
        return graph


class QuestChainProvider:
    def __init__(self, reader=read_rows):
        self.reader=reader; self.lock=threading.Lock(); self.index=None; self.loaded=0

    def catalogue(self, refresh=False):
        """Share the same realm snapshot between discovery and the legacy graph."""
        with self.lock:
            age = time.monotonic() - self.loaded
            if self.index is None or age > CACHE_SECONDS or (refresh and age > 10):
                self.index = RelationshipIndex(self.reader(CATALOGUE))
                self.loaded = time.monotonic()
            return self.index

    def get(self,quest_id,names=(),refresh=False):
        if type(quest_id) is not int or not 0<quest_id<=2147483647:raise ValueError('Invalid quest ID.')
        if len(names)>32:raise ValueError('Choose at most 32 characters.')
        if names:name_filter('c',names)
        index = self.catalogue(refresh)
        graph=index.component(quest_id)
        if not names or not graph['has_chain']:
            graph['characters']=[];return graph
        ids=index.required_ids(graph)
        if len(ids)>2000:raise DatabaseError('Quest chain prerequisite data exceeds the safety limit. Select a smaller view.')
        selected=name_filter('c',names); ilist=','.join(str(i) for i in sorted(ids))
        skills=sorted({index.nodes[i]['skill'] for i in ids if i in index.nodes and index.nodes[i]['skill']})
        sql=f"""
SELECT JSON_ARRAY('character',c.name,c.guid,c.level,c.race,c.class) FROM acore_characters.characters c WHERE {selected};
SELECT JSON_ARRAY('status',c.guid,s.quest,s.status) FROM acore_characters.characters c JOIN acore_characters.character_queststatus s ON s.guid=c.guid WHERE {selected} AND s.quest IN ({ilist});
SELECT JSON_ARRAY('rewarded',c.guid,r.quest,r.active) FROM acore_characters.characters c JOIN acore_characters.character_queststatus_rewarded r ON r.guid=c.guid WHERE {selected} AND r.quest IN ({ilist});
"""
        if skills:sql+=f"SELECT JSON_ARRAY('skill',c.guid,s.skill,s.value) FROM acore_characters.characters c JOIN acore_characters.character_skills s ON s.guid=c.guid WHERE {selected} AND s.skill IN ({','.join(map(str,skills))});"
        graph=index.progress(graph,self.reader(sql),names)
        graph['refreshed_at']=int(time.time()*1000)
        return graph
