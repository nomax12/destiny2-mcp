import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from validate_builds import validate_text  # noqa: E402

EXAMPLE = (ROOT / "vault/Builds/Titan/Stronghold Swordmaster.md").read_text(encoding="utf-8")


def broken(old: str, new: str) -> str:
    assert old in EXAMPLE, f"fixture text not found: {old!r}"
    return EXAMPLE.replace(old, new, 1)


class FrontmatterAndParsing(unittest.TestCase):
    def test_example_note_is_valid(self):
        self.assertEqual(validate_text(EXAMPLE), [])

    def test_crlf_line_endings_are_accepted(self):
        self.assertEqual(validate_text(EXAMPLE.replace("\n", "\r\n")), [])

    def test_missing_frontmatter(self):
        self.assertEqual(validate_text("# No frontmatter\n"), ["missing frontmatter"])

    def test_missing_required_frontmatter_field(self):
        errors = validate_text(broken("artifact: Encrypted Data Disk\n", ""))
        self.assertIn("frontmatter: missing 'artifact'", errors)

    def test_bad_status(self):
        errors = validate_text(broken("status: draft", "status: done"))
        self.assertIn("frontmatter: status must be one of draft, outdated, tested", errors)

    def test_unquoted_comma_reports_null(self):
        errors = validate_text(
            broken('"Stasis crystals to shatter, fuels Facet of Ruin"',
                   "Stasis crystals to shatter, fuels Facet of Ruin")
        )
        self.assertTrue(any("null value" in e for e in errors), errors)

    def test_exactly_one_block(self):
        extra = EXAMPLE + "\n```yaml d2-build\nschema: 1\n```\n"
        self.assertIn("expected exactly one d2-build block, found 2", validate_text(extra))


class BlockRules(unittest.TestCase):
    def test_class_must_match_frontmatter(self):
        errors = validate_text(broken("schema: 1\nclass: Titan", "schema: 1\nclass: Hunter"))
        self.assertIn("d2-build.class: must match frontmatter class 'Titan'", errors)

    def test_weapon_needs_hash(self):
        errors = validate_text(broken("    hash: 3049715579\n", ""))
        self.assertIn("d2-build.weapons.kinetic: hash must be an integer", errors)

    def test_piece_needs_bool_core(self):
        errors = validate_text(broken("{name: High Lift,       core: false", "{name: High Lift,       core: maybe"))
        self.assertIn("d2-build.subclass.movement: core must be true or false", errors)

    def test_piece_needs_role(self):
        errors = validate_text(broken("{name: Facet of Ruin,       core: true,  role: bigger Stasis shatters}",
                                      "{name: Facet of Ruin,       core: true}"))
        self.assertIn("d2-build.subclass.fragments[1]: missing role", errors)

    def test_unknown_stat(self):
        errors = validate_text(broken("{stat: Melee}", "{stat: Speed}"))
        self.assertIn("d2-build.stats.priority[1]: unknown stat 'Speed'", errors)

    def test_missing_armor_slot(self):
        errors = validate_text(broken(
            "    legs:      {name: Swordmaster's Greaves, hash: 2639123099, mods: [Minor Melee Mod, Kinetic Weapon Surge, Kinetic Weapon Surge, Stacks on Stacks], tuning: +Weapons / -Health}\n",
            ""))
        self.assertIn("d2-build.armor.pieces.legs: missing", errors)


class Cli(unittest.TestCase):
    def test_cli_passes_on_example_and_fails_on_broken_note(self):
        import subprocess
        import tempfile

        script = str(ROOT / "tools/validate_builds.py")
        ok = subprocess.run([sys.executable, script, str(ROOT / "vault/Builds/Titan/Stronghold Swordmaster.md")],
                            capture_output=True, text=True)
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)

        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "Bad.md"
            bad.write_text(broken("status: draft", "status: done"), encoding="utf-8")
            fail = subprocess.run([sys.executable, script, str(bad)], capture_output=True, text=True)
        self.assertEqual(fail.returncode, 1)
        self.assertIn("status must be one of", fail.stdout)


if __name__ == "__main__":
    unittest.main()
