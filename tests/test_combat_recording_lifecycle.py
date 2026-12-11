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


    def test_stale_batch_before_start_does_not_count_as_restart(self):
        self.batch(900, boot=1)
        key = self.start(0)
        self.rec._tick()
        self.assertFalse(self.rec.current['saw_watch'])
        self.advance(1)
        self.batch(1, boot=2)
        self.rec._tick()
        self.assertEqual(self.rec.status()['id'], key)
        self.advance(1)
        self.batch(1, boot=3)
        self.rec._tick()
        result = self.archive.recording(key)
        self.assertEqual(result['stop_reason'], 'Worldserver restarted')
        self.assertTrue(result['partial'])
        self.assertEqual([event['seq'] for event in result['events']], [1])

    def test_automatic_capture_name_uses_dungeon_when_available(self):
        (self.root / 'online.json').write_text(json.dumps(dict(schema_major=1, utc_ms=self.ms,
            characters=[dict(guid=123, name='Pin', group='party',
                             dungeon=dict(map_id=47, name='Razorfen Kraul'))])))
        result = self.rec.start(123, '', 'group', self.tab)
        self.assertEqual(result['label'], 'Pin RFK')
        self.rec.stop({'action': 'stop'})
        result = self.rec.start(123, 'Custom title', 'group', self.tab)
        self.assertEqual(result['label'], 'Custom title')

    def test_party_snapshot_belongs_to_the_recording_lease(self):
        key = self.start(0)
        watch = self.root / 'watch.txt'
        self.assertEqual(watch.read_text().split()[3], key)
        self.advance(3)
        (self.root / 'latest.json').write_text(json.dumps(dict(
            schema_major=1, boot_ms=1, dropped=0, watch_guid=123, sequence_before=0,
            events=[dict(seq=seq, utc_ms=self.ms, type='party_snapshot', watch_guid=123,
                         recording_id=recording_id, party_snapshot=dict(control_type='altbot'))
                    for seq, recording_id in [(1, 'f' * 32), (2, key)]])))
        self.rec._tick()
        self.assertEqual(watch.read_text().split()[3], key)
        self.rec.stop({'action': 'stop'})
        result = self.archive.recording(key)
        self.assertEqual([event['recording_id'] for event in result['events']], [key])
        self.assertFalse(result['partial'])

    def test_merge_retains_provenance_and_missing_counts(self):
        first = 'a' * 32
        second = 'b' * 32
        sample = dict(seq=1, utc_ms=1100, type='health_sample', watch_guid=123,
                      party_sample=dict(mana=0, max_mana=100))
        self.archive.begin_recording(first, 'First', 1000)
        self.archive.append_recording(first, [sample], False, dropped=0)
        self.archive.finish_recording(first, reason='Stopped manually', ended=1200)
        self.archive.begin_recording(second, 'Second', 1050)
        self.archive.append_recording(second, [sample], True, missing=2)
        self.archive.finish_recording(second)
        legacy = self.archive.save(dict(label='Legacy', time=5000, partial=False,
                                        events=[dict(sample, utc_ms=5000, seq=2)]))
        merged = self.archive.recording(self.archive.merge([second, legacy, first], 'Merged'))
        self.assertEqual(merged['schema_version'], 2)
        self.assertEqual(len(merged['events']), 2)
        self.assertTrue(merged['partial'])
        self.assertIsNone(merged['ended_ms'])
        self.assertIsNone(merged['dropped_events'])
        self.assertEqual(merged['segments'][0]['dropped_events'], 0)
        self.assertEqual(merged['segments'][1]['sequence_missing_events'], 2)
        self.assertTrue(merged['segments'][1]['overlaps_prior'])
        self.assertEqual(merged['segments'][2]['gap_before_ms'], 3900)
        self.assertEqual(merged['events'][0]['party_sample']['mana'], 0)
        self.assertIn('party_sample', merged['telemetry_fields_observed']['health_sample'])


if __name__ == '__main__':
    unittest.main()
