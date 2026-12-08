"""Local, durable archive for completed Combat Dashboard captures."""
import hashlib
import json
import sqlite3
import uuid
from contextlib import closing


class CaptureArchive:
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS capture (
                id TEXT PRIMARY KEY, saved_at INTEGER NOT NULL, label TEXT NOT NULL,
                partial INTEGER NOT NULL, data TEXT NOT NULL
            )""")
            db.executescript("""CREATE TABLE IF NOT EXISTS recording (
                id TEXT PRIMARY KEY, started INTEGER NOT NULL, label TEXT NOT NULL,
                partial INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL DEFAULT 'active'
            );
            CREATE TABLE IF NOT EXISTS recording_event (
                recording_id TEXT NOT NULL, seq INTEGER NOT NULL, data TEXT NOT NULL,
                PRIMARY KEY (recording_id, seq)
            );
            """)
            if 'stop_reason' not in {row[1] for row in db.execute('PRAGMA table_info(recording)')}:
                db.execute('ALTER TABLE recording ADD COLUMN stop_reason TEXT')
            db.execute("UPDATE recording SET state='recent',partial=1,stop_reason='Hub restarted' WHERE state='active'")

    def list(self):
        with closing(sqlite3.connect(self.path)) as db:
            return [
                dict(id=key, time=time, label=label, partial=bool(partial))
                for key, time, label, partial in db.execute(
                    'SELECT id,saved_at,label,partial FROM capture ORDER BY saved_at DESC,id'
                )
            ]

    def get(self, key):
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute('SELECT data FROM capture WHERE id=?', (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def save(self, entry):
        label = entry.get('label')
        time = entry.get('time')
        partial = entry.get('partial')
        events = entry.get('events')
        if (not isinstance(label, str) or not 0 < len(label.strip()) <= 160
                or type(time) is not int or not 0 < time < 10**15
                or type(partial) is not bool or not isinstance(events, list)
                or not 0 < len(events) <= 1200
                or any(not isinstance(event, dict) or type(event.get('utc_ms')) is not int
                       or not isinstance(event.get('type'), str) for event in events)):
            raise ValueError('Invalid capture.')
        data = json.dumps(dict(label=label.strip(), time=time, partial=partial, events=events),
                          ensure_ascii=False, sort_keys=True, separators=(',', ':'))
        key = hashlib.sha256(data.encode()).hexdigest()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('INSERT OR IGNORE INTO capture VALUES (?,?,?,?,?)',
                       (key, time, label.strip(), partial, data))
        return key


    def begin_recording(self, key, label, started):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('INSERT INTO recording(id,started,label) VALUES(?,?,?)',
                       (key, started, label))

    def append_recording(self, key, events, partial):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executemany('INSERT OR IGNORE INTO recording_event VALUES(?,?,?)',
                           ((key, event['seq'], json.dumps(event, separators=(',', ':')))
                            for event in events))
            if partial:
                db.execute('UPDATE recording SET partial=1 WHERE id=?', (key,))

    def finish_recording(self, key, partial=False, reason=None):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""UPDATE recording SET state='recent',partial=MAX(partial,?),stop_reason=?
                          WHERE id=? AND state='active'""", (partial, reason, key))

    def recordings(self):
        with closing(sqlite3.connect(self.path)) as db:
            return [dict(id=key, time=started, label=label, partial=bool(partial),
                         permanent=state=='saved', stop_reason=reason)
                    for key, started, label, partial, state, reason in db.execute("""
                        SELECT id,started,label,partial,state,stop_reason FROM recording
                        WHERE state IN ('recent','saved') ORDER BY started DESC""")]

    def recording(self, key):
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("""SELECT started,label,partial,stop_reason FROM recording
                                WHERE id=? AND state IN ('recent','saved')""", (key,)).fetchone()
            if not row:
                return None
            events = [json.loads(data) for (data,) in db.execute("""
                SELECT data FROM recording_event WHERE recording_id=? ORDER BY seq""", (key,))]
        return dict(time=row[0], label=row[1], partial=bool(row[2]), stop_reason=row[3], events=events)

    def promote(self, key):
        with closing(sqlite3.connect(self.path)) as db, db:
            result = db.execute("""UPDATE recording SET state='saved'
                                   WHERE id=? AND state IN ('recent','saved')""", (key,))
            if not result.rowcount:
                raise ValueError('Recording not found.')

    def manage(self, key, action, label=None, recording=False):
        if action not in ('rename', 'delete'):
            raise ValueError('Choose rename or delete.')
        if action == 'rename':
            if not isinstance(label, str) or not 0 < len(label.strip()) <= 160:
                raise ValueError('Enter a name of up to 160 characters.')
            label = label.strip()
        with closing(sqlite3.connect(self.path)) as db, db:
            if recording:
                if action == 'rename':
                    result = db.execute("UPDATE recording SET label=? WHERE id=? AND state!='active'",
                                        (label, key))
                else:
                    result = db.execute("DELETE FROM recording WHERE id=? AND state!='active'", (key,))
                    if result.rowcount:
                        db.execute('DELETE FROM recording_event WHERE recording_id=?', (key,))
            elif action == 'rename':
                row = db.execute('SELECT data FROM capture WHERE id=?', (key,)).fetchone()
                if not row:
                    raise ValueError('Capture not found.')
                entry = json.loads(row[0])
                entry['label'] = label
                result = db.execute('UPDATE capture SET label=?,data=? WHERE id=?',
                                    (label, json.dumps(entry, ensure_ascii=False), key))
            else:
                result = db.execute('DELETE FROM capture WHERE id=?', (key,))
            if not result.rowcount:
                raise ValueError('Capture not found.')

    def merge(self, keys, label):
        if not isinstance(keys, list) or not 2 <= len(keys) <= 8 or len(set(keys)) != len(keys):
            raise ValueError('Choose two to eight distinct recordings.')
        if not isinstance(label, str) or not 0 < len(label.strip()) <= 160:
            raise ValueError('Enter a capture name of up to 160 characters.')
        entries = []
        for key in keys:
            entry = self.recording(key) if len(key) == 32 else self.get(key)
            if entry is None or not entry['events']:
                raise ValueError('A selected recording is empty or unavailable.')
            entries.append(entry)
        anchors = {event['watch_guid'] for entry in entries for event in entry['events']
                   if event.get('watch_guid')}
        if len(anchors) > 1:
            raise ValueError('Choose recordings of the same watched character.')
        entries.sort(key=lambda entry: min(event['utc_ms'] for event in entry['events']))
        partial = any(entry['partial'] for entry in entries)
        events = {}
        previous_end = None
        for entry in entries:
            start = min(event['utc_ms'] for event in entry['events'])
            end = max(event['utc_ms'] for event in entry['events'])
            partial |= previous_end is not None and start > previous_end + 2000
            previous_end = max(previous_end or end, end)
            for event in entry['events']:
                identity = (event['utc_ms'], event.get('seq'),
                            json.dumps(event, sort_keys=True, separators=(',', ':')))
                events.setdefault(identity, event)
        ordered = sorted(events.values(), key=lambda event: (event['utc_ms'], event.get('seq') or 0))
        key = uuid.uuid4().hex
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO recording(id,started,label,partial,state) VALUES(?,?,?,?,'saved')",
                       (key, entries[0]['time'], label.strip(), partial))
            db.executemany('INSERT INTO recording_event VALUES(?,?,?)',
                           ((key, seq, json.dumps(event, separators=(',', ':')))
                            for seq, event in enumerate(ordered, 1)))
        return key
