"""Read-only quest and chain resources. Only the world index is shared."""

from quest_discovery import ChainIndex, restricted_quests
from quest_log import parameters, ALLIANCE_RACES, HORDE_RACES
from mysql_access import DatabaseError, name_filter

LEVEL_FIELDS = ('minimum', 'recommended')
LEVEL_PARAMS = {field+'_'+bound for field in LEVEL_FIELDS for bound in ('from', 'to')}


def level_ranges(query):
    ranges = {}
    for field in LEVEL_FIELDS:
        if field+'_from' not in query and field+'_to' not in query:
            continue
        low, high = query.get(field+'_from', '1'), query.get(field+'_to', '255')
        if not (low.isdecimal() and high.isdecimal() and 1 <= int(low) <= int(high) <= 255):
            raise ValueError(f'Choose {field} levels from 1 to 255, lowest first.')
        ranges[field] = (int(low), int(high))
    return ranges


PAGE_SIZE = 30
FILTERS = ('all', 'not_started', 'in_progress', 'completed', 'incomplete')
SORTS = ('title', 'shortest', 'longest', 'minimum')
PATHS = ('/api/quest-catalogue', '/api/quest-chains')


class Catalogue:
    def __init__(self, provider, path, params, allowed=()):
        if set(params) - LEVEL_PARAMS - {'q', 'class', 'page', 'sort', 'hide_seasonal', 'id', 'name', 'progress', 'faction'} or any(
                len(v) != 1 for v in params.values()):
            raise ValueError('Supply one value per catalogue parameter.')
        query = {k: v[0] for k, v in params.items()}
        self.ranges = level_ranges(query)
        self.chains = path == PATHS[1]
        self.page = int(query.get('page', 0))
        search = query.get('q', '')
        self.class_id = int(query.get('class', 0))
        self.selected = int(query['id']) if 'id' in query else None
        parameters('all', search=search, page=self.page,
                   class_id=self.class_id, quest_id=self.selected)
        self.search = search.strip().casefold()
        self.sort = query.get('sort', 'title')
        if self.sort not in SORTS or query.get('hide_seasonal', '0') not in ('0', '1'):
            raise ValueError('Invalid sort or seasonal option.')
        name = query.get('name', '')
        self.progress = query.get('progress', 'all')
        if self.progress not in FILTERS or (not name and self.progress != 'all'):
            raise ValueError('Choose a character and a valid progress filter.')
        self.faction = query.get('faction', 'both')
        if self.faction not in ('both', 'alliance', 'horde'):
            raise ValueError('Choose Alliance, Horde or both.')
        if name:
            name_filter('c', [name])
            if name.lower() not in {member.lower() for member in allowed}:
                raise PermissionError('Choose a saved group member or watched playerbot.')
        self.world = provider.catalogue()
        self.player = Progress(provider.reader, name, self.world) if name else None
        self.blocks = self.world.faction_blocks
        if self.player and self.player.identity:
            race, class_id = self.player.identity
            self.faction = 'alliance' if (1 << (race - 1)) & ALLIANCE_RACES else 'horde'
            restricted = restricted_quests(self.world, race, class_id)
        else:
            restricted = self.blocks.get(self.faction)
        self.index = ChainIndex(self.world, restricted) if restricted else self.world.discovery
        self.hidden = set(self.index.excluded)
        if query.get('hide_seasonal') == '1':
            self.hidden.update(self.world.seasonal_ids)
            excluded = {self.index.membership.get(i) for i in self.world.seasonal_ids} - {None}
            self.hidden.update(i for i, cid in self.index.membership.items() if cid in excluded)

    def side(self, i):
        alliance = i not in self.blocks['alliance']
        horde = i not in self.blocks['horde']
        if alliance != horde:
            return 'alliance' if alliance else 'horde'
        return None

    def quest(self, i):
        q = self.world.nodes[i]
        cid = self.index.membership.get(i)
        return dict(id=i, title=q['title'], quest_side=self.side(i), chain_id=cid,
                    minimum=q['min_level'] if q['min_level'] and q['min_level'] > 0 else None,
                    recommended=q['level'] if q['level'] and q['level'] > 0 else None,
                    progress=self.player.state(i) if self.player else None,
                    length=self.index.chains[cid]['length'] if cid else 1,
                    seasonal=i in self.world.seasonal_ids)

    def chain(self, cid, detail=False):
        c = self.index.chains[cid]
        first = c['starts'][0]['id'] if c['starts'] else cid
        sides = {self.side(start['id']) for start in c['starts']}
        result = dict(id=cid, quest_side=sides.pop() if len(sides) == 1 else None, title=self.world.nodes[first]['title'], length=c['length'],
                      starts=c['starts'], uncertain=c['uncertain'])
        if self.player:
            result.update(self.player.summary(c, self.index.parents))
        if detail:
            result.update(layers=[[self.quest(i) for i in layer] for layer in c['layers']],
                          unresolved=[self.quest(i) for i in c['unresolved']],
                          alternatives=c['alternatives'], required_groups=c['required_groups'])
        return result

    def links(self, edges):
        visible = []
        for edge in edges:
            a, b = edge['source'], edge['target']
            if a in self.hidden or b in self.hidden or a not in self.world.nodes or b not in self.world.nodes:
                continue
            if edge['kind'] == 'suggested' and (a, b, 'required') in self.world.edges:
                continue
            visible.append(dict(edge, source_title=self.world.nodes[a]['title'],
                                target_title=self.world.nodes[b]['title']))
        return visible

    def get(self):
        if self.selected is not None:
            i = self.selected
            if i in self.hidden or i not in (self.index.chains if self.chains else self.world.nodes):
                raise LookupError('No matching entry in this catalogue.')
            if self.chains:
                item = self.chain(i, True)
                edges = self.index.chains[i]['links']
            else:
                item = self.quest(i)
                edges = self.index.links_by_quest.get(i, ())
            return dict(faction=self.faction, history_available=self.player.known if self.player else None,
                        item=item, links=self.links(edges))

        matches = {}
        for i, q in self.world.nodes.items():
            if i in self.hidden or (self.class_id and q['class_mask'] != 1 << (self.class_id-1)):
                continue
            if self.search and self.search not in q['title'].casefold() and self.search != str(i):
                continue
            key = self.index.membership.get(i) if self.chains else i
            if key is not None:
                matches.setdefault(key, i)
        accepted = ('not_started', 'in_progress') if self.progress == 'incomplete' else (self.progress,)
        minimums = {}
        items = []
        for key, hit in matches.items():
            item = self.chain(key) if self.chains else self.quest(key)
            if self.ranges or self.sort == 'minimum':
                starts = item['starts'] if self.chains else [item]
                if self.ranges:
                    starts = [start for start in starts if all(
                        start[field] is not None and low <= start[field] <= high
                        for field, (low, high) in self.ranges.items())]
                    if not starts:
                        continue
                if self.sort == 'minimum':
                    minimums[key] = min((s['minimum'] for s in starts if s['minimum'] is not None),
                                        default=float('inf'))
            if self.progress != 'all' and item['progress'] not in accepted:
                continue
            if self.chains and self.search:
                item['match'] = self.quest(hit)
            items.append(item)
        def sort_key(item):
            if self.sort == 'minimum':
                rank = minimums[item['id']]
            elif self.sort == 'shortest':
                rank = item['length']
            elif self.sort == 'longest':
                rank = -item['length']
            else:
                rank = 0
            return rank, item['title'].casefold(), item['id']

        items.sort(key=sort_key)
        offset = PAGE_SIZE * self.page
        return dict(faction=self.faction, history_available=self.player.known if self.player else None, total=len(items), page=self.page, page_size=PAGE_SIZE,
                    items=items[offset:offset+PAGE_SIZE])


class Progress:
    """One authorised character, one read-only snapshot, never shared across requests."""

    def __init__(self, reader, name, world):
        selected = name_filter('c', [name])
        sql = f"""
SELECT JSON_ARRAY('character',c.guid,c.race,c.class) FROM acore_characters.characters c WHERE {selected};
SELECT JSON_ARRAY('status',s.quest,s.status) FROM acore_characters.characters c
 JOIN acore_characters.character_queststatus s ON s.guid=c.guid WHERE {selected};
SELECT JSON_ARRAY('reward',r.quest,r.active) FROM acore_characters.characters c
 JOIN acore_characters.character_queststatus_rewarded r ON r.guid=c.guid WHERE {selected};
"""
        self.world = world
        self.active = {}
        self.rewards = {}
        try:
            rows = reader(sql)
        except DatabaseError:
            rows = []
        characters = [row for row in rows if row[0] == 'character']
        self.known = len(characters) == 1 and len(characters[0]) == 4
        self.identity = characters[0][2:4] if self.known else None
        if self.identity:
            race, class_id = self.identity
            if not (1 <= race <= 11 and (1 << (race - 1)) & (ALLIANCE_RACES | HORDE_RACES)
                    and 1 <= class_id <= 32):
                self.known = False
                self.identity = None
        for row in rows:
            if row[0] == 'status':
                self.active[row[1]] = row[2]
            elif row[0] == 'reward':
                self.rewards[row[1]] = row[2]

    def state(self, i):
        q = self.world.nodes[i]
        if not self.known:
            return 'unknown'
        status = self.active.get(i, 0)
        if status in (1, 3, 5):
            return 'in_progress'
        if status:
            return 'unknown'
        if self.rewards.get(i) == 1:
            return 'completed'
        if i in self.rewards or i in self.world.seasonal_ids or q['special'] & 1 or q['flags'] & (4096 | 32768):
            return 'unknown'
        return 'not_started'

    def summary(self, chain, parents):
        ids = {i for layer in chain['layers'] for i in layer} | set(chain['unresolved'])
        states = {i:self.state(i) for i in ids}
        completed = {i for i,s in states.items() if s == 'completed'}
        alternatives = set()
        ambiguous = chain['uncertain']
        for choices in chain['alternatives']:
            # Repeatable, daily, weekly, and seasonal exclusions can reset. A single
            # saved hand-in does not establish a permanent choice for those groups.
            if any(i in self.world.seasonal_ids or self.world.nodes[i]['special'] & 1
                   or self.world.nodes[i]['flags'] & (4096 | 32768) for i in choices):
                ambiguous = True
                continue
            if completed.intersection(choices):
                alternatives.update(i for i in choices if states[i] == 'not_started')
        changed = True
        while changed:
            changed = False
            for i in ids - alternatives:
                if states[i] != 'not_started':
                    continue
                prereqs = parents.get(i)
                if prereqs and prereqs <= alternatives:
                    alternatives.add(i)
                    changed = True
        required = ids - alternatives
        if not self.known or ambiguous or any(states[i]=='unknown' for i in required):
            state = 'unknown'
        elif required == completed:
            state = 'completed'
        elif completed or 'in_progress' in states.values():
            state = 'in_progress'
        else:
            state = 'not_started'
        return dict(progress=state, completed=len(completed) if self.known else None,
                    untaken=sorted(alternatives))
