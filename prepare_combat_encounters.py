"""Build Combat Dashboard boss metadata from realm DBCs and creature credit rows."""
import argparse
import json
import struct
from pathlib import Path


def table(path):
    data = path.read_bytes()
    magic, count, fields, stride, size = struct.unpack_from('<4s4I', data)
    if magic != b'WDBC' or stride != fields * 4 or len(data) != 20 + count * stride + size:
        raise ValueError(f'Invalid DBC: {path.name}')
    strings = data[20 + count * stride:]

    def text(offset):
        if not 0 < offset < len(strings):
            return ''
        return strings[offset:strings.index(0, offset)].decode('utf-8', errors='replace')

    fmt = struct.Struct(f'<{fields}I')
    return (fmt.unpack_from(data, 20 + index * stride) for index in range(count)), text


def build(directory, credits):
    rows, text = table(directory / 'Map.dbc')
    maps = {row[0]: text(row[5]) for row in rows if row[2] == 1}
    rows, text = table(directory / 'DungeonEncounter.dbc')
    bosses = {}
    for row in rows:
        encounter, map_id = row[0], row[1]
        name = text(row[5])
        if map_id in maps and maps[map_id] and name:
            key = (map_id, name)
            bosses.setdefault(key, set()).update(credits.get(encounter, ()))
    return [{'name': name, 'dungeon': maps[map_id], 'entries': sorted(entries)}
            for (map_id, name), entries in sorted(bosses.items())]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dbc', type=Path)
    parser.add_argument('credits', type=Path, help='TSV: encounter ID, creature entry, difficulty creature entry')
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    credits = {}
    for line in args.credits.read_text().splitlines():
        encounter, *entries = map(int, line.split())
        credits.setdefault(encounter, set()).update(entry for entry in entries if entry)
    args.output.write_text(json.dumps(build(args.dbc, credits), ensure_ascii=False), encoding='utf-8')
