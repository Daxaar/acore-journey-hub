#!/usr/bin/env python3
"""Local, read-only quest dashboard. Python standard library; no database/network setup changes."""

import argparse
import sys
import ipaddress
import sqlite3
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
import secrets
import hmac
import os


import chronicles
import chronicles_management
import chronicles_sync
from combat_dashboard import CombatDashboard
from combat_admin import CombatAdminSessions

ROOT = Path(__file__).resolve().parent
CLASSES = {1: 'Warrior', 2: 'Paladin', 3: 'Hunter', 4: 'Rogue', 5: 'Priest', 6: 'Death Knight',
           7: 'Shaman', 8: 'Mage', 9: 'Warlock', 11: 'Druid'}
RACES = {1: 'Human', 2: 'Orc', 3: 'Dwarf', 4: 'Night Elf', 5: 'Undead', 6: 'Tauren', 7: 'Gnome',
         8: 'Troll', 10: 'Blood Elf', 11: 'Draenei'}
STATUSES = {1: 'ready', 3: 'active', 5: 'failed'}


from rested_xp import rested_view
from client_models import client_path
from client_map_tiles import ClientMapTiles
from combat_log import MAX_LOG, CombatLogStore, MAX_REQUEST as MAX_COMBAT_REQUEST
from server_identity import ServerIdentity
from mysql_access import DatabaseError, name_filter, snapshot_sql, read_database
from data_sources import MySQLSource, HttpQuestSource, SourceError
from sql_console import SqlConsole, QueryError
from settings import SettingsStore
from armory import ArmoryProvider
from gear_planner import GearPlanner,PlannerPreferences
from transaction_deletion import TransactionDeletion
from transaction_monitoring import TransactionMonitoring
from bot_monitor import BotMonitor, live_world_guilds
from mailbox_view import MailboxProvider
from guild_tax import get_guild_tax, current_guilds
from guild_tax_config import admin_key_matches, save_rates
from transactions import get_transactions, export_transactions, transaction_locations
from auctions import AuctionProvider
from forever_auctions import get_forever_auctions
from market_analytics import analytics as market_analytics
from market_coverage import coverage as market_coverage
from market_preview import get_market_preview, list_snapshots, download_snapshot
from hub_runtime import registered
from watch_notes import WatchNotes, MAX_NOTE_REQUEST, KEEP_IMAGE
from professions import SkillsProvider
import openapi_spec
from item_tooltips import ItemTooltipProvider
from training import TrainingProvider
from quest_log import QuestLogProvider
from quest_chain import QuestChainProvider
import quest_catalogue
from realm_capabilities import RealmCapabilities
from journal import JournalStore, JournalConflict, MAX_REQUEST
from observed_changes import ObservedChanges
from activity_history import ActivityHistory, EVENT_KINDS
from planning import LocationProvider, enrich_view, load_metadata
from client_models import ClientModels, APPEARANCE


def objectives(row):
    """Describe saved counters, without inventing completion for scripted or reputation requirements."""
    result = []

    def add(key, kind, label, required, current=None, note=None):
        result.append({'key': key, 'kind': kind, 'label': label, 'required': required,
                       'current': current, 'note': note})

    for i in range(1, 5):
        target, count = row.get(f'target{i}') or 0, row.get(f'target_count{i}') or 0
        if target and count:
            kind = 'interact' if target < 0 or (row.get('special_flags') or 0) & 32 else 'kill'
            label = row.get(f'objective_text{i}') or row.get(f'target_name{i}') or f'Target #{abs(target)}'
            add(f'target{i}', kind, label, count, row.get(f'mob{i}', 0))
    for i in range(1, 7):
        item, count = row.get(f'item_id{i}') or 0, row.get(f'item_count{i}') or 0
        if item and count:
            add(f'item{i}', 'item', row.get(f'item_name{i}') or f'Item #{item}', count, row.get(f'item{i}', 0))
    if (row.get('special_flags') or 0) & 2 or row.get('has_area_trigger'):
        add('exploration', 'exploration', row.get('area') or 'Exploration / scripted event', 1,
            int(bool(row.get('explored'))))
    if row.get('player_kills'):
        add('player_kills', 'pvp', 'Opposing players defeated', row['player_kills'], row.get('playercount', 0))
    if row.get('money_required'):
        add('money', 'money', 'Money required (copper)', row['money_required'], row.get('money', 0))
    if row.get('faction') and row.get('reputation_required'):
        add('reputation', 'reputation', f"Reputation with faction #{row['faction']}", row['reputation_required'],
            note='Reputation is not evaluated here; saved quest status determines readiness.')
    if row.get('time_allowed'):
        add('timer', 'timer', 'Timed quest', 1, note='Timer is not a last-save timestamp; see saved quest status.')
    if not result:
        add('script', 'event', 'Delivery, conversation or scripted completion', 1,
            note='No numeric objective is recorded; see saved quest status.')
    return result


def build_view(rows, names):
    found = {r['name'].casefold(): r for r in rows if r['kind'] == 'character'}
    characters = []
    for name in names:
        c = found.get(name.casefold())
        if not c:
            characters.append({'name': name, 'found': False, 'active': 0, 'ready': 0, 'behind': 0})
            continue
        characters.append({'name': c['name'], 'guid': c['guid'], 'found': True,
                           'level': c['level'], 'xp': c['xp'], 'online': bool(c['online']),
                           'next_level_xp': c.get('next_level_xp'),
                           'rested': rested_view(c),
                           'class_id': c['class'], 'class_name': CLASSES.get(c['class'], 'Unknown'),
                           'race': RACES.get(c['race'], 'Unknown'), 'zone_id': c['zone'],
                           'quest_state_available': c.get('quest_state_available', True),
                           'active': 0, 'ready': 0, 'behind': 0})
    guids = {c['guid'] for c in characters if c['found']}
    grouped = {}
    rewarded = {(r['guid'], r['quest']) for r in rows if r['kind'] == 'rewarded' and r.get('active',1)}
    for row in rows:
        if row['kind'] != 'quest' or row['guid'] not in guids:
            continue
        definition = objectives(row)
        q = grouped.setdefault(row['id'], {
            'id': row['id'], 'title': row.get('title') or f"Quest #{row['id']}",
            'level': row.get('level'), 'description': row.get('description') or '',
            'template_found': bool(row.get('template_found')), 'objectives': [
                {k: obj[k] for k in ['key', 'kind', 'label', 'required', 'note']} for obj in definition],
            'by_guid': {}})
        q['by_guid'][row['guid']] = {
            'status': STATUSES[row['status']], 'counts': {obj['key']: obj['current'] for obj in definition},
            'behind': False, 'behind_objectives': []}
    quests = []
    for q in grouped.values():
        active = q.pop('by_guid')
        q['participants'] = len(active)
        q['shared'] = len(active) >= 2
        q['ready_count'] = sum(p['status'] == 'ready' for p in active.values())
        for obj in q['objectives']:
            # Cap comparison at the required count, so surplus items/money do not mark anyone behind.
            values = [min(p['counts'][obj['key']], obj['required']) for p in active.values()
                      if p['counts'][obj['key']] is not None and p['status'] != 'failed']
            leader = max(values, default=0)
            for p in active.values():
                current = p['counts'][obj['key']]
                if q['shared'] and p['status'] == 'active' and current is not None and current < leader:
                    p['behind_objectives'].append(obj['key'])
        q['progress'] = []
        for c in characters:
            p = active.get(c.get('guid'))
            if p:
                p['behind'] = bool(p['behind_objectives']) or (
                    q['shared'] and q['ready_count'] > 0 and p['status'] == 'active')
                c['active'] += 1
                c['ready'] += int(p['status'] == 'ready')
                c['behind'] += int(p['behind'])
            else:
                status = 'rewarded' if (c.get('guid'), q['id']) in rewarded else 'missing'
                if c.get('found') and not c.get('quest_state_available', True):
                    status = 'unavailable'
                p = {'status': status, 'counts': {}, 'behind': False, 'behind_objectives': []}
            q['progress'].append(p)
        q['attention'] = any(p['behind'] for p in q['progress'])
        quests.append(q)
    quests.sort(key=lambda q: (not q['attention'], not q['shared'], q['title'].casefold()))
    return {'characters': characters, 'quests': quests,
            'summary': {'characters': len(guids), 'active': sum(c['active'] for c in characters),
                        'shared': sum(q['shared'] for q in quests),
                        'ready': sum(c['ready'] for c in characters),
                        'behind': sum(c['behind'] for c in characters)}}


from groups import Groups


class SnapshotCache:
    """Share one bounded database read across tabs; keep the last successful snapshot on failure."""

    def __init__(self, bots=(), reader=read_database, source=None, watch_file=None, groups_file=None, history_file=None, locations=None, notes_file=None):
        self.bots = tuple(bots)
        self.groups = Groups(groups_file)
        self.notes = WatchNotes(notes_file)
        self.source = source or MySQLSource(reader)
        self.history = ActivityHistory(history_file)
        self.locations = locations
        self.planning_metadata = load_metadata()
        self.watch_file = watch_file
        self.lock = threading.Lock()
        self.data = None
        self.error = None
        self.attempted = float('-inf')
        self.changes = ObservedChanges()

    def update_bots(self, names):
        if not isinstance(names, list) or len(names) > 32:
            raise ValueError('Choose up to 32 character names.')
        normalized = []
        for name in names:
            if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z]{2,12}', name.strip()):
                raise ValueError('Each name must contain 2–12 letters.')
            name = name.strip().capitalize()
            if name not in normalized:
                normalized.append(name)
        with self.lock:
            if self.watch_file:
                temporary = self.watch_file.with_suffix('.tmp')
                temporary.write_text(json.dumps(normalized) + '\n')
                temporary.chmod(0o600)
                temporary.replace(self.watch_file)
            self.changes = ObservedChanges()
            self.bots = tuple(normalized)
            self.data = None
            self.error = None
            self.attempted = float('-inf')
        return normalized

    def update_groups(self, payload):
        with self.lock:
            result = self.groups.update(payload)
            self.changes = ObservedChanges()
            self.data = None
            self.error = None
            self.attempted = float('-inf')
            return result

    def activity(self, view='party', character='', kind='', offset=0):
        if view not in ('party','bots') or kind not in ('',*EVENT_KINDS) or not 0<=offset<=5000:
            raise ValueError('Choose a valid activity filter or page.')
        with self.lock:
            if not self.data:return {'events':[],'total':0,'warning':'Refresh the quest snapshot to establish this group.'}
            chars=self.data['views'][view]['characters']
            if character:
                name_filter('c',[character]);chars=[c for c in chars if c['name'].lower()==character.lower()]
                if not chars:raise ValueError('Choose a character in the displayed group.')
            return self.history.get([c['guid'] for c in chars if c.get('found')],self.data['source']['id'],offset=offset,kind=kind)

    def get(self):
        with self.lock:
            if time.monotonic() - self.attempted >= 2:
                self.attempted = time.monotonic()
                try:
                    group = self.groups.selected()
                    members = group['members'] if group else []
                    names = tuple(dict.fromkeys((*members, *self.bots)))
                    observation = self.source.fetch(names)
                    self.data = {'last_success': datetime.now(timezone.utc).isoformat(),
                                 'observed_at': observation.observed_at, 'source': observation.source,
                                 'save_interval_seconds': observation.source['save_interval_seconds'],
                                 'save_timestamp_available': False,
                                 'groups': self.groups.data,
                                 'views': {'party': build_view(observation.rows, members),
                                           'bots': build_view(observation.rows, self.bots)}}
                    self.data['changes'] = {key: self.changes.observe(key, value, self.data['last_success'])
                                            for key, value in self.data['views'].items()}
                    ids = [q['id'] for view in self.data['views'].values() for q in view['quests']]
                    geo = self.locations.get(ids) if self.locations and ids else {'locations':{},'warning':None}
                    self.history.observe(observation.rows, observation.source['id'], self.data['last_success'])
                    for view in self.data['views'].values():
                        enrich_view(view, observation.rows, geo, self.planning_metadata)
                        view['activity'] = self.history.get([c['guid'] for c in view['characters'] if c.get('found')], observation.source['id'])
                    self.error = None
                except DatabaseError as exc:
                    self.error = str(exc)
            return {'ok': self.error is None, 'error': self.error, 'snapshot': self.data}


ASSETS = {'/': ('index.html', 'text/html; charset=utf-8'),
          '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
          '/style.css': ('style.css', 'text/css; charset=utf-8'),
          '/emblem.svg': ('emblem.svg', 'image/svg+xml'),
          '/wrath-citadel.svg': ('wrath-citadel.svg', 'image/svg+xml'),
          '/sql': ('sql.html', 'text/html; charset=utf-8'),
          '/sql.js': ('sql.js', 'text/javascript; charset=utf-8')}
ASSETS.update({'/settings': ('settings.html', 'text/html; charset=utf-8'),
               '/settings.js': ('settings.js', 'text/javascript; charset=utf-8'),
               '/appearance.js': ('appearance.js', 'text/javascript; charset=utf-8')})

ASSETS.update({
    '/gear-planner': ('gear-planner.html', 'text/html; charset=utf-8'),
    '/gear-planner.js': ('gear-planner.js', 'text/javascript; charset=utf-8'),
    '/gear-planner.css': ('gear-planner.css', 'text/css; charset=utf-8'),
    '/faction-alliance.png': ('faction-alliance.png', 'image/png'),
    '/faction-horde.png': ('faction-horde.png', 'image/png'),
    '/armory-embed': ('armory.html', 'text/html; charset=utf-8'),
    '/combat-dashboard': ('combat-dashboard.html', 'text/html; charset=utf-8'),
    '/combat-dashboard.css': ('combat-dashboard.css', 'text/css; charset=utf-8'),
    '/combat-dashboard.js': ('combat-dashboard.js', 'text/javascript; charset=utf-8'),
    '/live-world': ('live-world.html', 'text/html; charset=utf-8'),
    '/live-world.js': ('live-world.js', 'text/javascript; charset=utf-8'),
    '/live-world-map.js': ('live-world-map.js', 'text/javascript; charset=utf-8'),
    '/live-world-map.css': ('live-world-map.css', 'text/css; charset=utf-8'),
    '/live-world.css': ('live-world.css', 'text/css; charset=utf-8'),
    '/mailbox': ('mailbox.html', 'text/html; charset=utf-8'),
    '/mailbox.js': ('mailbox.js', 'text/javascript; charset=utf-8'),
    '/mailbox.css': ('mailbox.css', 'text/css; charset=utf-8'),
    '/chronicles': ('chronicles.html', 'text/html; charset=utf-8'),
    '/chronicles/compare': ('chronicles-compare.html', 'text/html; charset=utf-8'),
    '/chronicles-compare.js': ('chronicles-compare.js', 'text/javascript; charset=utf-8'),
    '/chronicles/manage': ('chronicles-manage.html', 'text/html; charset=utf-8'),
    '/chronicles-criteria.js': ('chronicles-criteria.js', 'text/javascript; charset=utf-8'),
    '/chronicles-recipe-picker.js': ('chronicles-recipe-picker.js', 'text/javascript; charset=utf-8'),
    '/chronicles-crafted-item-picker.js': ('chronicles-crafted-item-picker.js', 'text/javascript; charset=utf-8'),
    '/chronicles-manage.js': ('chronicles-manage.js', 'text/javascript; charset=utf-8'),
    '/chronicles.js': ('chronicles.js', 'text/javascript; charset=utf-8'),
    '/chronicles.css': ('chronicles.css', 'text/css; charset=utf-8'),
    '/recipe-list.js': ('recipe-list.js', 'text/javascript; charset=utf-8'),
    '/recipe-list.css': ('recipe-list.css', 'text/css; charset=utf-8'),
    '/api/docs': ('api-docs.html', 'text/html; charset=utf-8'),
    '/api-docs.js': ('api-docs.js', 'text/javascript; charset=utf-8'),
    '/api-docs.css': ('api-docs.css', 'text/css; charset=utf-8'),
    '/guild-tax': ('guild-tax.html', 'text/html; charset=utf-8'),
    '/guild-tax.js': ('guild-tax.js', 'text/javascript; charset=utf-8'),
    '/transactions': ('transactions.html', 'text/html; charset=utf-8'),
    '/transactions.js': ('transactions.js', 'text/javascript; charset=utf-8'),
    '/transactions.css': ('transactions.css', 'text/css; charset=utf-8'),
    '/market-preview': ('market-preview.html', 'text/html; charset=utf-8'),
    '/market-analytics.js': ('market-analytics.js', 'text/javascript; charset=utf-8'),
    '/market-preview.js': ('market-preview.js', 'text/javascript; charset=utf-8'),
    '/forever-auctions': ('forever-auctions.html', 'text/html; charset=utf-8'),
    '/auctions': ('auctions.html', 'text/html; charset=utf-8'),
    '/auctions.js': ('auctions.js', 'text/javascript; charset=utf-8'),
    '/auction-categories.js': ('auction-categories.js', 'text/javascript; charset=utf-8'),
    '/auctions.css': ('auctions.css', 'text/css; charset=utf-8'),
    '/auction-condensed.ttf': ('auction-condensed.ttf', 'font/ttf'),
    '/wrath-client.ttf': ('wrath-client.ttf', 'font/ttf'),
    '/journal': ('journal.html', 'text/html; charset=utf-8'),
    '/journal.js': ('journal.js', 'text/javascript; charset=utf-8'),
    '/journal.css': ('journal.css', 'text/css; charset=utf-8'),
    '/training': ('training.html', 'text/html; charset=utf-8'),
    '/training.js': ('training.js', 'text/javascript; charset=utf-8'),
    '/training.css': ('training.css', 'text/css; charset=utf-8'),
    '/combat-log': ('combat-log.html', 'text/html; charset=utf-8'),
    '/combat-log.js': ('combat-log.js', 'text/javascript; charset=utf-8'),
    '/combat-metrics.js': ('combat-metrics.js', 'text/javascript; charset=utf-8'),
    '/combat-log.css': ('combat-log.css', 'text/css; charset=utf-8'),
    '/professions': ('professions.html', 'text/html; charset=utf-8'),
    '/professions.js': ('professions.js', 'text/javascript; charset=utf-8'),
    '/professions.css': ('professions.css', 'text/css; charset=utf-8'),
    '/skills-ui.js': ('skills-ui.js', 'text/javascript; charset=utf-8'),
    '/quest-log': ('quest-log.html', 'text/html; charset=utf-8'),
    '/quest-log.js': ('quest-log.js', 'text/javascript; charset=utf-8'),
    '/quest-discovery.js': ('quest-discovery.js', 'text/javascript; charset=utf-8'),
    '/quest-chain.js': ('quest-chain.js', 'text/javascript; charset=utf-8'),
    '/quest-chain.css': ('quest-chain.css', 'text/css; charset=utf-8'),
    '/quest-log.css': ('quest-log.css', 'text/css; charset=utf-8'),
    '/quest-horde.svg': ('quest-horde.svg', 'image/svg+xml'),
    '/quest-alliance.svg': ('quest-alliance.svg', 'image/svg+xml'),
    '/inventory': ('inventory.html', 'text/html; charset=utf-8'),
    '/armory': ('armory.html', 'text/html; charset=utf-8'),
    '/client-model.js': ('client-model.js', 'text/javascript; charset=utf-8'),
    '/item-tooltip.js': ('item-tooltip.js', 'text/javascript; charset=utf-8'),
    '/wowhead.js': ('wowhead.js', 'text/javascript; charset=utf-8'),
    '/armory.js': ('armory.js', 'text/javascript; charset=utf-8'),
    '/armory.css': ('armory.css', 'text/css; charset=utf-8'),
    '/paperdoll.svg': ('paperdoll.svg', 'image/svg+xml'),
    '/item-placeholder.svg': ('item-placeholder.svg', 'image/svg+xml')})


def handler(cache, port, console=None, settings=None, allowed_hosts=(), journal=None, planner=None):
    settings = settings or (console.settings if console is not None else SettingsStore())
    console = console or SqlConsole(settings=settings)
    console.settings = settings
    planner = planner or GearPlanner(preferences=PlannerPreferences(ROOT/'gear-planner.json'))
    armory = ArmoryProvider()
    auctions = AuctionProvider()
    transaction_monitoring = TransactionMonitoring()
    transaction_deletion = TransactionDeletion(transaction_monitoring.path)
    live_folder = Path(transaction_monitoring.path).parent / 'chronicles-live'
    skills = SkillsProvider()
    item_tooltips = ItemTooltipProvider()
    mailboxes = MailboxProvider(icons=item_tooltips.icons)
    bot_monitor = BotMonitor(classes=CLASSES,races=RACES)
    training = TrainingProvider()
    quest_log = QuestLogProvider(objectives)
    quest_chain = QuestChainProvider()
    models = ClientModels()
    client_maps = ClientMapTiles()
    journal = journal or JournalStore()
    combat_logs = CombatLogStore()
    combat_dashboard = CombatDashboard(ROOT)
    capabilities = RealmCapabilities(ROOT, bot_monitor, transaction_monitoring, combat_dashboard)
    combat_dashboard_lock = threading.Lock()
    combat_admin = CombatAdminSessions(ROOT / 'combat-admin-sessions.sqlite3', port)
    identity = ServerIdentity()
    token = secrets.token_urlsafe(32)
    chronicle_realm = chronicles.realm_id()
    instance_catalogue = chronicles_management.InstanceCatalogueProvider()
    chronicle_reads = (chronicles.ReadTelemetry(chronicle_realm)
                       if chronicle_realm in (2, 3) and os.environ.get('JOURNEY_HUB_CHRONICLES_TELEMETRY', '1') != '0'
                       else None)
    class Handler(BaseHTTPRequestHandler):
        server_version = 'JourneyHub'

        def log_message(self, fmt, *args):
            # Paths/headers are untrusted; keep the local log small and credential-free.
            pass

        def send(self, status, content_type, body, cache_control='no-store', attachment=None, cookie=None):
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', cache_control)
            if cookie:
                self.send_header('Set-Cookie', cookie)
            if attachment:
                self.send_header('Content-Disposition', f'attachment; filename="{attachment}"')
            self.send_header('X-Content-Type-Options', 'nosniff')
            embedded_armory = urlsplit(getattr(self,'path','')).path == '/armory-embed'
            self.send_header('X-Frame-Options', 'SAMEORIGIN' if embedded_armory else 'DENY')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; "
                             "style-src 'self'; img-src 'self' blob:; connect-src 'self'; " +
                             ("frame-ancestors 'self'; " if embedded_armory else "frame-ancestors 'none'; ")+"base-uri 'none'; form-action 'none'")
            try:
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                # A browser can close a search/refresh request while the read-only query finishes.
                pass

        def allowed(self):
            allowed = {f'localhost:{port}', f'127.0.0.1:{port}', *(f'{h}:{port}' for h in allowed_hosts)}
            # Reject unexpected Host/Origin values to prevent browser access through DNS rebinding.
            if self.headers.get('Host', '') not in allowed:
                self.send(403, 'text/plain', b'Dashboard address not allowed')
                return False
            origin = self.headers.get('Origin')
            if origin and origin not in {f'http://{h}' for h in allowed}:
                self.send(403, 'text/plain', b'Cross-origin access denied')
                return False
            if self.headers.get('Sec-Fetch-Site') == 'cross-site':
                self.send(403, 'text/plain', b'Cross-site access denied')
                return False
            return True

        def json_response(self, status, payload, cookie=None):
            body = json.dumps(payload).encode('utf-8')
            self.send(status, 'application/json; charset=utf-8', body, cookie=cookie)
            metric = getattr(self, 'chronicle_read', None)
            if metric:
                endpoint, started = metric
                self.chronicle_read = None
                chronicle_reads.record(endpoint, status, len(body), started)

        def do_POST(self):
            if not self.allowed():
                return
            if not hmac.compare_digest(self.headers.get('X-Dashboard-Token', '').encode(), token.encode()):
                self.json_response(403, {'ok': False, 'error': 'Reload the dashboard before submitting.'})
                return
            try:
                path = urlsplit(self.path).path
                length = int(self.headers.get('Content-Length', '0'))
                limit = MAX_REQUEST if path == '/api/journal' else MAX_NOTE_REQUEST if path == '/api/watch-notes' else 20000
                if path == chronicles_sync.PATH:
                    limit = chronicles_sync.MAX_SYNC_BYTES
                if path == '/api/combat-logs':
                    limit = MAX_COMBAT_REQUEST
                if path == '/api/combat-dashboard/captures':
                    limit = 2 * 1024 * 1024
                if not 0 < length <= limit or self.headers.get_content_type() != 'application/json':
                    raise ValueError(f'Send a JSON request no larger than {limit} bytes.')
                self.connection.settimeout(10)
                payload = json.loads(self.rfile.read(length))
                if not isinstance(payload, dict):
                    raise ValueError('Expected a JSON object.')
                path = urlsplit(self.path).path
                if path.startswith('/api/combat-dashboard/'):
                    route = path.removeprefix('/api/combat-dashboard/')
                    cookie_token = combat_admin.cookie_token(self.headers.get('Cookie'))
                    with combat_dashboard_lock:
                        if route == 'unlock':
                            if set(payload) != {'key'}:
                                raise ValueError('Enter the Guild Tax management key.')
                            remembered = combat_admin.issue(payload.get('key'), cookie_token)
                            if not remembered:
                                self.json_response(403, {'error': 'Guild Tax management key was not accepted.'})
                                return
                            self.json_response(200, {'authorized': True}, cookie=combat_admin.cookie_header(remembered))
                            return
                        if route == 'lock':
                            if payload:
                                raise ValueError('Expected an empty lock request.')
                            combat_admin.revoke(cookie_token)
                            self.json_response(200, {'authorized': False}, cookie=combat_admin.cookie_header())
                            return
                        if (not self.combat_local() and not combat_admin.authorized(cookie_token)
                                and not admin_key_matches(self.headers.get('X-Combat-Admin-Key'))):
                            self.json_response(403, {'error': 'Unlock LAN administration with the Guild Tax management key.'})
                            return
                        result = combat_dashboard.write(route, payload)
                    self.json_response(200, result)
                elif path == chronicles_sync.PATH:
                    if chronicle_realm == 3:
                        signature = self.headers.get('X-Chronicles-Signature', '')
                        if not chronicles_sync.authentic(payload, signature):
                            self.json_response(403, {'error': 'Only A2 can sync achievements to A3.'})
                            return
                        self.json_response(200, chronicles_sync.incoming(payload, crafted_catalogue=skills.crafted_item_map()))
                    else:
                        self.json_response(200, chronicles_sync.outgoing(payload))
                elif path == '/api/chronicles/manage':
                    if chronicle_realm != 2:
                        self.json_response(403, {'error': 'Manage achievements on A2 and sync to A3.'})
                        return
                    with chronicles_sync.LOCK:
                        if payload.get('action') == 'apply':
                            self.json_response(200, chronicles_management.apply_live(payload, live_folder))
                            return
                        if payload.get('action') == 'cancel':
                            self.json_response(200, chronicles_management.cancel(payload))
                        else:
                            self.json_response(200, chronicles_management.submit(payload, crafted_catalogue=skills.crafted_item_map()))
                elif path == '/api/guild-tax/rate':
                    try:
                        count = save_rates(payload, current_guilds)
                    except PermissionError as exc:
                        self.json_response(403, {'ok': False, 'error': str(exc)})
                    else:
                        self.json_response(200, {'ok': True, 'count': count})
                elif path == '/api/journal':
                    if payload.get('action') == 'delete':
                        journal.delete(payload.get('id'),payload.get('revision'))
                        self.json_response(200, {'ok':True})
                    elif payload.get('action','save') == 'save':
                        self.json_response(200, {'ok':True,'entry':journal.save(payload)})
                    else:raise ValueError('Choose save or delete.')
                elif path == '/api/combat-logs':
                    if payload.get('action') == 'delete':
                        combat_logs.delete(int(str(payload.get('id', 0))))
                        self.json_response(200, {'ok': True})
                    elif payload.get('action') in ('exclude-character', 'name-window', 'copy-window'):
                        log_id = combat_logs.edit(int(str(payload.get('id', 0))), payload)
                        self.json_response(200, {'ok': True, 'id': log_id})
                    elif payload.get('action') == 'rename':
                        combat_logs.rename(int(str(payload.get('id', 0))), payload.get('title'))
                        self.json_response(200, {'ok': True})
                    elif payload.get('action') == 'import-client':
                        folder = models.get_config()['client_path']
                        if not folder:
                            raise ValueError('Set the WoW client folder in Settings, or choose a file to upload.')
                        root = client_path(folder).resolve()
                        log = root / 'Logs' / 'WoWCombatLog.txt'
                        if log.resolve() != log or not log.is_file():
                            raise ValueError('WoWCombatLog.txt was not found in the configured client Logs folder.')
                        with log.open('rb') as source:
                            data = source.read(MAX_LOG + 1)
                        if len(data) > MAX_LOG:
                            raise ValueError('The client combat log exceeds 4 MiB. Choose a shorter log.')
                        log_id = combat_logs.save(payload.get('title') or 'WoWCombatLog.txt',
                                                  data.decode('utf-8-sig', errors='replace'), payload.get('dungeon'))
                        self.json_response(200, {'ok': True, 'id': log_id})
                    elif payload.get('action') == 'save':
                        log_id = combat_logs.save(payload.get('title'), payload.get('body'), payload.get('dungeon'))
                        self.json_response(200, {'ok': True, 'id': log_id})
                    else:
                        raise ValueError('Choose upload, client import, rename or delete.')
                elif path == '/api/gear-planner/role':
                    if set(payload)!={'guid','role'}:raise ValueError('Provide a character GUID and role.')
                    with cache.lock:group=json.loads(json.dumps(cache.groups.selected()))
                    roles=planner.set_role(group,payload['guid'],payload['role'])
                    self.json_response(200,{'ok':True,'roles':roles})
                elif path == '/api/models/config':
                    self.json_response(200, {'ok': True, 'config': models.save(payload)})
                elif path == '/api/settings':
                    result = settings.save(payload)
                    self.json_response(200, {'ok': True, 'settings': result})
                elif path == '/api/live-world/warm-maps':
                    if payload:
                        raise ValueError('Map warmup expects an empty object.')
                    folder = models.get_config()['client_path']
                    queued = 0
                    if folder and settings.get().get('map_backgrounds'):
                        state = bot_monitor.get({})
                        zones = [(z['map_id'], z['zone_id']) for z in state['zones'][:8]]
                        queued = client_maps.warm(folder, zones, lambda:
                            settings.get().get('map_backgrounds') and models.get_config()['client_path'] == folder)
                    self.json_response(200, {'ok': True, 'queued': queued})
                elif path == '/api/live-world/control':
                    self.json_response(200,{'ok':True,'control':bot_monitor.update(payload)})
                elif path == '/api/transactions/remove-history':
                    action=payload.get('action')
                    if action=='preview' and set(payload)=={'action','guid'}:
                        result=transaction_deletion.preview(payload['guid'])
                    elif action=='confirm' and set(payload)=={'action','ticket'}:
                        result=transaction_deletion.confirm(payload['ticket'])
                    else:raise ValueError('Choose a character and confirm its history removal.')
                    self.json_response(200,{'ok':True,'removal':result})
                elif path == '/api/transactions/monitoring':
                    if set(payload)!={'guid','enabled'}:raise ValueError('Provide a character and monitoring switch.')
                    self.json_response(200,{'ok':True,'monitoring':transaction_monitoring.update(payload['guid'],payload['enabled'])})
                elif path == '/api/groups':
                    self.json_response(200, {'ok': True, 'groups': cache.update_groups(payload)})
                elif path == '/api/watch-notes':
                    if set(payload)-{'name','text','image'}:raise ValueError('Provide a character note and at most one image.')
                    self.json_response(200, {'ok':True, 'note':cache.notes.save(payload.get('name'),payload.get('text'),payload.get('image',KEEP_IMAGE))})
                elif path == '/api/watchlist':
                    names = cache.update_bots(payload.get('names'))
                    self.json_response(200, {'ok': True, 'names': names})
                elif path == '/api/sql/query':
                    result = console.run(payload.get('query'), payload.get('schema'))
                    self.json_response(200, {'ok': True, 'result': result})
                else:
                    self.json_response(404, {'ok': False, 'error': 'Not found'})
            except JournalConflict as exc:
                self.json_response(409, {'ok':False,'error':str(exc)})
            except LookupError as exc:
                self.json_response(404, {'ok':False,'error':str(exc)})
            except (ValueError, QueryError) as exc:
                self.json_response(400, {'ok': False, 'error': str(exc)})
            except DatabaseError as exc:
                self.json_response(503, {'ok':False,'error':str(exc)})
            except (OSError,sqlite3.Error):
                self.json_response(503, {'ok': False, 'error': 'Local dashboard storage is unavailable.'})

        def combat_local(self):
            return (self.client_address[0] in ('127.0.0.1', '::1')
                    and self.headers.get('Host') in (f'localhost:{port}', f'127.0.0.1:{port}'))

        def do_GET(self):
            if not self.allowed():
                return
            path = urlsplit(self.path).path
            if chronicle_reads:
                endpoint = chronicle_reads.endpoints.get(path)
                if endpoint:
                    self.chronicle_read = (endpoint, time.monotonic_ns())
            if path == '/api/openapi.json':
                host = self.headers.get('Host')
                server_url = f'http://{host}' if host else None
                self.json_response(200, openapi_spec.build_spec(server_url=server_url))
            elif path == '/api/capabilities':
                self.json_response(200,capabilities.get())
            elif path.startswith('/api/combat-dashboard/'):
                route = path.removeprefix('/api/combat-dashboard/')
                try:
                    result = combat_dashboard.read(route)
                    if route == 'status':
                        local = self.combat_local()
                        result = {**result, 'requires_key': not local,
                                  'authorized': local or combat_admin.authorized(combat_admin.cookie_token(self.headers.get('Cookie')))}
                    self.json_response(200, result)
                except LookupError as exc:
                    self.json_response(404, {'error': str(exc)})
                except (OSError, ValueError, sqlite3.Error):
                    self.json_response(503, {'error': 'Combat Dashboard data is unavailable.'})
            elif path.startswith('/watch-note-images/'):

                try:
                    mime,data=cache.notes.image(path.removeprefix('/watch-note-images/'))
                    self.send(200,mime,data)
                except LookupError as exc:self.json_response(404,{'ok':False,'error':str(exc)})
            elif path == '/api/combat-logs':
                try:
                    params = parse_qs(urlsplit(self.path).query)
                    if 'id' in params:
                        result = combat_logs.get(int(params['id'][0]))
                        names = sorted({
                            event[name] for event in result['events']
                            for name, guid in ((2, 7), (3, 8))
                            if re.fullmatch(r'0x0000[0-9a-f]+', event[guid], re.I)
                            and re.fullmatch(r'[^\W\d_]{2,12}', event[name])
                        })[:200]
                        result['classes'] = {}
                        if names:
                            literals = ','.join('0x' + name.encode('utf-8').hex() for name in names)
                            query = ('SELECT name,class FROM acore_characters.characters '
                                     f'WHERE deleteDate IS NULL AND name IN ({literals})')
                            try:
                                result['classes'] = dict(console.executor(query)['rows'])
                            except QueryError:
                                pass
                    else:
                        result = combat_logs.list()
                    self.json_response(200, {'ok': True, 'result': result})
                except ValueError as exc:
                    self.json_response(400, {'ok': False, 'error': str(exc)})
                except LookupError as exc:
                    self.json_response(404, {'ok': False, 'error': str(exc)})
                except (OSError, sqlite3.Error):
                    self.json_response(503, {'ok': False, 'error': 'Combat log storage is unavailable.'})
            elif path == '/api/journal' or path.startswith('/journal-images/'):
                try:
                    if path.startswith('/journal-images/'):
                        mime,data=journal.image(path.removeprefix('/journal-images/'))
                        self.send(200,mime,data)
                    else:
                        params=parse_qs(urlsplit(self.path).query,keep_blank_values=True)
                        if set(params)-{'id','q','category','order','page','character'} or any(len(v)!=1 for v in params.values()):
                            raise ValueError('Choose valid journal parameters.')
                        if 'id' in params:
                            if set(params)!={'id'}:raise ValueError('Provide one entry reference.')
                            self.json_response(200,{'ok':True,'entry':journal.get(params['id'][0])})
                        else:
                            result=journal.list(params.get('q',[''])[0],params.get('category',[''])[0],
                                                params.get('order',['newest'])[0],int(params.get('page',['0'])[0]),params.get('character',[''])[0])
                            self.json_response(200,{'ok':True,'result':result})
                except ValueError as exc:self.json_response(400,{'ok':False,'error':str(exc)})
                except LookupError as exc:self.json_response(404,{'ok':False,'error':str(exc)})
                except (OSError,sqlite3.Error):self.json_response(503,{'ok':False,'error':'Journal storage is unavailable.'})
            elif path == '/api/gear-planner':
                try:
                    params=parse_qs(urlsplit(self.path).query,keep_blank_values=True)
                    if set(params)-{'threshold'} or any(len(v)!=1 for v in params.values()):raise ValueError('Provide one planner threshold.')
                    with cache.lock:
                        group=json.loads(json.dumps(cache.groups.selected()))
                        known=tuple(dict.fromkeys([name for g in cache.groups.data['groups'] for name in g['members']]+list(cache.bots)))
                    result=planner.get(group,known,int(params.get('threshold',['5'])[0]))
                    self.json_response(200,{'ok':True,'result':result})
                except ValueError as exc:self.json_response(400,{'ok':False,'error':str(exc)})
                except DatabaseError as exc:self.json_response(503,{'ok':False,'error':str(exc)})
            elif path == '/api/models/config':
                self.json_response(200, {'ok': True, 'config': models.get_config()})
            elif path == '/api/model':
                try:
                    parameters = parse_qs(urlsplit(self.path).query)
                    if not set(APPEARANCE) <= set(parameters) or set(parameters)-set(APPEARANCE)-{'equipment','weapon_mode'} or any(len(v) != 1 for v in parameters.values()):
                        raise ValueError('Provide one saved appearance.')
                    appearance = {key: int(parameters[key][0]) for key in APPEARANCE}
                    equipment=parameters.get('equipment',['[]'])[0]
                    if len(equipment)>5000:raise ValueError('Equipped items too large')
                    equipment=json.loads(equipment)
                    self.json_response(200, models.get(appearance,equipment,parameters.get('weapon_mode',['melee'])[0]))
                except ValueError:
                    self.json_response(400, {'available': False, 'pending': False})
            elif path in quest_catalogue.PATHS:
                try:
                    params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                    with cache.lock:
                        allowed = {name for group in cache.groups.data['groups'] for name in group['members']}
                        allowed.update(cache.bots)
                    result = quest_catalogue.Catalogue(quest_chain, path, params, allowed).get()
                    self.json_response(200, result)
                except PermissionError as exc:
                    self.json_response(403, {'error': str(exc)})
                except ValueError as exc:
                    self.json_response(400, {'error': str(exc)})
                except LookupError as exc:
                    self.json_response(404, {'error': str(exc)})
                except DatabaseError as exc:
                    self.json_response(503, {'error': str(exc)})
            elif path == '/api/quest-chain':
                try:
                    params=parse_qs(urlsplit(self.path).query,keep_blank_values=True)
                    if 'id' not in params or set(params)-{'id','roster','name','refresh'} or any(len(v)!=1 for v in params.values()):
                        raise ValueError('Provide one quest ID and roster.')
                    roster=params.get('roster',['group'])[0]
                    if roster not in ('group','watch','character'):raise ValueError('Invalid roster.')
                    with cache.lock:
                        group=cache.groups.selected()
                        names=([params.get('name',[''])[0]] if roster=='character' else list(cache.bots)
                               if roster=='watch' else list(group['members']) if group else [])
                    result=quest_chain.get(int(params['id'][0]),names,params.get('refresh',['0'])[0]=='1')
                    self.json_response(200,{'ok':True,'result':result})
                except ValueError as exc:self.json_response(400,{'ok':False,'error':str(exc)})
                except LookupError as exc:self.json_response(404,{'ok':False,'error':str(exc)})
                except DatabaseError as exc:self.json_response(503,{'ok':False,'error':str(exc)})
            elif path == '/api/quest-party':
                try:
                    params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                    if 'id' not in params or set(params)-{'id','roster'} or any(len(v)!=1 for v in params.values()):
                        raise ValueError('Provide one quest ID and optional roster.')
                    roster=params.get('roster',['group'])[0]
                    if roster not in ('group','watch'):raise ValueError('Choose a group or Playerbot Watch roster.')
                    with cache.lock:
                        group = ({'id':'playerbot-watch','name':'Playerbot Watch','members':list(cache.bots)} if roster=='watch'
                                 else json.loads(json.dumps(cache.groups.selected())))
                    result = (quest_log.party_status(group,int(params['id'][0]),watch=True) if roster=='watch'
                              else quest_log.party_status(group,int(params['id'][0])))
                    self.json_response(200, {'ok':True, 'result':result})
                except ValueError as exc:
                    self.json_response(400, {'ok':False, 'error':str(exc)})
                except DatabaseError as exc:
                    self.json_response(503, {'ok':False, 'error':str(exc)})
            elif path in ('/api/quests', '/api/quest'):
                try:
                    params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                    allowed = {'mode','name','q','page','class'} if path == '/api/quests' else {'mode','name','id','class'}
                    if set(params)-allowed or any(len(v)!=1 for v in params.values()):
                        raise ValueError('Provide one value per quest parameter.')
                    result = quest_log.get(mode=params.get('mode',['active'])[0], name=params.get('name',[''])[0],
                        search=params.get('q',[''])[0], page=int(params.get('page',['0'])[0]),
                        quest_id=int(params.get('id',['0'])[0]) if path == '/api/quest' else None,
                        class_id=int(params.get('class',['0'])[0]))
                    self.json_response(200, {'ok':True, 'result':result})
                except ValueError as exc:
                    self.json_response(400, {'ok':False, 'error':str(exc)})
                except LookupError as exc:
                    self.json_response(404, {'ok':False, 'error':str(exc)})
                except DatabaseError as exc:
                    self.json_response(503, {'ok':False, 'error':str(exc)})
            elif path == '/api/training':
                try:
                    params=parse_qs(urlsplit(self.path).query,keep_blank_values=True)
                    if 'name' not in params or set(params)-{'name','q','level','mode'} or any(len(v)!=1 for v in params.values()):
                        raise ValueError('Provide one character name and one value per filter.')
                    result=training.get(params['name'][0],params.get('q',[''])[0],params.get('level',[''])[0],params.get('mode',['unlearned'])[0])
                    self.json_response(200,{'ok':True,'result':result})
                except ValueError as exc:self.json_response(400,{'ok':False,'error':str(exc)})
                except LookupError as exc:self.json_response(404,{'ok':False,'error':str(exc)})
                except DatabaseError as exc:self.json_response(503,{'ok':False,'error':str(exc)})
            elif path == '/api/item-tooltip':
                try:
                    params=parse_qs(urlsplit(self.path).query,keep_blank_values=True)
                    if set(params)!={'id'} or len(params['id'])!=1:raise ValueError('Provide one item ID.')
                    self.json_response(200,{'ok':True,'item':item_tooltips.get(int(params['id'][0]))})
                except ValueError as exc:self.json_response(400,{'ok':False,'error':str(exc)})
                except LookupError as exc:self.json_response(404,{'ok':False,'error':str(exc)})
                except DatabaseError as exc:self.json_response(503,{'ok':False,'error':str(exc)})
            elif path == '/api/professions/catalog':
                try:
                    params=parse_qs(urlsplit(self.path).query,keep_blank_values=True)
                    if params:
                        raise ValueError('This endpoint does not accept query parameters.')
                    self.json_response(200,skills.catalog(chronicles_available=bool(chronicle_realm)))
                except ValueError as exc:self.json_response(400,{'error':str(exc)})
                except DatabaseError as exc:self.json_response(503,{'error':str(exc)})
            elif path == '/api/professions/recipes':
                try:
                    params=parse_qs(urlsplit(self.path).query,keep_blank_values=True)
                    unknown=set(params)-{'skill','source','q','group','slot','quality'}
                    if unknown:
                        raise ValueError('Unknown query parameter(s): '+', '.join(sorted(unknown))+'.')
                    if 'skill' not in params or len(params['skill'])!=1 or not re.fullmatch(r'[0-9]{1,10}',params['skill'][0]):
                        raise ValueError('Provide a numeric profession skill ID.')
                    def opt_int(name):
                        vals=params.get(name)
                        if vals is None or vals==['']:return None
                        if len(vals)!=1 or not re.fullmatch(r'[0-9]{1,10}',vals[0]):
                            raise ValueError(f'Parameter "{name}" must be a non-negative integer.')
                        return int(vals[0])
                    def opt_str(name):
                        vals=params.get(name)
                        if vals is None or vals==['']:return None
                        if len(vals)!=1:raise ValueError(f'Provide at most one "{name}" parameter.')
                        return vals[0]
                    loader=chronicles_management.read_recipe_catalogue_entries if chronicle_realm else None
                    result=skills.recipes_catalogue(
                        int(params['skill'][0]),
                        source_code=opt_int('source'),
                        query=opt_str('q'),
                        group=opt_str('group'),
                        slot=opt_int('slot'),
                        quality=opt_int('quality'),
                        chronicles_loader=loader,
                    )
                    self.json_response(200,result)
                except ValueError as exc:self.json_response(400,{'error':str(exc)})
                except DatabaseError as exc:self.json_response(503,{'error':str(exc)})
            elif path == '/api/professions/crafted-items':
                try:
                    params=parse_qs(urlsplit(self.path).query,keep_blank_values=True)
                    unknown=set(params)-{'skill','q','group','quality'}
                    if unknown:
                        raise ValueError('Unknown query parameter(s): '+', '.join(sorted(unknown))+'.')
                    if 'skill' not in params or len(params['skill'])!=1 or not re.fullmatch(r'[0-9]{1,10}',params['skill'][0]):
                        raise ValueError('Provide a numeric crafting profession skill ID.')
                    def opt_int(name):
                        vals=params.get(name)
                        if vals is None or vals==['']:return None
                        if len(vals)!=1 or not re.fullmatch(r'[0-9]{1,10}',vals[0]):
                            raise ValueError(f'Parameter "{name}" must be a non-negative integer.')
                        return int(vals[0])
                    def opt_str(name):
                        vals=params.get(name)
                        if vals is None or vals==['']:return None
                        if len(vals)!=1:raise ValueError(f'Provide at most one "{name}" parameter.')
                        return vals[0]
                    result=skills.crafted_items(
                        int(params['skill'][0]),
                        query=opt_str('q'),
                        group=opt_str('group'),
                        quality=opt_int('quality'),
                    )
                    self.json_response(200,result)
                except ValueError as exc:self.json_response(400,{'error':str(exc)})
                except DatabaseError as exc:self.json_response(503,{'error':str(exc)})
            elif path in ('/api/skills','/api/professions'):
                try:
                    params=parse_qs(urlsplit(self.path).query,keep_blank_values=True)
                    allowed={'names'} if path=='/api/skills' else {'name','skill'}
                    if set(params)!=allowed or any(len(v)!=1 for v in params.values()):
                        raise ValueError('Provide one value per skill parameter.')
                    names=params['names'][0].split(',') if path=='/api/skills' else [params['name'][0]]
                    result=skills.get(names,int(params['skill'][0]) if path=='/api/professions' else None)
                    self.json_response(200,{'ok':True,'result':result})
                except ValueError as exc:self.json_response(400,{'ok':False,'error':str(exc)})
                except LookupError as exc:self.json_response(404,{'ok':False,'error':str(exc)})
                except DatabaseError as exc:self.json_response(503,{'ok':False,'error':str(exc)})
            elif re.fullmatch(r'/live-world-tiles/[0-9]{1,10}/[0-9]{1,10}/(?:index|(?:[1-9][0-9]{0,2})[.]png)', path):
                if not settings.get().get('map_backgrounds'):
                    self.send_error(404)
                    return
                _, _, map_id, zone_id, tile = path.split('/')
                entries = client_maps.get(models.get_config()['client_path'], int(map_id), int(zone_id))
                if not entries:
                    self.send_error(404)
                else:
                    base_tiles, overlays = entries
                    if tile == 'index':
                        self.json_response(200, {'tiles': len(base_tiles),
                                                 'overlays': [part[:4] for part in overlays]})
                        return
                    index = int(tile[:-4])-1
                    if index >= len(base_tiles) + len(overlays):
                        self.send_error(404)
                        return
                    body = base_tiles[index] if index < len(base_tiles) else overlays[index-len(base_tiles)][-1]
                    self.send(200, 'image/png', body, cache_control='private, max-age=300')
            elif re.fullmatch(r'/live-world-background/(?:continent-\d{1,10}|zone-\d{1,10}-\d{1,10})[.]webp', path):
                root = ROOT / 'assets' / 'map-backgrounds'
                image = root / path.rsplit('/', 1)[1]
                if not settings.get().get('map_backgrounds') or root.is_symlink() or image.is_symlink():
                    self.send_error(404)
                    return
                try:
                    with image.open('rb') as stream:
                        body = stream.read(8 * 1024 * 1024 + 1)
                except OSError:
                    self.send_error(404)
                    return
                if not (12 <= len(body) <= 8 * 1024 * 1024 and body.startswith(b'RIFF') and body[8:12] == b'WEBP'):
                    self.send_error(404)
                    return
                self.send(200, 'image/webp', body, cache_control='private, max-age=300')
            elif path == '/live-world-map-bounds.json':
                try:
                    body = (ROOT / 'assets' / 'live-world-maps.json').read_bytes()
                except OSError:
                    self.send_error(404)
                else:
                    self.send(200, 'application/json', body)
            elif path == '/api/live-world/guilds':
                try:
                    self.json_response(200, {'ok': True, 'guilds': live_world_guilds()})
                except DatabaseError:
                    self.json_response(503, {'ok': False, 'error': 'Guild names are unavailable.'})
            elif path == '/api/live-world':
                try:
                    params=parse_qs(urlsplit(self.path).query,keep_blank_values=True)
                    self.json_response(200,{'ok':True,'result':bot_monitor.get(params)})
                except ValueError as exc:self.json_response(400,{'ok':False,'error':str(exc)})
                except DatabaseError:self.json_response(503,{'ok':False,'error':'Guild membership is unavailable.'})
                except (OSError,KeyError,TypeError):self.json_response(503,{'ok':False,'error':'Live snapshot unavailable or invalid.'})
            elif path == '/api/chronicles/groups':
                try:
                    params = parse_qs(urlsplit(self.path).query, keep_blank_values=False)
                    unknown = set(params) - {'category'}
                    if unknown:
                        raise ValueError('Unknown query parameter: ' + ', '.join(sorted(unknown)) + '.')
                    category = params['category'][0].strip() if 'category' in params else None
                    self.json_response(200, chronicles_management.list_groups(category=category))
                except ValueError as exc:
                    self.json_response(400, {'error': str(exc)})
                except (DatabaseError, OSError):
                    self.json_response(503, {'error': 'Chronicles series catalogue is unavailable on this realm.'})
            elif path == '/api/chronicles/instances':
                try:
                    params = parse_qs(urlsplit(self.path).query, keep_blank_values=False)
                    unknown = set(params) - {'expansion', 'type', 'q'}
                    if unknown:
                        raise ValueError('Unknown query parameter: ' + ', '.join(sorted(unknown)) + '.')
                    exp = None
                    if 'expansion' in params:
                        raw_exp = params['expansion'][0].strip()
                        if not raw_exp.isdecimal():
                            raise ValueError('expansion must be 0 (Classic), 1 (TBC), or 2 (WotLK).')
                        exp = int(raw_exp)
                    itype = None
                    if 'type' in params:
                        raw_type = params['type'][0].strip().casefold()
                        if raw_type in ('1', 'dungeon'):
                            itype = 1
                        elif raw_type in ('2', 'raid'):
                            itype = 2
                        else:
                            raise ValueError('type must be dungeon (1) or raid (2).')
                    query = params['q'][0].strip() if 'q' in params else None
                    if query and len(query) > 100:
                        raise ValueError('q must be at most 100 characters.')
                    self.json_response(200, instance_catalogue.list_instances(
                        expansion=exp, instance_type=itype, query=query
                    ))
                except ValueError as exc:
                    self.json_response(400, {'error': str(exc)})
                except (DatabaseError, OSError):
                    self.json_response(503, {'error': 'Chronicles instance catalogue is unavailable on this realm.'})
            elif path == '/api/chronicles/instance-bosses':
                try:
                    params = parse_qs(urlsplit(self.path).query, keep_blank_values=False)
                    unknown = set(params) - {'map_id', 'difficulty', 'wing_id'}
                    if unknown:
                        raise ValueError('Unknown query parameter: ' + ', '.join(sorted(unknown)) + '.')
                    if 'map_id' not in params or 'difficulty' not in params:
                        raise ValueError('map_id and difficulty are required query parameters.')
                    raw_map = params['map_id'][0].strip()
                    raw_diff = params['difficulty'][0].strip()
                    raw_wing = params['wing_id'][0].strip() if 'wing_id' in params else '0'
                    if not raw_map.isdecimal() or not raw_diff.isdecimal() or not raw_wing.isdecimal():
                        raise ValueError('map_id, difficulty, and wing_id must be non-negative integers.')
                    self.json_response(200, instance_catalogue.list_bosses(
                        int(raw_map), int(raw_diff), int(raw_wing)
                    ))
                except ValueError as exc:
                    self.json_response(400, {'error': str(exc)})
                except LookupError as exc:
                    self.json_response(404, {'error': str(exc)})
                except (DatabaseError, OSError):
                    self.json_response(503, {'error': 'Chronicles instance boss catalogue is unavailable on this realm.'})
            elif path == '/api/chronicles/compare':
                try:
                    params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                    if set(params) != {'name'}:
                        raise ValueError('Choose characters to compare.')
                    self.json_response(200, chronicles.compare(params['name']))
                except ValueError as exc:
                    self.json_response(400, {'error': str(exc)})
                except (DatabaseError, OSError):
                    self.json_response(503, {'error': 'Chronicles comparison is unavailable on this realm.'})
            elif path == chronicles_sync.PATH:
                try:
                    if not chronicles_sync.destination():
                        self.json_response(404, {'error': 'Sync to A3 is disabled on this Hub.'})
                    else:
                        self.json_response(200, chronicles_sync.outgoing())
                except ValueError as exc:
                    self.json_response(409, {'error': str(exc)})
                except (DatabaseError, OSError):
                    self.json_response(503, {'error': 'The A3 catalogue is unavailable.'})
            elif path == '/api/chronicles/manage/progress':
                try:
                    params = parse_qs(urlsplit(self.path).query)
                    if set(params) != {'id'} or len(params['id']) != 1 or not params['id'][0].isdecimal():
                        raise ValueError('Choose a valid achievement.')
                    self.json_response(200, chronicles_management.check_progress(int(params['id'][0])))
                except ValueError as exc:
                    self.json_response(400, {'error': str(exc)})
                except LookupError as exc:
                    self.json_response(404, {'error': str(exc)})
                except (DatabaseError, OSError):
                    self.json_response(503, {'error': 'Chronicles progress check is unavailable on this realm.'})
            elif path == '/api/chronicles/manage':
                try:
                    data = chronicles_management.read_catalogue()
                    crafted_map = skills.crafted_item_map()
                    if crafted_map:
                        data['craftedCatalogue'] = {str(k): sorted(v) for k, v in crafted_map.items()}
                    data['canReceiveSync'] = chronicle_realm == 3 and data['canPublish'] and chronicles_sync.key_ready()
                    data['canPublish'] = chronicle_realm == 2 and data['canPublish']
                    data['canSync'] = bool(chronicles_sync.destination())
                    if data['canPublish']:
                        data['live'] = chronicles_management.live_status(live_folder)
                    self.json_response(200, data)
                except (DatabaseError, OSError):
                    self.json_response(503, {'error': 'Chronicles catalogue management is unavailable on this realm.'})
            elif path == '/api/chronicles':
                try:
                    params = parse_qs(urlsplit(self.path).query)
                    if set(params) != {'name'} or len(params['name']) != 1:
                        raise ValueError('Select a character.')
                    self.json_response(200, chronicles.board(params['name'][0]))
                except ValueError as exc:
                    self.json_response(400, {'error': str(exc)})
                except LookupError as exc:
                    self.json_response(404, {'error': str(exc)})
                except (DatabaseError, OSError):
                    self.json_response(503, {'error': 'Chronicles is unavailable on this realm.'})
            elif path == '/api/guild-tax':
                try:
                    params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                    self.json_response(200, {'ok': True, 'result': get_guild_tax(params)})
                except ValueError as exc:
                    self.json_response(400, {'ok': False, 'error': str(exc)})
                except DatabaseError:
                    self.json_response(503, {'ok': False, 'error': 'Guild tax ledger is unavailable.'})
            elif path == '/api/transactions/locations':
                try:self.json_response(200,{'ok':True,'locations':transaction_locations()})
                except DatabaseError as exc:self.json_response(503,{'ok':False,'error':str(exc)})
            elif path in ('/api/mailbox','/api/mailbox/characters'):
                try:
                    params=parse_qs(urlsplit(self.path).query,keep_blank_values=True)
                    if path.endswith('/characters'):
                        if set(params)-{'group','q'} or any(len(v)!=1 for v in params.values()):raise ValueError('Provide one mailbox filter value.')
                        names=None
                        if params.get('group',[''])[0]:
                            with cache.lock:
                                group=next((g for g in cache.groups.data['groups'] if g['id']==params['group'][0]),None)
                                if group is None:raise ValueError('Choose a valid group.')
                                names=list(group['members'])
                        self.json_response(200,{'ok':True,'characters':mailboxes.characters(names,params.get('q',[''])[0])})
                    else:
                        self.json_response(200,{'ok':True,'result':mailboxes.get(params)})
                except ValueError as exc:self.json_response(400,{'ok':False,'error':str(exc)})
                except DatabaseError as exc:self.json_response(503,{'ok':False,'error':str(exc)})
            elif path == '/api/transactions/remove-history':
                try:
                    params=parse_qs(urlsplit(self.path).query)
                    if set(params)!={'ticket'} or len(params['ticket'])!=1:raise ValueError('Provide one removal request.')
                    self.json_response(200,{'ok':True,'removal':transaction_deletion.status(params['ticket'][0])})
                except ValueError as exc:self.json_response(400,{'ok':False,'error':str(exc)})
                except OSError:self.json_response(503,{'ok':False,'error':'History removal status is unavailable.'})
            elif path == '/api/transactions/monitoring':
                try:
                    params=parse_qs(urlsplit(self.path).query,keep_blank_values=True)
                    if set(params)-{'q'} or any(len(v)!=1 for v in params.values()):raise ValueError('Provide one search value.')
                    with cache.lock:
                        names=sorted({name for group in cache.groups.data['groups'] for name in group['members']})
                    self.json_response(200,{'ok':True,'monitoring':transaction_monitoring.characters(names,params.get('q',[''])[0])})
                except ValueError as exc:self.json_response(400,{'ok':False,'error':str(exc)})
                except DatabaseError as exc:self.json_response(503,{'ok':False,'error':str(exc)})
                except OSError:self.json_response(503,{'ok':False,'error':'Monitoring settings are unavailable.'})
            elif path in ('/api/transactions','/api/transactions/export'):
                try:
                    params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                    names = None
                    if params.get('group', [''])[0]:
                        with cache.lock:
                            group = next((g for g in cache.groups.data['groups'] if g['id']==params['group'][0]), None)
                            if group is None:raise ValueError('Choose a valid group.')
                            names = list(group['members'])
                    if path.endswith('/export'):
                        with export_transactions(params,names,icons=item_tooltips.icons) as download:
                            size=download.seek(0,2)
                            download.seek(0)
                            self.send_response(200)
                            self.send_header('Content-Type','application/json; charset=utf-8')
                            self.send_header('Content-Disposition','attachment; filename="transactions.json"')
                            self.send_header('Content-Length',str(size))
                            self.send_header('Cache-Control','no-store')
                            self.send_header('X-Content-Type-Options','nosniff')
                            self.end_headers()
                            import shutil
                            try:shutil.copyfileobj(download,self.wfile)
                            except (BrokenPipeError,ConnectionResetError):pass
                    else:
                        self.json_response(200, {'ok':True, 'result':get_transactions(params,names,icons=item_tooltips.icons)})
                except ValueError as exc:self.json_response(400, {'ok':False,'error':str(exc)})
                except DatabaseError as exc:self.json_response(503, {'ok':False,'error':str(exc)})
            elif path == '/api/transactions/characters':
                try:
                    self.json_response(200,{'ok':True,'characters':transaction_monitoring.participants()})
                except DatabaseError as exc:self.json_response(503,{'ok':False,'error':str(exc)})
                except ValueError as exc:self.json_response(400,{'ok':False,'error':str(exc)})
                except OSError:self.json_response(503,{'ok':False,'error':'Monitoring settings are unavailable.'})
            elif path in ('/api/market-preview/snapshots', '/api/market-preview/download'):
                params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                try:
                    if path.endswith('/snapshots'):
                        if set(params) - {'before'} or any(len(values) != 1 for values in params.values()):
                            raise ValueError('Invalid snapshot cursor.')
                        result = list_snapshots(int(params.get('before', ['9223372036854775807'])[0]))
                        self.json_response(200, {'ok': True, 'result': result})
                    else:
                        if set(params) != {'stamp', 'format'} or any(len(values) != 1 for values in params.values()):
                            raise ValueError('Choose a snapshot and format.')
                        stamp = int(params['stamp'][0])
                        extension = params['format'][0]
                        if extension not in ('json','json.gz'):
                            raise ValueError('Choose JSON or compressed JSON.')
                        compressed = extension == 'json.gz'
                        body = download_snapshot(stamp, compressed)
                        mime = 'application/gzip' if compressed else 'application/json'
                        self.send(200, mime, body, attachment=f'eu-2-111-{stamp}.{extension}')
                except FileNotFoundError:
                    self.json_response(404, {'ok': False, 'error': 'Archived snapshot not found.'})
                except ValueError as exc:
                    self.json_response(400, {'ok': False, 'error': str(exc)})
                except (OSError, sqlite3.Error, EOFError):
                    self.json_response(503, {'ok': False, 'error': 'Market archive unavailable.'})
            elif path == '/api/market-preview/analytics':
                params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                try:
                    if set(params) - {'range'} or any(len(value)!=1 for value in params.values()):
                        raise ValueError('Choose one market range.')
                    self.json_response(200, {'ok': True, 'result': market_analytics(params.get('range',['24h'])[0])})
                except ValueError as exc:
                    self.json_response(400, {'ok': False, 'error': str(exc)})
                except (OSError, sqlite3.Error):
                    self.json_response(503, {'ok': False, 'error': 'Market history unavailable.'})
            elif path == '/api/market-preview/coverage':
                try:
                    self.json_response(200, {'ok': True, 'result': market_coverage()})
                except (DatabaseError, ValueError, OSError):
                    self.json_response(503, {'ok': False, 'error': 'Market coverage is unavailable.'})
            elif path == '/api/market-preview':
                params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                try:
                    if set(params) - {'q'} or any(len(value) != 1 for value in params.values()):
                        raise ValueError('Provide one search value.')
                    self.json_response(200, {'ok': True, 'result': get_market_preview(params.get('q', [''])[0].strip())})
                except ValueError as exc:
                    self.json_response(400, {'ok': False, 'error': str(exc)})
                except DatabaseError as exc:
                    self.json_response(503, {'ok': False, 'error': str(exc)})
            elif path in ('/api/forever-auctions', '/api/forever-auctions/item'):
                params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                try:
                    result = get_forever_auctions(params, detail=path.endswith('/item'))
                    self.json_response(200, {'ok': True, 'result': result})
                except ValueError as exc:
                    self.json_response(400, {'ok': False, 'error': str(exc)})
                except DatabaseError as exc:
                    self.json_response(503, {'ok': False, 'error': str(exc)})
            elif path in ('/api/auctions', '/api/auctions/item'):
                try:
                    params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                    result = auctions.get(params, detail=path.endswith('/item'))
                    self.json_response(200, {'ok':True, 'result':result})
                except ValueError as exc:self.json_response(400, {'ok':False, 'error':str(exc)})
                except DatabaseError as exc:self.json_response(503, {'ok':False, 'error':str(exc)})
            elif path == '/api/armory/space':
                try:
                    params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                    if set(params) != {'names'} or len(params['names']) != 1:
                        raise ValueError('Provide one list of character names.')
                    self.json_response(200, {'ok':True, 'space':armory.bag_space(params['names'][0].split(','))})
                except ValueError as exc:
                    self.json_response(400, {'ok':False, 'error':str(exc)})
                except DatabaseError as exc:
                    self.json_response(503, {'ok':False, 'error':str(exc)})
            elif path == '/api/armory':
                try:
                    name = parse_qs(urlsplit(self.path).query).get('name', [''])[0]
                    self.json_response(200, {'ok': True, 'inventory': armory.get(name)})
                except ValueError as exc:
                    self.json_response(400, {'ok': False, 'error': str(exc)})
                except LookupError as exc:
                    self.json_response(404, {'ok': False, 'error': str(exc)})
                except DatabaseError as exc:
                    self.json_response(503, {'ok': False, 'error': str(exc)})
            elif path.startswith('/icons/') and path.endswith('.jpg'):
                try:
                    self.send(200, 'image/jpeg', armory.icon(path[7:-4]))
                except LookupError:
                    self.send(404, 'text/plain', b'Icon unavailable')
            elif path == '/api/settings':
                self.json_response(200, {'ok': True, 'settings': settings.get()})
            elif path == '/api/server-identity':
                self.json_response(200, identity.get())
            elif path == '/api/session':
                self.json_response(200, {'token': token, 'bots': list(cache.bots), 'groups': cache.groups.data, 'notes':cache.notes.get(),'note_images':cache.notes.get_images()})
            elif path == '/api/sql/catalog':
                try:
                    self.json_response(200, {'ok': True, 'tables': console.catalog()})
                except QueryError as exc:
                    self.json_response(503, {'ok': False, 'error': str(exc)})
            elif path == '/api/characters':
                # Names only; no account/auth records. Search is escaped to a UTF-8 hex literal.
                parameters = parse_qs(urlsplit(self.path).query)
                term = parameters.get('q', [''])[0]
                if not re.fullmatch(r'[A-Za-z]{0,12}', term):
                    self.json_response(400, {'ok': False, 'error': 'Search with up to 12 letters.'})
                    return
                literal = '0x' + (term + '%').encode().hex()
                query = ('SELECT name,level,class,online FROM acore_characters.characters '
                         f'WHERE deleteDate IS NULL AND name LIKE {literal} ORDER BY name LIMIT 40')
                try:
                    self.json_response(200, {'ok': True, 'characters': console.executor(query)['rows']})
                except QueryError as exc:
                    self.json_response(503, {'ok': False, 'error': str(exc)})
            elif path == '/api/activity':
                try:
                    params=parse_qs(urlsplit(self.path).query,keep_blank_values=True)
                    if set(params)-{'view','character','kind','offset'} or any(len(v)!=1 for v in params.values()):
                        raise ValueError('Provide one value per activity filter.')
                    result=cache.activity(params.get('view',['party'])[0],params.get('character',[''])[0],
                        params.get('kind',[''])[0],int(params.get('offset',['0'])[0]))
                    self.json_response(200,{'ok':True,'activity':result})
                except ValueError as exc:self.json_response(400,{'ok':False,'error':str(exc)})
            elif path == '/api/snapshot':
                result = cache.get()
                body = json.dumps(result, ensure_ascii=False).encode('utf-8')
                self.send(200 if result['ok'] else 503, 'application/json; charset=utf-8', body)
            elif path in ASSETS:
                filename, mime = ASSETS[path]
                if path == '/chronicles/manage' and chronicle_realm != 2:
                    self.send(403, 'text/plain; charset=utf-8', b'Manage achievements on A2 and sync to A3.')
                    return
                body = (ROOT / 'static' / filename).read_bytes()
                if path == '/chronicles':
                    if chronicle_realm == 3:
                        label = (b'<small>A3 receives achievements from A2. To create or edit them, open '
                                 b'<strong>Manage achievements</strong> on A2 and select <strong>Sync to A3</strong>.</small>')
                    elif chronicle_realm == 2:
                        label = b'<a href="/chronicles/manage">Manage achievements</a>'
                    else:
                        label = b''
                    body = body.replace(b'<!-- catalogue-access -->', label)
                self.send(200, mime, body)
            else:
                self.send(404, 'text/plain', b'Not found')

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    try:
        network_file = ROOT / 'network.json'
        network = json.loads(network_file.read_text()) if network_file.exists() else {}
        if not isinstance(network,dict) or set(network)-{'listen','allowed_hosts'}:
            raise ValueError('Unknown network option')
        listen = str(ipaddress.IPv4Address(network.get('listen','127.0.0.1')))
        hosts = network.get('allowed_hosts',[])
        if not isinstance(hosts,list) or len(hosts)>16:
            raise ValueError('Invalid allowed hosts')
        hosts = [str(ipaddress.IPv4Address(h)) for h in hosts]
    except (OSError,ValueError,TypeError):
        parser.error('Cannot read network.json; provide an IPv4 listen address and allowed_hosts list.')
    parser.add_argument('--listen', default=listen, help='IPv4 listener; default from network.json or 127.0.0.1')
    parser.add_argument('--allow-host', action='append', default=hosts, help='Additional permitted IPv4 address in browser URLs')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--bots', default=None, help='Comma-separated Playerbot watch names; initially empty')
    parser.add_argument('--source', choices=['mysql', 'live'], default='mysql')
    parser.add_argument('--live-url', default='http://127.0.0.1:8767/v1/quests')
    parser.add_argument('--check', action='store_true', help='Read the live database once and print a safe summary')
    args = parser.parse_args()
    try:
        args.listen = str(ipaddress.IPv4Address(args.listen))
        args.allow_host = [str(ipaddress.IPv4Address(h)) for h in args.allow_host]
        if any(ipaddress.IPv4Address(h).is_unspecified for h in args.allow_host):
            raise ValueError('Use a concrete browser address')
    except ValueError:
        parser.error('Use IPv4 addresses for --listen and --allow-host; allowed hosts must be concrete addresses.')
    if not 1024 <= args.port <= 65535 or args.port in (3306, 3724, 3725, 8085, 8086):
        parser.error('Choose an unused dashboard port from 1024–65535, excluding database and game ports')
    watch_file = ROOT / 'watchlist.json'
    try:
        configured = json.loads(watch_file.read_text()) if watch_file.exists() else []
        bots = args.bots.split(',') if args.bots is not None else configured
        if not isinstance(bots, list):
            raise ValueError('Watch list must be a list of names')
    except (ValueError, OSError):
        parser.error('Cannot read watchlist.json; restore a valid list of character names.')
    bots = tuple(dict.fromkeys(n.strip() for n in bots if isinstance(n, str) and n.strip()))
    if len(bots) > 32:
        parser.error('Choose up to 32 Playerbot watch names')
    try:
        if bots:
            name_filter('c', bots)
    except ValueError as exc:
        parser.error(str(exc))
    try:
        source = HttpQuestSource(args.live_url) if args.source == 'live' else MySQLSource()
    except ValueError as exc:
        parser.error(str(exc))
    try:
        cache = SnapshotCache(bots, source=source, watch_file=watch_file, groups_file=ROOT / 'groups.json', history_file=ROOT / 'activity.sqlite3', locations=LocationProvider(), notes_file=ROOT / 'watch-notes.json')
    except (ValueError, OSError) as exc:
        parser.error('Cannot load dashboard configuration: ' + str(exc))
    if args.check:
        result = cache.get()
        if not result['ok']:
            parser.exit(1, result['error'] + '\n')
        for name, view in result['snapshot']['views'].items():
            print(name + ': ' + json.dumps(view['summary']))
        print('Quest source: ' + result['snapshot']['source']['label'] + '; server configuration unchanged.')
        return
    try:
        try:
            settings = SettingsStore(ROOT / 'settings.json')
        except (ValueError, OSError):
            parser.exit(1, 'Cannot read settings.json. Restore a valid settings file before starting.\n')
        with ThreadingHTTPServer((args.listen, args.port), handler(cache, args.port, settings=settings, allowed_hosts=args.allow_host, journal=JournalStore(ROOT/'journal.sqlite3'))) as server:
            print(f'AzerothCore Journey Hub → http://localhost:{args.port}', flush=True)
            for host in args.allow_host:
                print(f'Allowed address → http://{host}:{args.port}', flush=True)
            print(f'Listening on {args.listen} · read-only MySQL · Ctrl+C to stop', flush=True)
            try:
                with registered(ROOT,server,sys.argv[1:]):server.serve_forever()
            except KeyboardInterrupt:
                print('\nDashboard stopped. WoW server unaffected.', flush=True)
    except (OSError,sqlite3.Error):
        parser.exit(1, 'Cannot bind the dashboard address/port. Check for an existing dashboard or choose --listen/--port.\n')


if __name__ == '__main__':
    main()
