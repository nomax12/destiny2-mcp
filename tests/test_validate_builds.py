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


if __name__ == "__main__":
    unittest.main()
