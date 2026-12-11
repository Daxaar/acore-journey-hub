"""Record the preview's bounded worldserver batches independently of rendering."""
import logging
import re
import sqlite3
import shutil
import threading
import time
import uuid


DUNGEON_INITIALS = {33: 'SFK', 34: 'Stocks', 36: 'DM', 43: 'WC', 47: 'RFK',
                    48: 'BFD', 90: 'Gnomer', 129: 'RFD', 189: 'SM', 230: 'BRD',
                    289: 'Scholo', 329: 'Strat'}


def default_capture_label(character, scope):
    name = character.get('name') or 'Unknown character'
    dungeon = character.get('dungeon')
    if isinstance(dungeon, dict):
        initials = DUNGEON_INITIALS.get(dungeon.get('map_id'))
        if not initials and isinstance(dungeon.get('name'), str):
            words = re.findall(r"[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*", dungeon['name'])
            initials = ''.join(word[0].upper() for word in words
                               if word.lower() not in ('the', 'of', 'and'))
        if initials:
            return f'{name} {initials}'[:160]
    return f"{name} · {'Party' if scope == 'group' else 'Solo'}"[:160]


class Recorder:
    def __init__(self, monitor, archive):
        self.monitor = monitor
        self.archive = archive
        self.lock = threading.Lock()
        self.current = None

    def start(self, guid, label, scope='character', tab=None, idle_minutes=30):
        with self.lock:
            if self.current:
                raise ValueError('A recording is already active.')
            key = uuid.uuid4().hex
            baseline, stamp = self.monitor.latest_sample()
            events = baseline.get('events', ())
            sequence = events[-1]['seq'] if events else baseline.get('sequence_before', 0)
            started = self.monitor._now()
            character = self.monitor.control(dict(action='start', guid=guid, scope=scope), recording_id=key)
            label = label or default_capture_label(character, scope)
            try:
                self.archive.begin_recording(key, label, started)
            except Exception:
                self.monitor.control({'action': 'stop'})
                raise
            self.current = dict(id=key, guid=guid, boot=baseline.get('boot_ms'),
                                seq=sequence, dropped=baseline.get('dropped'), saw_watch=False,
                                scope=scope, label=label, started=started, tab=tab,
                                idle_minutes=idle_minutes, last_combat=time.monotonic(),
                                presence=time.monotonic(), departure=None, page=None,
                                renewed=time.monotonic(), last_batch=time.monotonic(),
                                batch_stamp=stamp)
            return self.status_unlocked()

    def status_unlocked(self):
        info = self.current
        return ({key: info[key] for key in ('id', 'guid', 'scope', 'label', 'started', 'idle_minutes')}
                if info else None)

    def status(self):
        with self.lock:
            return self.status_unlocked()

    def presence(self, tab, page, departed=False):
        with self.lock:
            info = self.current
            if not info or info['tab'] != tab:
                return None
            now = time.monotonic()
            if departed:
                if info['page'] == page:
                    info['departure'] = now
            else:
                info['page'] = page
                info['presence'] = now
                info['departure'] = None
            return self.status_unlocked()

    def _finish(self, reason, partial=False):
        info = self.current
        if not info:
            return
        # Clear the watch even if archive finalization fails; gameplay takes priority.
        self.monitor.control({'action': 'stop'})
        self.archive.finish_recording(info['id'], partial=partial, reason=reason,
                                      ended=self.monitor._now())
        self.current = None
        logging.info('Combat recording ended: %s', reason)

    def stop(self, payload):
        with self.lock:
            if self.current:
                self.monitor.control({'action': 'stop'})
                time.sleep(.35)
                self._sample()
            self._finish('Stopped manually')
            if not self.current:
                self.monitor.control(payload)

    def run(self):
        while True:
            time.sleep(.10)
            with self.lock:
                if not self.current:
                    continue
                try:
                    self._tick()
                except (ValueError, OSError, RuntimeError, sqlite3.Error):
                    logging.exception('Combat recorder temporarily unavailable')
                    # A failed renewal expires naturally at the worldserver.
                    time.sleep(.25)

    def _tick(self):
        info = self.current
        now = time.monotonic()
        if info['departure'] is not None and now - info['departure'] >= 30:
            self._finish('Hub tab closed or left')
            return
        if now - info['presence'] >= 1800:
            self._finish('Browser presence lost')
            return
        if now - info['renewed'] >= 2:
            try:
                self.monitor.control(dict(action='renew', guid=info['guid'], scope=info['scope']),
                                     recording_id=info['id'])
            except ValueError:
                self._finish('Server watch lease expired', partial=True)
                return
            info['renewed'] = now
        try:
            self._sample()
        except (ValueError, OSError, RuntimeError, sqlite3.Error):
            if now - info['last_batch'] < 60:
                raise
        if self.current and now - info['last_batch'] >= 60:
            self._finish('Worldserver telemetry unavailable or character/group left', partial=True)
        elif self.current and info['idle_minutes'] and now - info['last_combat'] >= info['idle_minutes'] * 60:
            self._finish('Combat inactivity timeout')

    def _sample(self):
        info = self.current
        batch, stamp = self.monitor.latest_sample()
        boot = batch.get('boot_ms')
        if not boot or stamp == info['batch_stamp']:
            return
        if info['saw_watch'] and info['boot'] != boot:
            self._finish('Worldserver restarted', partial=True)
            return
        if batch.get('watch_guid') != info['guid']:
            return
        if info['boot'] != boot:
            # latest.json from a previous world process may survive until our watch starts.
            info['seq'] = batch.get('sequence_before', 0)
            info['dropped'] = batch.get('dropped')
        info['boot'] = boot
        info['saw_watch'] = True
        dropped = batch.get('dropped')
        drop_delta = (max(0, dropped - info['dropped'])
                      if dropped is not None and info['dropped'] is not None else None)
        delivered = [event for event in batch['events']
                     if event['seq'] > info['seq'] and event['watch_guid'] == info['guid']]
        missing = 0
        expected = info['seq']
        for event in delivered:
            if expected:
                missing += max(0, event['seq'] - expected - 1)
            expected = event['seq']
        delivered = [event for event in delivered if event['utc_ms'] >= info['started'] and (event['type'] != 'party_snapshot'
                         or event.get('recording_id') == info['id'])]
        if delivered and shutil.disk_usage(self.archive.path.parent).free < 2 * 1024**3:
            self._finish('Insufficient disk space', partial=True)
            return
        if any(event.get('type') in ('damage_observed', 'ability_damage', 'death')
               or (event.get('type') in ('effective_heal', 'ability_heal') and event.get('amount'))
               for event in delivered):
            info['last_combat'] = time.monotonic()
        partial = bool(drop_delta or missing)
        if delivered or partial:
            self.archive.append_recording(info['id'], delivered, partial, drop_delta,
                                          missing if info['seq'] else None)
        info['seq'] = expected
        info['dropped'] = dropped
        info['batch_stamp'] = stamp
        info['last_batch'] = time.monotonic()
