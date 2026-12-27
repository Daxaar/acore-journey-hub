"""Review A2 catalogue differences and queue validated changes on A3."""
import hashlib
import hmac
import json
import os
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from chronicles import realm_id
from chronicles_management import (
    META_CATEGORIES, crafted_item_selector, instance_clear_selector, meta_selector, read_catalogue, recipe_selector, submit, validated,
)
from mysql_access import DatabaseError

PATH = '/api/chronicles/sync'
DISPLAY = ('title', 'objective', 'icon', 'minutes', 'display_order', 'group_id')
GROUP_FIELDS = ('category', 'title', 'subtitle', 'icon', 'series_mode', 'meta_definition_id', 'display_order')
RULE = ('kind', 'target', 'points')
LOCK = Lock()
MAX_SYNC_BYTES = 65_536


KEY_FILE = Path(__file__).with_name('chronicles-sync.key')


def signing_key():
    try:
        key = KEY_FILE.read_bytes().strip()
    except OSError:
        return None
    return key if len(key) >= 32 else None


def key_ready():
    return signing_key() is not None


def signature(payload):
    key = signing_key()
    if not key:
        raise ValueError('Chronicles sync signing key is unavailable.')
    return hmac.new(key, fingerprint(payload).encode('ascii'), 'sha256').hexdigest()


def authentic(payload, supplied):
    return bool(supplied and supplied.isascii() and key_ready()
                and hmac.compare_digest(signature(payload), supplied))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def destination():
    if realm_id() != 2:
        return ''
    url = os.environ.get('JOURNEY_HUB_CHRONICLES_SYNC_A3', '')
    if not url:
        config = Path(__file__).with_name('chronicles-sync-a3.url')
        if config.is_file():
            url = config.read_text(encoding='ascii').strip()
    parsed = urlsplit(url)
    if (parsed.scheme in ('http', 'https') and parsed.hostname
            and not parsed.username and not parsed.password and not parsed.path
            and not parsed.query and not parsed.fragment):
        return url
    return ''


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def catalogue_version(catalogue):
    return fingerprint([catalogue['realm'], catalogue['definitions'], catalogue.get('groups', []), catalogue['requests']])


def encode_batch(payload):
    data = json.dumps(payload).encode('utf-8')
    if len(data) > MAX_SYNC_BYTES:
        raise ValueError(f'Selected changes need {len(data):,} bytes. Select fewer changes to stay within '
                         f'the {MAX_SYNC_BYTES:,}-byte A3 sync limit.')
    return data


def remote(url, path, payload=None, token=None):
    headers = {'Origin': url}
    data = None
    if payload is not None:
        data = encode_batch(payload)
        headers['X-Chronicles-Signature'] = signature(payload)
        headers.update({'X-Dashboard-Token': token, 'Content-Type': 'application/json'})
    try:
        with build_opener(NoRedirect()).open(Request(url+path, data, headers), timeout=8) as response:
            return json.loads(response.read(2_000_000))
    except (OSError, ValueError) as exc:
        raise DatabaseError('A3 did not confirm the request. Refresh the sync list before trying again.') from exc


def group_plan(source, target):
    """Sync achievement_group definitions before achievement definitions.

    New groups that link to a Meta-Achievement not yet present on A3 are created
    with meta_definition_id=0 first, and a follow-up group_edit links the Meta
    once definitions in the same batch are created.
    """
    src_groups = sorted(source.get('groups', []), key=lambda g: g['id'])
    tgt_groups = {g['id']: g for g in target.get('groups', [])}
    tgt_defs = {d['id']: d for d in target.get('definitions', [])}
    next_gid = max(tgt_groups, default=0) + 1
    pre_actions, post_actions, details = [], [], []
    for grp in src_groups:
        gid = grp['id']
        prev = tgt_groups.get(gid)
        meta_id = int(grp.get('meta_definition_id') or 0)
        meta_ready = not meta_id or meta_id in tgt_defs
        base_payload = {
            'category': grp['category'],
            'title': grp['title'],
            'subtitle': grp.get('subtitle', ''),
            'icon': grp.get('icon', ''),
            'series_mode': grp.get('series_mode', 'set'),
            'meta_definition_id': meta_id if meta_ready else 0,
            'display_order': int(grp.get('display_order') or 0),
        }
        if prev is None:
            if gid != next_gid:
                raise ValueError(f'Series #{gid} ({grp["title"]}) cannot be synced because A3 would assign ID #{next_gid}.')
            next_gid += 1
            act = dict(action='group_create', **base_payload)
            validated(act)
            pre_actions.append(act)
            details.append(f"New series: {grp['title']}")
            if not meta_ready:
                link_act = dict(action='group_edit', group_id=gid, **{**base_payload, 'meta_definition_id': meta_id})
                validated(link_act)
                post_actions.append(link_act)
        else:
            non_meta_changed = any(prev.get(k) != grp.get(k) for k in GROUP_FIELDS if k != 'meta_definition_id')
            meta_changed = int(prev.get('meta_definition_id') or 0) != meta_id
            if non_meta_changed or (meta_changed and meta_ready):
                act = dict(action='group_edit', group_id=gid, **base_payload)
                validated(act)
                pre_actions.append(act)
                details.append(f"Updated series: {grp['title']}")
            if meta_changed and not meta_ready:
                link_act = dict(action='group_edit', group_id=gid, **{**base_payload, 'meta_definition_id': meta_id})
                validated(link_act)
                post_actions.append(link_act)
                if not non_meta_changed:
                    details.append(f"Link series meta: {grp['title']}")
    src_ids = {g['id'] for g in src_groups}
    for gid, prev in sorted(tgt_groups.items()):
        if gid not in src_ids:
            act = dict(action='group_delete', group_id=gid)
            validated(act)
            post_actions.append(act)
            details.append(f"Removed series: {prev['title']}")
    return pre_actions, post_actions, details


def plan(source, target):
    current = {row['id']: row for row in target['definitions']}
    projected_defs = dict(current)
    for row in source['definitions']:
        projected_defs.setdefault(row['id'], row)
    target_recipes = target.get('recipeCatalogue') if 'recipeCatalogue' in target else None
    target_crafted = target.get('craftedCatalogue') if 'craftedCatalogue' in target else None
    target_instances = target.get('instanceCatalogue') if 'instanceCatalogue' in target else None
    copies = {item['definition_id']: item['result'] for item in source['requests']
              if item['action'] == 'duplicate' and item['status'] == 'applied'}
    next_id = max(current, default=0) + 1
    changes = []
    for row in source['definitions']:
        id_ = row['id']
        previous = current.get(id_)
        display = {key: row.get(key, 0 if key == 'group_id' else '') for key in DISPLAY}
        actions, details = [], []
        error = ''
        if previous is None:
            if id_ != next_id:
                error = 'A3 would assign a different achievement ID.'
            else:
                next_id += 1
            details.append('New achievement')
            copied = copies.get(id_, '').removeprefix('Copied criterion from achievement ')
            origin = current.get(int(copied)) if copied.isdecimal() else None
            if (origin and (origin['kind'], origin['target']) == (row['kind'], row['target'])
                    and origin.get('event_filter', '') == row.get('event_filter', '')):
                actions.append(dict(action='duplicate', definition_id=origin['id'],
                                    expected_revision=origin['revision'], goal=row['goal'],
                                    points=row['points'], **display))
            else:
                actions.append(dict(action='create', goal=row['goal'], **display,
                                    **{key: row[key] for key in RULE}))
                if row.get('event_filter'):
                    actions[-1]['event_filter'] = row['event_filter']
        else:
            if row['title'] != previous['title']:
                details.append(f"Check ID {id_} matches the same achievement on both realms")
            rule_changed = (any(row[key] != previous[key] for key in RULE)
                            or row.get('event_filter', '') != previous.get('event_filter', ''))
            changed = [key for key in DISPLAY if key != 'display_order' and row.get(key, 0 if key == 'group_id' else '') != previous.get(key, 0 if key == 'group_id' else '')]
            if rule_changed:
                if 'has_progress' in previous and not previous['has_progress']:
                    if row['kind'] != previous['kind']:
                        details.append(f"Criterion: {previous['kind']} → {row['kind']}")
                    if row['target'] != previous['target']:
                        details.append(f"Target: {previous['target']} → {row['target']}")
                    if row['goal'] != previous['goal']:
                        details.append(f"Requirement: {previous['goal']} → {row['goal']}")
                    if row['points'] != previous['points']:
                        details.append(f"Points: {previous['points']} → {row['points']}")
                    if row.get('event_filter', '') != previous.get('event_filter', ''):
                        details.append('Filters updated')
                    details.extend(f"{key.replace('_', ' ').capitalize()}: {previous[key]} → {row[key]}"
                                   for key in changed)
                    full_action = dict(action='edit', definition_id=id_, expected_revision=previous['revision'],
                                       goal=row['goal'], **display, **{key: row[key] for key in RULE})
                    if row.get('event_filter'):
                        full_action['event_filter'] = row['event_filter']
                    actions.append(full_action)
                elif previous.get('has_progress'):
                    error = 'A3 has character progress for this ID, so its criterion or point value cannot be edited in place.'
                else:
                    error = 'A3 has a different criterion or point value for this ID.'
            else:
                if previous['goal'] != row['goal']:
                    details.append(f"Requirement: {previous['goal']} → {row['goal']}")
                    actions.append(dict(action='requirement', definition_id=id_, goal=row['goal'],
                                        expected_revision=previous['revision'], objective=row['objective']))
                if changed:
                    details.extend(f"{key.replace('_', ' ').capitalize()}: {previous[key]} → {row[key]}"
                                   for key in changed)
                    actions.append(dict(action='edit', definition_id=id_, **display))
        if row['retired'] and not previous:
            actions.append(dict(action='retire', definition_id=id_))
        elif previous and bool(row['retired']) != bool(previous['retired']):
            action = 'retire' if row['retired'] else 'restore'
            details.append('Archive' if row['retired'] else 'Restore')
            actions.append(dict(action=action, definition_id=id_))
        if actions or error:
            if not error:
                try:
                    for action in actions:
                        act_kind = action.get('kind')
                        if act_kind == 'recipe_collection':
                            validated(action, recipe_catalogue=target_recipes)
                        elif act_kind == 'crafted_item':
                            validated(action, crafted_catalogue=target_crafted)
                        elif act_kind == 'instance_clear':
                            validated(action, instance_catalogue=target_instances)
                        elif act_kind == 'meta':
                            validated(action, definitions_by_id=projected_defs)
                        else:
                            validated(action)
                            if (action['action'] in ('requirement', 'duplicate')
                                    and row['kind'] == 'recipe_collection' and target_recipes is not None):
                                recipe_selector({'event_filter': row.get('event_filter', '')},
                                                action['goal'], recipe_catalogue=target_recipes)
                            elif (action['action'] in ('requirement', 'duplicate')
                                    and row['kind'] == 'crafted_item' and target_crafted is not None):
                                crafted_item_selector({'event_filter': row.get('event_filter', '')},
                                                      action['goal'], crafted_catalogue=target_crafted)
                            elif (action['action'] in ('requirement', 'duplicate')
                                    and row['kind'] == 'instance_clear' and target_instances is not None):
                                instance_clear_selector({'event_filter': row.get('event_filter', '')},
                                                        action['goal'], instance_catalogue=target_instances)
                            elif (action['action'] in ('requirement', 'duplicate')
                                    and row['kind'] == 'meta'):
                                meta_selector({'event_filter': row.get('event_filter', '')},
                                              action['goal'], definitions_by_id=projected_defs,
                                              self_id=action.get('definition_id'))
                except ValueError as exc:
                    error = str(exc)
            changes.append(dict(id=id_, title=row['title'], details=details, actions=actions, error=error,
                                new=previous is None))
    return changes


def category(row):
    if row['retired']:
        return 'archived' if row.get('archived') else None
    kind = row['kind']
    if kind in ('recipe_collection', 'crafted_item'):
        return 'professions'
    if kind == 'instance_clear':
        return 'boss'
    if kind == 'meta':
        return META_CATEGORIES.get(row['target'], 'boss')
    if kind == 'character_state':
        return {2: 'economy', 5: 'professions', 6: 'pvp'}.get(row['target'], 'quest')
    if kind.startswith(('hunt_', 'pvp_')):
        return kind.split('_')[0]
    return kind if kind in ('visit', 'boss') else 'fish'


def category_slots(rows):
    slots = {r['id']: r['display_order'] or r['id'] * 100 for r in rows}
    before = sorted(slots, key=lambda i: (slots[i], i))
    positions = sorted(slots.values())
    if len(set(positions)) != len(positions):
        positions = [100 * (i + 1) for i in range(len(slots))]
    return before, positions


def project_orders(source):
    # The editor previews queued reorders. Use that same order for both
    # new definitions and existing A3 rows, without changing the A2 snapshot.
    pending = [r for r in reversed(source['requests']) if r['status'] == 'pending']
    rows = {r['id']: r.copy() for r in source['definitions']}
    projected = []
    other_pending = False
    for request in pending:
        if request['action'] != 'reorder':
            other_pending = True
            continue
        name = request['category']
        before, positions = category_slots(r for r in rows.values() if category(r) == name)
        try:
            if other_pending:
                raise ValueError
            _, new = request['ordering'].split(':')
            after = [int(i) for i in new.split(',')]
            action = dict(action='reorder', category=name, before=before, after=after)
            if validated(action)['ordering'] != request['ordering']:
                raise ValueError
        except ValueError:
            raise ValueError('A queued A2 order cannot be verified. Apply the A2 queue at startup and review again.') from None
        for id_, position in zip(after, positions):
            rows[id_]['display_order'] = position
        projected.append(request['id'])
    return dict(source, definitions=list(rows.values())), projected, other_pending


def order_plan(source, target):
    # Run before selected content, against the reviewed A3 category membership.
    desired = {r['id']: r['display_order'] for r in source['definitions']}
    groups = {}
    for row in target['definitions']:
        groups.setdefault(category(row), []).append(row)
    actions, count = [], 0
    for name, rows in groups.items():
        changed = [r for r in rows if desired.get(r['id'], r['display_order']) != r['display_order']]
        if not changed:
            continue
        count += len(changed)
        # Match reorderCatalogue's slot allocation, including ties. Only use
        # a permutation if it reproduces every stored A2 value exactly.
        if name and all(r['id'] in desired for r in rows):
            before, positions = category_slots(rows)
            after = sorted(before, key=lambda i: (desired[i] or i * 100, i))
            if before != after and positions == [desired[i] for i in after]:
                action = dict(action='reorder', category=name, before=before, after=after)
                if len(validated(action)['ordering']) <= 4096:
                    actions.append(action)
                    continue
        # New slots or explicit numeric positions cannot be expressed as a
        # permutation. Preserve A3 text even if an A2 edit is left unchecked.
        for row in changed:
            action = dict(action='edit', definition_id=row['id'],
                          **{k: row.get(k, 0 if k == 'group_id' else '') for k in DISPLAY})
            action['display_order'] = desired[row['id']]
            validated(action)
            actions.append(action)
    return actions, count


def review(url):
    source, projected, waiting = project_orders(read_catalogue())
    target = remote(url, '/api/chronicles/manage')
    if target.get('realm') != 3 or not target.get('canReceiveSync'):
        raise DatabaseError('A3 catalogue sync is unavailable.')
    pre_groups, post_groups, group_details = group_plan(source, target)
    changes = plan(source, target)
    orders, count = order_plan(source, target)
    pending = any(item['status'] == 'pending' for item in target['requests'])
    target_version = catalogue_version(target)
    # Match the JSON encoder used by remote(), including escaped non-ASCII text.
    for change in changes:
        change['actionBytes'] = len(json.dumps(change['actions']).encode()) - 2
    base_actions = pre_groups + orders + post_groups
    return {'changes': changes, 'pending': pending, 'target': target_version,
            'orders': orders, 'orderCount': count,
            'groupPreActions': pre_groups, 'groupPostActions': post_groups, 'groupDetails': group_details,
            'queuedOrders': len(projected), 'waitingForA2': waiting,
            'review': fingerprint([changes, orders, pre_groups, post_groups, projected, waiting]), 'maxBytes': MAX_SYNC_BYTES,
            'emptyBytes': len(json.dumps(dict(target=target_version, actions=base_actions)).encode())}


def outgoing(payload=None):
    url = destination()
    if not url:
        raise ValueError('Sync to A3 is disabled on this Hub.')
    with LOCK:
        result = review(url)
        if payload is None:
            return result
        ids = payload.get('ids')
        pre_groups = result.get('groupPreActions') or []
        post_groups = result.get('groupPostActions') or []
        if (not isinstance(ids, list)
                or any(type(id_) is not int for id_ in ids)
                or len(set(ids)) != len(ids) or payload.get('review') != result['review']
                or payload.get('target') != result['target'] or result['pending']):
            raise ValueError('Refresh the list and select changes when A3 has no pending requests.')
        selected_id_set = set(ids)
        applicable_post_groups = [
            act for act in post_groups
            if not (act.get('action') == 'group_edit' and act.get('meta_definition_id')
                    and act['meta_definition_id'] not in selected_id_set)
        ]
        if not ids and not result['orders'] and not pre_groups and not applicable_post_groups:
            raise ValueError('Refresh the list and select changes when A3 has no pending requests.')
        selected = [item for item in result['changes'] if item['id'] in ids]
        if len(selected) != len(ids) or any(item['error'] for item in selected):
            raise ValueError('Select changes that are ready to sync.')
        new_ids = [item['id'] for item in selected if item['new']]
        available = [item['id'] for item in result['changes'] if item['new']]
        if new_ids != available[:len(new_ids)]:
            raise ValueError('Select new achievements in ID order so A3 assigns matching IDs.')
        actions = (pre_groups + result['orders']
                   + [action for item in selected for action in item['actions']]
                   + applicable_post_groups)
        if len(actions) > 128:
            raise ValueError('Select fewer changes. A3 can queue 128 requests at a time.')
        batch = {'target': result['target'], 'actions': actions}
        encode_batch(batch)
        session = remote(url, '/api/session')
        return remote(url, PATH, batch, session['token'])


def incoming(payload, crafted_catalogue=None):
    if realm_id() != 3:
        raise ValueError('Only A3 accepts catalogue sync requests.')
    with LOCK:
        target = read_catalogue()
        if payload.get('target') != catalogue_version(target) or any(
                item['status'] == 'pending' for item in target['requests']):
            raise ValueError('The A3 catalogue changed. Refresh the A2 review.')
        actions = payload.get('actions')
        if not isinstance(actions, list) or not 1 <= len(actions) <= 128 or any(
                not isinstance(action, dict) for action in actions):
            raise ValueError('Send up to 128 catalogue requests.')
        target_defs = {row['id']: row for row in target['definitions']}
        target_groups = {row['id']: row for row in target.get('groups', [])}
        projected_defs = dict(target_defs)
        projected_groups = dict(target_groups)
        next_def_id = max(projected_defs, default=0) + 1
        next_grp_id = max(projected_groups, default=0) + 1
        target_recipes = target.get('recipeCatalogue') if 'recipeCatalogue' in target else None
        target_crafted = crafted_catalogue if crafted_catalogue is not None else (
            target.get('craftedCatalogue') if 'craftedCatalogue' in target else None
        )
        target_instances = target.get('instanceCatalogue') if 'instanceCatalogue' in target else None
        for action in actions:
            act_name = action.get('action')
            act_kind = action.get('kind')
            if act_name == 'group_create':
                validated(action, definitions_by_id=projected_defs, groups_by_id=projected_groups)
                projected_groups[next_grp_id] = {'id': next_grp_id}
                next_grp_id += 1
            elif act_name in ('group_edit', 'group_delete', 'group_reorder'):
                validated(action, definitions_by_id=projected_defs, groups_by_id=projected_groups)
                if act_name == 'group_delete':
                    projected_groups.pop(action.get('group_id'), None)
            elif act_kind == 'recipe_collection':
                validated(action, recipe_catalogue=target_recipes if target_recipes is not None else {},
                          groups_by_id=projected_groups)
            elif act_kind == 'crafted_item':
                validated(action, crafted_catalogue=target_crafted if target_crafted is not None else {},
                          groups_by_id=projected_groups)
            elif act_kind == 'instance_clear':
                validated(action, instance_catalogue=target_instances if target_instances is not None else {},
                          groups_by_id=projected_groups)
            elif act_kind == 'meta':
                validated(action, definitions_by_id=projected_defs, groups_by_id=projected_groups)
            elif act_name in ('requirement', 'duplicate'):
                ref = projected_defs.get(action.get('definition_id'))
                if ref and ref.get('kind') == 'recipe_collection':
                    validated(action, groups_by_id=projected_groups)
                    recipe_selector({'event_filter': ref.get('event_filter', '')},
                                    action['goal'],
                                    recipe_catalogue=target_recipes if target_recipes is not None else {})
                elif ref and ref.get('kind') == 'crafted_item':
                    validated(action, groups_by_id=projected_groups)
                    crafted_item_selector({'event_filter': ref.get('event_filter', '')},
                                          action['goal'],
                                          crafted_catalogue=target_crafted if target_crafted is not None else {})
                elif ref and ref.get('kind') == 'instance_clear':
                    validated(action, groups_by_id=projected_groups)
                    instance_clear_selector({'event_filter': ref.get('event_filter', '')},
                                            action['goal'],
                                            instance_catalogue=target_instances if target_instances is not None else {})
                elif ref and ref.get('kind') == 'meta':
                    validated(action, groups_by_id=projected_groups)
                    meta_selector({'event_filter': ref.get('event_filter', '')},
                                  action['goal'], definitions_by_id=projected_defs,
                                  self_id=action.get('definition_id'))
                else:
                    validated(action, groups_by_id=projected_groups)
            else:
                validated(action, groups_by_id=projected_groups)
            if act_name == 'create':
                projected_defs[next_def_id] = {'id': next_def_id, 'kind': act_kind}
                next_def_id += 1
            elif act_name == 'duplicate':
                ref = projected_defs.get(action.get('definition_id')) or {}
                projected_defs[next_def_id] = {'id': next_def_id, 'kind': ref.get('kind', '')}
                next_def_id += 1
        kwargs = {}
        if any(action.get('kind') == 'recipe_collection' for action in actions):
            kwargs['recipe_catalogue'] = target_recipes if target_recipes is not None else {}
        if any(action.get('kind') == 'crafted_item' for action in actions):
            kwargs['crafted_catalogue'] = target_crafted if target_crafted is not None else {}
        if any(action.get('kind') == 'instance_clear' for action in actions):
            kwargs['instance_catalogue'] = target_instances if target_instances is not None else {}
        return submit(actions, **kwargs)
