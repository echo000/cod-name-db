"""Compare Slasher's published names with CNDB. Only append reviewed table types."""

import argparse
import csv
import json
import re
import struct
from collections import Counter, defaultdict
from pathlib import Path

LEGACY = ("blkops04", "blkopscw")
MODERN = ("modwar22", "yamyamok", "blackop6", "blackop7", "modwar7")
TABLES = {
    "image": "ximages",
    "material": "xmaterials",
    "xanim": "xanims",
    "xmodel": "xmodels",
    "sound_asset": "xsounds",
    "sound_alias": "soundbanks_aliases",
}
MASK63 = (1 << 63) - 1
MASK60 = (1 << 60) - 1
ENGLISH = "fnv1a_english_xsounds.csv"


def matches_id(game, kind, key, name):
    """Verify an existing pair using the game and table rules in Slasher docs/HASHES.md."""
    modern = game in MODERN
    alias = kind == "sound_alias"
    value = 0x47F5817A5EF961BA if modern and not alias else 0xCBF29CE484222325
    if (game, kind) != ("blkops04", "sound_asset"):
        name = name.replace("\\", "/")
    for byte in name.lower().encode("utf-8"):
        value = ((value ^ byte) * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return key == (value if modern and alias else value & MASK63)


def captured(root, game, wanted):
    """Keep just the requested (pool type, 63-bit ID) pairs from a CODIDS v1 file."""
    base = root / "snapshots" / game
    pools = {}
    for line in base.with_suffix(".pools.txt").read_text(encoding="utf-8").splitlines():
        fields = line.split()
        if fields and fields[0].isdigit():
            kind = fields[1]
            pools[int(fields[0])] = "sound_asset" if kind == "sndasset" else kind
    if not {kind for kind, _ in wanted} <= set(pools.values()):
        raise ValueError(f"Missing pool in {game} census")

    data = base.with_suffix(".ids").read_bytes()
    magic, version, size = struct.unpack_from("<6sHH", data)
    tag = data[10:10 + size].decode("ascii").lower()
    count, = struct.unpack_from("<Q", data, 10 + size)
    records = memoryview(data)[18 + size:]
    if (magic, version, tag) != (b"CODIDS", 1, game) or len(records) != count * 10:
        raise ValueError(f"Invalid {game} snapshot")
    keys = {key for _, key in wanted}
    return {(pools[pool], key) for key, pool in struct.iter_unpack("<QH", records)
            if key in keys and (pools[pool], key) in wanted}


def missing(root, summary, games, kind, existing, skipped):
    """Compare by stored ID. Never replace an existing display spelling."""
    names = {}
    conflicts = set()
    for game in games:
        path = root / "all_names" / game / f"{kind}.txt"
        count = 0
        with path.open(encoding="utf-8-sig") as source:
            for count, line in enumerate(source, 1):
                raw, name = line.rstrip("\r\n").split(",", 1)
                if not re.fullmatch(r"[0-9a-fA-F]{1,16}", raw) or not name:
                    raise ValueError(f"Invalid record in {path} at line {count}")
                key = int(raw, 16)
                if key in names:
                    previous, tags = names[key]
                    if previous != name:
                        conflicts.add(key)
                    names[key] = previous, tags + (game,)
                else:
                    names[key] = name, (game,)
        if not count or count != summary[game]["types"][kind]["names"]:
            raise ValueError(f"Unexpected number of rows in {path}")

    # Older tables may also have 60-bit keys. Do not truncate modern aliases.
    short = set()
    for path in existing:
        with path.open(encoding="utf-8-sig", newline="") as source:
            for row in csv.reader(source, strict=True):
                if not row:
                    continue
                raw, _ = row
                key = int(raw, 16)
                names.pop(key, None)
                if games == LEGACY and key <= MASK60:
                    short.add(key)
    for key, (name, tags) in names.items():
        if key in conflicts:
            skipped["Conflicting spellings"] += 1
        elif (key & MASK60) in short:
            skipped["Existing 60-bit key"] += 1
        else:
            yield key, name, tags


def destination(table, kind, name):
    # Hold apparent dialogue paths in non-audio pools for manual review.
    path = name.lower().replace("\\", "/")
    if (kind == "image" and path.startswith("vox/")) or (
            kind == "material" and "/sound/vox/" in path):
        return None
    if (not name.isascii() or not name.isprintable() or name.strip() != name
            or path.startswith(("/", "=", "+", "-", "@")) or ".." in path.split("/")
            or any(c in name for c in '",:')):
        return None
    if table == "fnv1a_xsounds.csv":
        if path.endswith(".pc.en.snd"):
            return ENGLISH
        if not path.endswith((".pc.snd", ".pc.all.snd")):
            return None  # Do not guess other locales.
    return table


def plan(root, csv_dir):
    summary = json.loads((root / "all_names/summary.json").read_bytes())["games"]
    skipped = Counter()
    pending = []
    wanted = defaultdict(set)
    for games in (LEGACY, MODERN):
        suffix = "_v2" if games == MODERN else ""
        for kind, stem in TABLES.items():
            if kind == "xmodel" and games == MODERN:
                continue  # Modern models normally carry their own names.
            table = f"fnv1a_{stem}{suffix}.csv"
            existing = [csv_dir / table]
            if table == "fnv1a_xsounds.csv":
                existing.extend(csv_dir.glob("fnv1a_*_xsounds.csv"))
            for key, name, tags in missing(root, summary, games, kind, existing, skipped):
                target = destination(table, kind, name)
                if not target:
                    skipped["Name or locale needs review"] += 1
                elif not all(matches_id(g, kind, key, name) for g in tags):
                    skipped["ID mismatch"] += 1
                else:
                    pending.append((target, kind, key, name, tags))
                    for game in tags:
                        wanted[game].add((kind, key & MASK63))

    hits = {g: captured(root, g, pairs) for g, pairs in wanted.items()}
    additions = defaultdict(list)
    for target, kind, key, name, tags in pending:
        if all((kind, key & MASK63) in hits[g] for g in tags):
            additions[target].append((key, name))
        else:
            skipped["Missing from expected pool"] += 1
    return additions, skipped


def append_rows(path, rows):
    if not rows:
        return
    with path.open("rb+") as out:
        if out.seek(0, 2):
            out.seek(-1, 2)
            if out.read(1) != b"\n":
                out.write(b"\n")
        for key, name in sorted(rows, key=lambda row: (row[1], row[0])):
            out.write(f"{key:x},{name}\n".encode("utf-8"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="local Slasher checkout")
    parser.add_argument("--apply", action="store_true", help="append to csv/ after validation")
    args = parser.parse_args()
    csv_dir = Path("csv")
    additions, skipped = plan(args.source, csv_dir)
    if args.apply:
        for table, rows in additions.items():
            append_rows(csv_dir / table, rows)
    print(f"### Proposed additions ({sum(map(len, additions.values())):,})\n")
    for table, rows in sorted(additions.items()):
        print(f"- `{table}` (+{len(rows):,})")
    if skipped:
        print("\n### Skipped IDs\n")
        for reason, count in sorted(skipped.items()):
            print(f"- {reason} ({count:,})")


if __name__ == "__main__":
    main()
