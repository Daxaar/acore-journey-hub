"""Realm-local file transport for Combat Dashboard."""
import json
import os
import re
import tempfile
import time
from pathlib import Path


class CombatMonitor:
    def __init__(self, directory):
        self.directory = Path(directory) if directory else None

    def _path(self, name):
        if self.directory is None or not self.directory.is_absolute():
            raise ValueError("Combat monitoring is unavailable on this Hub.")
        return self.directory / name

    def _read(self, name, *, with_stamp=False):
        try:
            with self._path(name).open(encoding="utf-8") as source:
                stamp = os.fstat(source.fileno()).st_mtime_ns if with_stamp else None
                data = json.load(source)
        except FileNotFoundError:
            return ({}, None) if with_stamp else {}
        if not isinstance(data, dict) or data.get("schema_major") != 1:
            raise ValueError("Unsupported combat telemetry format.")
        return (data, stamp) if with_stamp else data

    def _write(self, name, content):
        path = self._path(name)
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="ascii", dir=path.parent, delete=False
        ) as handle:
            temporary = Path(handle.name)
            try:
                os.fchmod(handle.fileno(), 0o640)
                handle.write(content)
                handle.close()
                os.replace(temporary, path)
            finally:
                temporary.unlink(missing_ok=True)

    @staticmethod
    def _now():
        return time.time_ns() // 1_000_000

    def online(self):
        now = self._now()
        self._write("roster.txt", f"{now + 10_000}\n")
        roster = self._read("online.json")
        if not roster or not 0 <= now - roster["utc_ms"] <= 5_000:
            return {"ready": False, "characters": []}
        return {"ready": True, "characters": roster["characters"]}

    def control(self, payload, recording_id=None):
        if recording_id is not None and not re.fullmatch(r"[a-f0-9]{32}", recording_id):
            raise ValueError("Invalid combat recording ID.")
        if payload == {"action": "stop"}:
            self._path("watch.txt").unlink(missing_ok=True)
            return
        if set(payload) != {"action", "guid", "scope"} or payload["action"] not in ("start", "renew"):
            raise ValueError("Choose Start monitoring or Stop monitoring.")
        guid, scope = payload["guid"], payload["scope"]
        if type(guid) is not int or not 0 < guid <= 0xffffffff or scope not in ("character", "group"):
            raise ValueError("Choose an online character and monitoring scope.")
        character = None
        if payload["action"] == "renew":
            try:
                fields = self._path("watch.txt").read_text(encoding="ascii").split()
                matches = (len(fields) in (3, 4) and fields[0] == str(guid)
                           and fields[2] == scope and int(fields[1]) > self._now()
                           and fields[3:] == ([recording_id] if recording_id else []))
            except (FileNotFoundError, ValueError):
                matches = False
            if not matches:
                raise ValueError("The monitoring lease has ended.")
        else:
            roster = self.online()
            character = next((row for row in roster["characters"] if row["guid"] == guid), None)
            if character is None or (scope == "group" and character["group"] not in ("party", "raid")):
                raise ValueError("The chosen character or group is unavailable.")
        suffix = f" {recording_id}" if recording_id else ""
        self._write("watch.txt", f"{guid} {self._now() + 25_000} {scope}{suffix}\n")

        return character

    def latest_sample(self):
        return self._read("latest.json", with_stamp=True)

    def latest(self):
        return self._read("latest.json")
