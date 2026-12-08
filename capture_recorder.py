"""Record the preview's bounded worldserver batches independently of rendering."""
import logging
import sqlite3
import shutil
import threading
import time
import uuid


class Recorder:
    def __init__(self, monitor, archive):
        self.monitor = monitor
        self.archive = archive
        self.lock = threading.Lock()
        self.current = None

    def start(self, guid, label, scope='character', tab=None, idle_minutes=30):
        baseline = self.monitor.latest()
        events = baseline.get('events', ())
        sequence = events[-1]['seq'] if events else baseline.get('sequence_before', 0)
        with self.lock:
            if self.current:
                raise ValueError('A recording is already active.')
            key = uuid.uuid4().hex
            started = self.monitor._now()
            self.monitor.control(dict(action='start', guid=guid, scope=scope))
            try:
                self.archive.begin_recording(key, label, started)
            except Exception:
                self.monitor.control({'action': 'stop'})
                raise
            self.current = dict(id=key, guid=guid, boot=baseline.get('boot_ms'),
                                seq=sequence, dropped=baseline.get('dropped', 0), saw_watch=False,
                                scope=scope, label=label, started=started, tab=tab,
                                idle_minutes=idle_minutes, last_combat=time.monotonic(),
                                presence=time.monotonic(), departure=None, page=None,
                                renewed=time.monotonic(), last_batch=time.monotonic(),
                                batch_stamp=None)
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
        self.archive.finish_recording(info['id'], partial=partial, reason=reason)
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
                self.monitor.control(dict(action='renew', guid=info['guid'], scope=info['scope']))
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
        batch = self.monitor.latest()
        if not batch:
            return
        boot = batch.get('boot_ms')
        if info['boot'] and info['boot'] != boot:
            self._finish('Worldserver restarted', partial=True)
            return
        info['boot'] = boot
        # The exporter replaces latest.json every 250 ms while actively watching,
        # even when no combat events occur.
        stamp = self.monitor._path('latest.json').stat().st_mtime_ns
        fresh = stamp != info['batch_stamp'] and batch.get('watch_guid') == info['guid']
        if batch.get('watch_guid') == info['guid']:
            info['saw_watch'] = True
        if not info['saw_watch']:
            return
        dropped = batch.get('dropped', 0)
        delivered = [event for event in batch['events']
                     if event['seq'] > info['seq'] and event['watch_guid'] == info['guid']]
        partial = dropped > info['dropped']
        expected = info['seq']
        for event in delivered:
            partial |= bool(expected and event['seq'] != expected + 1)
            expected = event['seq']
        if delivered and shutil.disk_usage(self.archive.path.parent).free < 2 * 1024**3:
            self._finish('Insufficient disk space', partial=True)
            return
        if any(event.get('type') in ('damage_observed', 'ability_damage', 'death')
               or (event.get('type') in ('effective_heal', 'ability_heal') and event.get('amount'))
               for event in delivered):
            info['last_combat'] = time.monotonic()
        if delivered or partial:
            self.archive.append_recording(info['id'], delivered, partial)
        info['seq'] = expected
        info['dropped'] = dropped
        if fresh:
            info['batch_stamp'] = stamp
            info['last_batch'] = time.monotonic()
