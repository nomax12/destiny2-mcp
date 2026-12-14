import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import kb_item  # noqa: E402


def named(name, description="", **extra):
    return {"displayProperties": {"name": name, "description": description}, **extra}


def manifest():
    """A tiny manifest with one example of each case the script handles."""
    plug = lambda category: {"plugCategoryIdentifier": category}  # noqa: E731
    return {
        kb_item.ITEMS: {
            "1": named("Guard Gloves", itemType=2, classType=0, inventory={"tierTypeName": "Exotic"},
                       sockets={"socketEntries": [{"singleInitialItemHash": 2}, {"singleInitialItemHash": 3}]}),
            "2": named("Fist", "The full text of the perk.", itemTypeDisplayName="Intrinsic", perks=[{"perkHash": 10}]),
            "3": named("Old Stat Mod", "Increased resilience.", itemTypeDisplayName="Intrinsic"),
            "4": named("Facet of Test", itemType=19, classType=3, plug=plug("shared.prism.fragments"),
                       perks=[{"perkHash": 11}, {"perkHash": 12}], investmentStats=[{"statTypeHash": 30, "value": 10}]),
            "5": named("Twin", itemType=19, plug=plug("titan.void.aspects"), perks=[{"perkHash": 13}]),
            "6": named("Twin", itemType=19, plug=plug("titan.prism.aspects"), perks=[{"perkHash": 14}]),
            "7": named("Cold Shard", itemType=19, plug=plug("shared.stasis.trinkets"), perks=[{"perkHash": 13}]),
        },
        kb_item.PERKS: {
            "10": named("Fist", "Stub."),
            "11": named("Facet of Test", "[Arc] Arc power."),
            "12": named("+10 Melee", "+10 Melee ▲"),
            "13": named("Twin", "Old text."),
            "14": named("Twin", "New text."),
            "15": named("Balance", "Two piece effect."),
        },
        kb_item.SETS: {"20": named("Test Set", setPerks=[{"requiredSetCount": 2, "sandboxPerkHash": 15}])},
        kb_item.TRAITS: {"40": named("Feast", "Kills heal you.")},
        kb_item.STATS: {"30": named("Melee")},
    }


class KbItem(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.knowledge = Path(tmp.name)
        self.man = manifest()

    def upsert(self, name, hash_=None):
        out = io.StringIO()
        with redirect_stdout(out):
            code = kb_item.upsert(self.man, name, hash_, self.knowledge)
        return code, out.getvalue()

    def read(self, relative):
        return (self.knowledge / relative).read_text(encoding="utf-8")

    def test_exotic_uses_fuller_text_and_skips_old_stat_mod(self):
        self.assertEqual(self.upsert("guard gloves")[0], 0)
        note = self.read("Items/Guard Gloves.md")
        self.assertIn("**Fist:** The full text of the perk.", note)
        self.assertNotIn("resilience", note)
        self.assertIn("class: Titan", note)

    def test_fragment_text_is_cleaned_and_lists_stats(self):
        self.upsert("Facet of Test")
        self.assertIn("\nArc power.\n\nStats: Melee +10.\n", self.read("Items/Facet of Test.md"))

    def test_stasis_fragment_is_found(self):
        self.upsert("Cold Shard")
        self.assertIn("category: fragment", self.read("Items/Cold Shard.md"))

    def test_armor_set_and_mechanic(self):
        self.upsert("Test Set")
        self.upsert("Feast")
        self.assertIn("**2 pieces, Balance:** Two piece effect.", self.read("Items/Test Set.md"))
        self.assertIn("type: mechanic", self.read("Mechanics/Feast.md"))

    def test_ambiguous_name_needs_hash(self):
        code, out = self.upsert("Twin")
        self.assertEqual(code, 1)
        self.assertIn("--hash", out)
        self.assertEqual(list(self.knowledge.rglob("*.md")), [])
        self.assertEqual(self.upsert("Twin", 6)[0], 0)
        self.assertIn("New text.", self.read("Items/Twin.md"))

    def test_unknown_name_suggests_close_ones(self):
        code, out = self.upsert("Guard Glove")
        self.assertEqual(code, 1)
        self.assertIn("Guard Gloves", out)

    def test_refresh_changes_only_the_official_block(self):
        self.upsert("Feast")
        path = self.knowledge / "Mechanics/Feast.md"
        path.write_text(path.read_text(encoding="utf-8") + "\n- my fact\n", encoding="utf-8")
        self.man[kb_item.TRAITS]["40"] = named("Feast", r"Kills \1 heal more.")
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(kb_item.refresh(self.man, self.knowledge), 0)
        note = path.read_text(encoding="utf-8")
        self.assertIn(r"Kills \1 heal more.", note)
        self.assertIn("- my fact", note)
        self.assertIn("1 changed", out.getvalue())

    def test_file_names_are_safe(self):
        self.assertEqual(kb_item.safe_name("Shadowshot: Moebius Quiver"), "Shadowshot - Moebius Quiver")

    def test_crlf_notes_work_in_upsert_and_refresh(self):
        self.upsert("Feast")
        path = self.knowledge / "Mechanics/Feast.md"
        crlf_text = path.read_text(encoding="utf-8").replace("\n", "\r\n")
        path.write_bytes(crlf_text.encode("utf-8"))

        self.assertEqual(kb_item.note_hashes(crlf_text), [40])

        # Unchanged upsert on CRLF file should recognize existing note and not duplicate it
        code, out = self.upsert("Feast")
        self.assertEqual(code, 0)
        self.assertIn("unchanged", out)
        self.assertEqual(len(list(self.knowledge.rglob("*.md"))), 1)

        # Refresh with updated manifest text should update CRLF note cleanly
        self.man[kb_item.TRAITS]["40"] = named("Feast", "Updated healing text.")
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(kb_item.refresh(self.man, self.knowledge), 0)
        self.assertIn("Updated healing text.", path.read_text(encoding="utf-8"))
        self.assertIn("1 changed", buf.getvalue())

    def test_load_manifest_offline_and_network_fallback(self):
        import json
        import urllib.error
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp)
            # Empty cache with offline=True raises RuntimeError
            with self.assertRaises(RuntimeError):
                kb_item.load_manifest(cache=cache, offline=True)

            # Populate cache
            for table, payload in self.man.items():
                (cache / f"{table}.json").write_text(json.dumps(payload), encoding="utf-8")
            (cache / "version.txt").write_text("v1", encoding="utf-8")

            # offline=True loads directly without calling _download
            with patch.object(kb_item, "_download", side_effect=AssertionError("should not download")):
                loaded = kb_item.load_manifest(cache=cache, offline=True)
            self.assertEqual(loaded[kb_item.TRAITS]["40"]["displayProperties"]["name"], "Feast")

            # Network error falls back to cache with a warning
            buf = io.StringIO()
            with patch.object(kb_item, "_download", side_effect=urllib.error.URLError("down")):
                with redirect_stdout(buf):
                    loaded = kb_item.load_manifest(cache=cache, offline=False)
            self.assertIn("using cached manifest", buf.getvalue())
            self.assertEqual(loaded[kb_item.TRAITS]["40"]["displayProperties"]["name"], "Feast")


if __name__ == "__main__":
    unittest.main()
