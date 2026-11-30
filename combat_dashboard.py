"""Realm-local integration for the optional mod-combat-monitor exporter."""
import json
import re
import sqlite3
import threading
from pathlib import Path

from capture_archive import CaptureArchive
from capture_recorder import Recorder
from combat_monitor import CombatMonitor


class CombatDashboard:
    def __init__(self, root):
        self.enabled = False
        self.error = 'Combat Dashboard is disabled.'
        self.indexes = {}
        self.index_lock = threading.Lock()
        config = root / 'combat-dashboard.json'
        if not config.is_file():
            return
        try:
            settings = json.loads(config.read_text(encoding='utf-8'))
            if not isinstance(settings, dict):
                raise ValueError
            if settings.get('enabled') is not True:
                return
            directory = Path(settings['directory'])
            if not directory.is_absolute() or not directory.is_dir():
                raise ValueError
            snapshot = settings.get('class_snapshot')
            self.class_snapshot = Path(snapshot) if snapshot else None
            if self.class_snapshot and not self.class_snapshot.is_absolute():
                raise ValueError
            self.metadata = root / 'combat-dashboard-assets'
            self.monitor = CombatMonitor(directory)
            self.archive = CaptureArchive(root / 'combat-dashboard.sqlite3')
            self.recorder = Recorder(self.monitor, self.archive)
        except (OSError, sqlite3.Error, TypeError, ValueError, KeyError):
            self.error = 'Combat Dashboard setup could not be loaded.'
            return
        self.enabled = True
        threading.Thread(target=self.recorder.run, daemon=True, name='combat-recorder').start()

    def index(self, path):
        with self.index_lock:
            try:
                stat = path.stat()
                stamp = (stat.st_ino, stat.st_mtime_ns)
                cached_stamp, data = self.indexes.get(path, (None, {}))
                if stamp != cached_stamp:
                    data = json.loads(path.read_text(encoding='utf-8'))
                    self.indexes[path] = (stamp, data)
                return data
            except FileNotFoundError:
                return {}

    def read(self, route):
        if route == 'status':
            return {'enabled': self.enabled, 'error': None if self.enabled else self.error}
        if not self.enabled:
            raise LookupError(self.error)
        if route == 'online':
            return self.monitor.online()
        if route == 'latest':
            return self.monitor.latest()
        if route in ('spells', 'spell-icons'):
            return self.index(self.metadata / ('spell-names.json' if route == 'spells' else 'spell-icons.json'))
        if route == 'encounters':
            return self.index(self.metadata / 'encounters.json') or []
        if route == 'classes':
            saved = self.index(self.metadata / 'character-classes.json')
            snapshot = self.index(self.class_snapshot) if self.class_snapshot else {}
            return {**saved, **{str(row['guid']): row['class'] for row in snapshot.get('characters', [])
                              if row.get('guid') and isinstance(row.get('class'), int)}}
        if route == 'captures':
            return {'captures': self.archive.list()}
        if route == 'recordings':
            return {'recordings': self.archive.recordings()}
        if re.fullmatch(r'captures/[a-f0-9]{64}', route):
            entry = self.archive.get(route.split('/')[1])
        elif re.fullmatch(r'recordings/[a-f0-9]{32}', route):
            entry = self.archive.recording(route.split('/')[1])
        else:
            raise LookupError('Unknown combat route.')
        if entry is None:
            raise LookupError('Capture not found.')
        return entry

    def write(self, route, payload):
        if not self.enabled:
            raise LookupError(self.error)
        if route == 'captures':
            return {'id': self.archive.save(payload)}
        if route == 'recordings':
            key = payload.get('id')
            if not isinstance(key, str) or not re.fullmatch(r'[a-f0-9]{32}', key):
                raise ValueError('Invalid recording ID.')
            self.archive.promote(key)
            return {'id': key}
        if route == 'merge-captures':
            keys = payload.get('ids')
            if not isinstance(keys, list) or not all(isinstance(key, str) and
                    re.fullmatch(r'(?:[a-f0-9]{32}|[a-f0-9]{64})', key) for key in keys):
                raise ValueError('Choose saved recordings to merge.')
            return {'id': self.archive.merge(keys, payload.get('label'))}
        if route == 'capture-management':
            key = payload.get('id')
            if not isinstance(key, str) or not re.fullmatch(r'(?:[a-f0-9]{32}|[a-f0-9]{64})', key):
                raise ValueError('Invalid capture ID.')
            self.archive.manage(key, payload.get('action'), payload.get('label'), recording=len(key)==32)
            return {'ok': True}
        if route != 'watch':
            raise LookupError('Unknown combat route.')
        action = payload.get('action')
        name = payload.pop('name', None)
        if action == 'start':
            if self.recorder.current:
                raise ValueError('A recording is already active.')
            if not isinstance(name, str) or not 0 < len(name.strip()) <= 160:
                raise ValueError('Invalid recording name.')
            self.monitor.control(payload)
            try:
                self.recorder.start(payload['guid'], name.strip())
            except (ValueError, OSError, sqlite3.Error):
                self.monitor.control({'action': 'stop'})
                raise
        elif action == 'stop':
            self.recorder.stop(payload)
        else:
            self.monitor.control(payload)
        return {'ok': True}
