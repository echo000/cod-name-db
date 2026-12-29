import json
import struct
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from scripts import sync_slasher as sync


class ImportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_known_pairs(self):
        cases = [
            ("blkops04", "material", 0x1E8B78F2AB954E36, "wc/t8_usa_lake_water"),
            ("blkops04", "sound_asset", 0x557D779AA8BFDC73, r"fly\emotes\emote_float_in_m.ln100.pc.snd"),
            ("modwar22", "material", 0x494BAD96728EAFE8, "sky_mp_m_king_2"),
            ("modwar22", "sound_alias", 0xBF508E3C096798C1, "siren_police"),
        ]
        for game, kind, key, name in cases:
            with self.subTest(game=game, kind=kind):
                self.assertTrue(sync.matches_id(game, kind, key, name))
                self.assertFalse(sync.matches_id(game, kind, key ^ 1, name))
        self.assertFalse(sync.matches_id("modwar22", "sound_alias", 0x3F508E3C096798C1, "siren_police"))

    def test_pool_and_snapshot_format(self):
        folder = self.root / "snapshots"
        folder.mkdir()
        (folder / "modwar22.pools.txt").write_text("1 sndasset 1\n2 image 1\n")
        ids = folder / "modwar22.ids"
        data = struct.pack("<6sHH8sQQH", b"CODIDS", 1, 8, b"MODWAR22", 1, 123, 1)
        ids.write_bytes(data)
        wanted = {("sound_asset", 123), ("image", 123)}
        self.assertEqual(sync.captured(self.root, "modwar22", wanted), {("sound_asset", 123)})
        ids.write_bytes(data[:-1])
        with self.assertRaises(ValueError):
            sync.captured(self.root, "modwar22", wanted)

    def test_existing_keys_conflicts_and_repeat_import(self):
        table = self.root / "table.csv"
        table.write_bytes(b"1,existing\n2,old spelling")
        summary = {}
        for game, spelling in zip(sync.LEGACY, ["first", "second"]):
            folder = self.root / "all_names" / game
            folder.mkdir(parents=True)
            (folder / "image.txt").write_text(
                f"1,different\n1000000000000002,legacy\n3,{spelling}\n4,shared\n"
            )
            summary[game] = {"types": {"image": {"names": 4}}}

        skipped = Counter()
        args = (self.root, summary, sync.LEGACY, "image", [table], skipped)
        self.assertEqual(list(sync.missing(*args)), [(4, "shared", sync.LEGACY)])
        self.assertEqual(skipped, {"Conflicting spellings": 1, "Existing 60-bit key": 1})
        sync.append_rows(table, [(4, "shared")])
        self.assertEqual(table.read_bytes(), b"1,existing\n2,old spelling\n4,shared\n")
        self.assertEqual(list(sync.missing(*args)), [])
        summary["blkops04"]["types"]["image"]["names"] += 1
        with self.assertRaises(ValueError):
            list(sync.missing(*args))

    def test_audio_routing_and_held_names(self):
        table = "fnv1a_xsounds.csv"
        self.assertEqual(sync.destination(table, "sound_asset", "test.pc.en.snd"), sync.ENGLISH)
        self.assertEqual(sync.destination(table, "sound_asset", "test.pc.all.snd"), table)
        self.assertIsNone(sync.destination(table, "sound_asset", "test.pc.fr.snd"))
        for name in ["vox/scripted/foo", "../test", "test,bad", "=1", "a\nb"]:
            self.assertIsNone(sync.destination("fnv1a_ximages.csv", "image", name))

    @patch.dict(sync.TABLES, {"sound_alias": "soundbanks_aliases"}, clear=True)
    def test_shared_alias_requires_every_capture_and_keeps_full_width(self):
        root = self.root
        (root / "snapshots").mkdir()
        low = 0x3F508E3C096798C1
        full = 0xBF508E3C096798C1
        summary = {}
        for game in sync.LEGACY + sync.MODERN:
            key = low if game in sync.LEGACY else full
            folder = root / "all_names" / game
            folder.mkdir(parents=True)
            (folder / "sound_alias.txt").write_text(f"{key:x},siren_police\n")
            summary[game] = {"types": {"sound_alias": {"names": 1}}}
            (root / "snapshots" / f"{game}.pools.txt").write_text("1 sound_alias 1\n")
            tag = game.encode()
            header = struct.pack("<6sHH", b"CODIDS", 1, len(tag)) + tag
            ids = root / "snapshots" / f"{game}.ids"
            ids.write_bytes(header + struct.pack("<QQH", 1, low, 1))
        (root / "all_names/summary.json").write_text(json.dumps({"games": summary}))
        legacy = "fnv1a_soundbanks_aliases.csv"
        modern = "fnv1a_soundbanks_aliases_v2.csv"
        (root / legacy).touch()
        (root / modern).touch()
        expected = {legacy: [(low, "siren_police")], modern: [(full, "siren_police")]}
        self.assertEqual(sync.plan(root, root), (expected, {}))

        # The last game's snapshot no longer contains the shared modern sound.
        ids.write_bytes(header + struct.pack("<QQH", 1, low + 1, 1))
        additions, skipped = sync.plan(root, root)
        self.assertEqual(additions, {legacy: expected[legacy]})
        self.assertEqual(skipped, {"Missing from expected pool": 1})
