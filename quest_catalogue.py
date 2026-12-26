"""Read-only quest and chain resources. Only the world index is shared."""

from quest_log import parameters

PAGE_SIZE = 30
FILTERS = ('all', 'not_started', 'in_progress', 'completed', 'incomplete')
SORTS = ('title', 'shortest', 'longest')
PATHS = ('/api/quest-catalogue', '/api/quest-chains')


class Catalogue:
    def __init__(self, provider, path, params, allowed=()):
        if set(params) - {'q', 'class', 'page', 'sort', 'hide_seasonal', 'id'} or any(
                len(v) != 1 for v in params.values()):
            raise ValueError('Supply one value per catalogue parameter.')
        query = {k: v[0] for k, v in params.items()}
        self.chains = path == PATHS[1]
        self.page = int(query.get('page', 0))
        self.search = query.get('q', '').strip().casefold()
        self.class_id = int(query.get('class', 0))
        self.selected = int(query['id']) if 'id' in query else None
        parameters('all', search=self.search, page=self.page,
                   class_id=self.class_id, quest_id=self.selected)
        self.sort = query.get('sort', 'title')
        if self.sort not in SORTS or query.get('hide_seasonal', '0') not in ('0', '1'):
            raise ValueError('Invalid sort or seasonal option.')
        self.hide = query.get('hide_seasonal') == '1'
        self.world = provider.catalogue()
        self.index = self.world.discovery
        self.hidden = set()
        if self.hide:
            self.hidden.update(self.world.seasonal_ids)
            excluded = {self.index.membership.get(i) for i in self.hidden} - {None}
            self.hidden.update(i for i, cid in self.index.membership.items() if cid in excluded)

    def quest(self, i):
        q = self.world.nodes[i]
        cid = self.index.membership.get(i)
        return dict(id=i, title=q['title'], chain_id=cid,
                    length=self.index.chains[cid]['length'] if cid else 1,
                    seasonal=i in self.world.seasonal_ids)

    def chain(self, cid, detail=False):
        c = self.index.chains[cid]
        first = c['starts'][0]['id'] if c['starts'] else cid
        result = dict(id=cid, title=self.world.nodes[first]['title'], length=c['length'],
                      starts=c['starts'], uncertain=c['uncertain'])
        if detail:
            result.update(layers=[[self.quest(i) for i in layer] for layer in c['layers']],
                          unresolved=[self.quest(i) for i in c['unresolved']],
                          alternatives=c['alternatives'], required_groups=c['required_groups'])
        return result

    def links(self, edges):
        return [dict(edge, source_title=self.world.nodes[a]['title'],
                     target_title=self.world.nodes[b]['title'])
                for edge in edges
                for a, b in [(edge['source'], edge['target'])]
                if a in self.world.nodes and b in self.world.nodes
                and a not in self.hidden and b not in self.hidden]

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
            return dict(item=item, links=self.links(edges))

        matches = {}
        for i, q in self.world.nodes.items():
            if i in self.hidden or (self.class_id and q['class_mask'] != 1 << (self.class_id-1)):
                continue
            if self.search and self.search not in q['title'].casefold() and self.search != str(i):
                continue
            key = self.index.membership.get(i) if self.chains else i
            if key is not None:
                matches.setdefault(key, i)
        items = []
        for key, hit in matches.items():
            item = self.chain(key) if self.chains else self.quest(key)
            if self.chains and self.search:
                item['match'] = self.quest(hit)
            items.append(item)
        direction = {'title': 0, 'shortest': 1, 'longest': -1}[self.sort]
        items.sort(key=lambda x: (direction*x['length'], x['title'].casefold(), x['id']))
        offset = PAGE_SIZE * self.page
        return dict(total=len(items), page=self.page, page_size=PAGE_SIZE,
                    items=items[offset:offset+PAGE_SIZE])
