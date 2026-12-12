import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from validate_knowledge import missing_for_build, validate_knowledge  # noqa: E402

MECHANIC = "---\ntype: mechanic\nname: Resist\n---\n# Resist\n\n## Facts\n"
ITEM = """---
type: item
name: Gloves
category: exotic armor
hashes: [1]
provides: ["[[Resist]]"]
---
# Gloves

<!-- official:start -->
Text.
<!-- official:end -->

## Facts

- [claimed] Blocking gives Resist x4. ([Someone, 1:00](https://example.com/?t=60s), Some Update)
"""
INTERACTION = """---
type: interaction
kind: conflict
status: active
involves: ["[[Resist]]", "[[Gloves]]"]
confidence: claimed
source: https://example.com
as_of: Some Update
---
# They clash
"""


class Knowledge(unittest.TestCase):
    def errors(self, item=ITEM, interaction=INTERACTION, extra=None):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = {"Mechanics/Resist.md": MECHANIC, "Items/Gloves.md": item,
                     "Interactions/They clash.md": interaction, **(extra or {})}
            for name, text in files.items():
                (root / name).parent.mkdir(exist_ok=True)
                (root / name).write_text(text, encoding="utf-8")
            return [e for errors in validate_knowledge(root).values() for e in errors]

    def test_valid_notes(self):
        self.assertEqual(self.errors(), [])

    def test_unknown_category(self):
        self.assertIn("unknown category 'hat'", self.errors(item=ITEM.replace("exotic armor", "hat")))

    def test_link_to_missing_note(self):
        self.assertIn("provides: no knowledge note named 'Nope'",
                      self.errors(item=ITEM.replace("[[Resist]]", "[[Nope]]")))

    def test_provides_must_be_a_mechanic(self):
        self.assertIn("provides: 'Gloves' is not a mechanic",
                      self.errors(item=ITEM.replace("[[Resist]]", "[[Gloves]]")))

    def test_unquoted_link(self):
        errors = self.errors(item=ITEM.replace('["[[Resist]]"]', "[[[Resist]]]"))
        self.assertTrue(any("not a quoted wikilink" in e for e in errors), errors)

    def test_bad_fact(self):
        errors = self.errors(item=ITEM.replace("[claimed]", "[rumour]"))
        self.assertTrue(any(e.startswith("bad fact") for e in errors), errors)

    def test_official_block_required(self):
        self.assertIn("expected exactly one official block",
                      self.errors(item=ITEM.replace("<!-- official:end -->", "")))

    def test_interaction_needs_two_links(self):
        self.assertIn("involves needs at least two links",
                      self.errors(interaction=INTERACTION.replace(', "[[Gloves]]"', "")))

    def test_duplicate_file_name(self):
        self.assertIn("file name is used by another knowledge note",
                      self.errors(extra={"Interactions/resist.md": INTERACTION}))

    def test_build_reports_missing_notes(self):
        build = (ROOT / "vault/Builds/Titan/Stronghold Swordmaster.md").read_text(encoding="utf-8")
        missing = missing_for_build(build, {"stronghold"})
        self.assertIn("Facet of Ruin", missing)        # core piece
        self.assertIn("Prismatic Titan", missing)      # frontmatter link
        self.assertNotIn("Stronghold", missing)        # known
        self.assertNotIn("Facet of Hope", missing)     # not in this build

    def test_real_vault_is_valid(self):
        self.assertEqual(validate_knowledge(ROOT / "vault/Knowledge"), {})


if __name__ == "__main__":
    unittest.main()
