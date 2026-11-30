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

    def start(self, guid, label):
        baseline = self.monitor.latest()
        events = baseline.get('events', ())
        sequence = events[-1]['seq'] if events else baseline.get('sequence_before', 0)
        with self.lock:
            if self.current:
                raise ValueError('A recording is already active.')
            key = uuid.uuid4().hex
            self.archive.begin_recording(key, label, time.time_ns() // 1_000_000)
            self.current = dict(id=key, guid=guid, boot=baseline.get('boot_ms'),
                                seq=sequence, dropped=baseline.get('dropped', 0), saw_watch=False)

    def stop(self, payload):
        with self.lock:
            self.monitor.control(payload)
            if self.current:
                time.sleep(.35)
                self._sample()
            info = self.current
            if info:
                self.archive.finish_recording(info['id'])
            self.current = None

    def run(self):
        while True:
            time.sleep(.10)
            with self.lock:
                if not self.current:
                    continue
                try:
                    self._sample()
                    if self.current and not self._lease_active():
                        self.archive.finish_recording(self.current['id'], partial=True)
                        self.current = None
                except (ValueError, OSError, RuntimeError):
                    logging.exception('Combat recorder could not read a batch')
                    time.sleep(.25)
                except sqlite3.Error:
                    logging.exception('Combat recorder could not persist a batch')
                    time.sleep(.50)

    def _lease_active(self):
        try:
            guid, expiry, _ = self.monitor._path('watch.txt').read_text().split()
            return int(guid) == self.current['guid'] and int(expiry) > time.time_ns() // 1_000_000
        except (FileNotFoundError, ValueError):
            return False

    def _sample(self):
        info = self.current
        batch = self.monitor.latest()
        if not batch:
            return
        boot = batch.get('boot_ms')
        if info['boot'] and info['boot'] != boot:
            self.archive.finish_recording(info['id'], partial=True)
            self.current = None
            return
        info['boot'] = boot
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
            self.archive.finish_recording(info['id'], partial=True)
            self.current = None
            logging.warning('Combat recording stopped to preserve disk headroom')
            return
        if delivered or partial:
            self.archive.append_recording(info['id'], delivered, partial)
        info['seq'] = expected
        info['dropped'] = dropped
