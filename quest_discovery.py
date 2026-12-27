"""Quest paths derived from one realm catalogue."""
from collections import defaultdict
from quest_log import ALLIANCE_RACES, HORDE_RACES


def _excluded_title(title):
    title = title.lstrip().casefold()
    return title.startswith(('<deprecated>', '<nyi>')) or '<unused>' in title or '<txt>' in title


def _common_group(nodes, ids):
    groups = {nodes[i]['exclusive'] for i in ids}
    return groups.pop() if len(groups) == 1 else 0


def _start(node):
    def level(key):
        value = node.get(key)
        return value if value and value > 0 else None

    return dict(id=node['id'], minimum=level('min_level'), recommended=level('level'))


def restricted_quests(world, race, class_id):
    """Exclude only permanent mismatches, including impossible prerequisite routes."""
    race_bit, class_bit = 1 << (race - 1), 1 << (class_id - 1) if class_id else None
    blocked = {i for i, q in world.nodes.items()
               if (q['race_mask'] and not q['race_mask'] & race_bit)
               or (class_bit and q['class_mask'] and not q['class_mask'] & class_bit)}

    # Within an ElseGroup all conditions must pass. Unknown checks leave a path open.
    team = 469 if race_bit & ALLIANCE_RACES else 67 if race_bit & HORDE_RACES else None
    for i, clauses in world.conditions.items():
        failed = set()
        for group, kind, target, value, _, _, negative, script in clauses:
            if target or script:
                continue
            if kind == 6 and team is not None:
                matches = team == value
            elif kind == 16 or (kind == 15 and class_bit):
                matches = bool(value & (class_bit if kind == 15 else race_bit))
            else:
                continue
            if matches == bool(negative):
                failed.add(group)
        if clauses and all(row[0] in failed for row in clauses):
            blocked.add(i)

    def impossible(previous):
        source = abs(previous)
        group = world.nodes.get(source, {}).get('exclusive', 0)
        if group < 0 and previous > 0:
            return any(member in blocked for member in world.groups[group])
        return source in blocked

    # Multiple inbound paths are alternatives. Never infer a gate from a suggested link.
    while True:
        added = {i for i, paths in world.prev.items()
                 if i not in blocked and paths and all(map(impossible, paths))}
        if not added:
            return blocked
        blocked.update(added)


class ChainIndex:
    """Partition confirmed paths, retaining cross-path evidence for navigation."""

    def __init__(self, catalogue, restricted=()):
        nodes = catalogue.nodes
        self.excluded = {i for i, q in nodes.items()
                         if _excluded_title(q['title'])}
        self.excluded.update(restricted)
        evidence = {edge: set(fields) for edge, fields in catalogue.edges.items()
                    if edge[0] not in self.excluded and edge[1] not in self.excluded}
        parents = defaultdict(set)
        children = defaultdict(set)
        uncertain = set()
        for a, b, kind in list(evidence):
            if kind != 'required':
                continue
            if a not in nodes or b not in nodes:
                uncertain.update((a, b))
                continue
            group = nodes[a]['exclusive']
            # A negative group requires all members even if only one is named.
            for source in catalogue.groups[group] if group < 0 else (a,):
                if source in self.excluded:
                    continue
                parents[b].add(source)
                children[source].add(b)
                evidence.setdefault((source, b, kind), {'ExclusiveGroup'})

        # Keep unrelated unlocks as links. A unique reward hand-off can
        # disambiguate a fork only when it also has prerequisite evidence.
        forward = defaultdict(set)
        backward = defaultdict(set)
        for a, targets in children.items():
            if len(targets) > 1 and not _common_group(nodes, targets):
                continuation = nodes[a]['reward_next']
                targets = {continuation} & targets
            for b in targets:
                if len(parents[b]) > 1 and not _common_group(nodes, parents[b]):
                    uncertain.add(b)
                    continue
                forward[a].add(b)
                backward[b].add(a)

        self.chains = {}
        self.membership = {}
        unseen = set(forward) | set(backward)
        for seed in sorted(unseen):
            if seed not in unseen:
                continue
            members = set()
            pending = [seed]
            while pending:
                current = pending.pop()
                if current not in unseen:
                    continue
                unseen.remove(current)
                members.add(current)
                pending.extend(forward[current] | backward[current])

            # Topological layers are unordered within a layer. Keep unresolved
            # cycle members visible without manufacturing a start or sequence.
            degree = {i: len(backward[i]) for i in members}
            roots = sorted(i for i in members if not degree[i])
            layer = roots
            layers = []
            while layer:
                layers.append(layer)
                following = []
                for i in layer:
                    for target in forward[i]:
                        degree[target] -= 1
                        if not degree[target]:
                            following.append(target)
                layer = sorted(following)
            unresolved = sorted(i for i in members if degree[i])
            chain_id = min(members)
            self.membership.update(dict.fromkeys(members, chain_id))
            self.chains[chain_id] = dict(
                id=chain_id, length=len(members), layers=layers,
                starts=[_start(nodes[i]) for i in roots], unresolved=unresolved,
                uncertain=bool(unresolved or members & uncertain),
                alternatives=[], required_groups=[], links=[])

        self.parents = {i: frozenset(backward[i]) for i in self.membership}

        for group, ids in sorted(catalogue.groups.items()):
            by_chain = defaultdict(list)
            for i in ids:
                if i in self.membership:
                    by_chain[self.membership[i]].append(i)
            for cid, subset in by_chain.items():
                if len(subset) > 1:
                    key = 'alternatives' if group > 0 else 'required_groups'
                    self.chains[cid][key].append(sorted(subset))

        self.links_by_quest = defaultdict(list)
        for (a, b, kind), fields in sorted(evidence.items()):
            source = self.membership.get(a)
            target = self.membership.get(b)
            link = dict(source=a, target=b, kind=kind, evidence=sorted(fields),
                        source_chain=source, target_chain=target)
            for i in {a, b}:
                self.links_by_quest[i].append(link)
            for cid in {source, target} - {None}:
                self.chains[cid]['links'].append(link)

    def for_quest(self, quest_id):
        return self.chains.get(self.membership.get(quest_id))
