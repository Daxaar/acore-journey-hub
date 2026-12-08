import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from capture_archive import CaptureArchive
from capture_recorder import Recorder
from combat_monitor import CombatMonitor


class CombatRecordingLifecycleTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.monitor = CombatMonitor(self.root)
        self.archive = CaptureArchive(self.root / 'captures.sqlite3')
        self.rec = Recorder(self.monitor, self.archive)
        self.clock = patch('capture_recorder.time.monotonic', side_effect=lambda: self.now)
        self.clock.start()
        self.addCleanup(self.clock.stop)
        self.now = 1000
        self.ms = 10000000
        self.wall = patch.object(self.monitor, '_now', side_effect=lambda: self.ms)
        self.wall.start()
        self.addCleanup(self.wall.stop)
        (self.root / 'online.json').write_text(json.dumps(dict(schema_major=1, utc_ms=self.ms,
            characters=[dict(guid=123, group='party')])))
        self.tab = 'a' * 32
        self.page = 'b' * 32

    def start(self, idle=30):
        result = self.rec.start(123, 'Dungeon', 'group', self.tab, idle)
        self.rec.presence(self.tab, self.page)
        return result['id']

    def advance(self, seconds):
        self.now += seconds
        self.ms += seconds * 1000

    def batch(self, seq=0, kind='health_sample', boot=1):
        events = [dict(seq=seq, utc_ms=self.ms, type=kind, amount=1, watch_guid=123)] if seq else []
        (self.root / 'latest.json').write_text(json.dumps(dict(schema_major=1, boot_ms=boot,
            dropped=0, watch_guid=123, sequence_before=0, events=events)))

    def test_hub_renews_without_browser_and_navigation_cancels_departure(self):
        key = self.start()
        self.rec.presence(self.tab, self.page, True)
        self.advance(5); self.batch(); self.rec._tick()
        new_page = 'c' * 32
        self.rec.presence(self.tab, new_page)
        self.rec.presence(self.tab, self.page, True)  # late old-page departure
        for _ in range(25):
            self.advance(5); self.batch(); self.rec._tick()
        self.assertEqual(self.rec.status()['id'], key)
        self.assertGreater(int((self.root / 'watch.txt').read_text().split()[1]), self.ms)
        self.assertIsNone(self.rec.presence('d'*32, new_page))

    def test_close_finishes_and_saves_reason(self):
        key = self.start()
        self.batch(1, 'damage_observed'); self.rec._tick()
        self.rec.presence(self.tab, self.page, True)
        for _ in range(6):
            self.advance(5); self.batch(); self.rec._tick()
        self.assertIsNone(self.rec.status())
        self.assertFalse((self.root / 'watch.txt').exists())
        self.assertEqual(self.archive.recording(key)['stop_reason'], 'Hub tab closed or left')
        self.assertEqual(len(self.archive.recording(key)['events']), 1)

    def test_idle_timeout_and_disabled(self):
        key = self.start(1)
        for _ in range(12):
            self.advance(5); self.batch(); self.rec._tick()
        self.assertEqual(self.archive.recording(key)['stop_reason'], 'Combat inactivity timeout')
        (self.root / 'online.json').write_text(json.dumps(dict(schema_major=1, utc_ms=self.ms,
            characters=[dict(guid=123, group='party')])))
        self.start(0)
        for _ in range(13):
            self.advance(5); self.batch(); self.rec._tick()
        self.assertIsNotNone(self.rec.status())

    def test_real_combat_resets_idle_but_samples_do_not(self):
        key=self.start(1)
        for _ in range(10):
            self.advance(5); self.batch(); self.rec._tick()
        self.batch(1,'damage_observed'); self.rec._tick()
        for _ in range(10):
            self.advance(5); self.batch(); self.rec._tick()
        self.assertIsNotNone(self.rec.status())
        self.rec.stop({'action':'stop'})
        self.assertEqual(self.archive.recording(key)['stop_reason'],'Stopped manually')

    def test_stale_world_and_expired_lease(self):
        key=self.start()
        for _ in range(12):
            self.advance(5); self.rec._tick()
        self.assertEqual(self.archive.recording(key)['stop_reason'],
                         'Worldserver telemetry unavailable or character/group left')
        self.assertTrue(self.archive.recording(key)['partial'])

    def test_missing_browser_presence_has_bounded_fallback(self):
        key=self.start(0)
        for _ in range(360):
            self.advance(5); self.batch(); self.rec._tick()
        self.assertEqual(self.archive.recording(key)['stop_reason'],'Browser presence lost')

    def test_expired_lease_stops_safely(self):
        key=self.start(0)
        self.advance(26)
        self.rec._tick()
        self.assertEqual(self.archive.recording(key)['stop_reason'],'Server watch lease expired')
        self.assertTrue(self.archive.recording(key)['partial'])

    def test_hub_restart_migrates_active_recording(self):
        key=self.start()
        reopened=CaptureArchive(self.archive.path)
        self.assertEqual(reopened.recording(key)['stop_reason'],'Hub restarted')
        self.assertTrue(reopened.recording(key)['partial'])


if __name__ == '__main__':
    unittest.main()
