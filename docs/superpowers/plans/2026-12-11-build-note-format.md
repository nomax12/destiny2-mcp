# Build Note Format Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the build note format from the spec usable by contributors: a validator that enforces it, an Obsidian template to start from, and README instructions.

**Architecture:** One stdlib-plus-PyYAML script, `tools/validate_builds.py`, parses each note's frontmatter and its single `d2-build` block and returns a list of error strings. Tests use stdlib `unittest` and treat the existing Titan example note as the known-good fixture, mutating it to trigger each error. The template lives in the vault and is wired to Obsidian's core Templates plugin.

**Tech Stack:** Python 3.11+, PyYAML, `unittest`, Obsidian core Templates plugin.

**Spec:** `docs/superpowers/specs/2026-12-11-build-note-format-design.md`

---

## File Structure

| File | Action | Responsibility |
|---|---|---|
| `tools/validate_builds.py` | Create | Parse and validate build notes; CLI entry point. |
| `tests/test_validate_builds.py` | Create | Unit tests for the validator. |
| `requirements.txt` | Modify | Add `pyyaml`. |
| `vault/_templates/Build.md` | Create | Blank build note for authors. |
| `vault/.obsidian/templates.json` | Create | Point Obsidian's Templates plugin at `_templates`. |
| `README.md` | Modify | Add a "Build library" section. |

Already present and not changed by this plan: `vault/Builds/Titan/Stronghold Swordmaster.md` (example note, used as the test fixture), the spec, `.gitignore`, `vault/.obsidian/`.

All commands run from the repo root, `K:\Projects\destiny2-mcp`.

---

### Task 0: Branch and commit the existing setup

**Files:** none created; commits work already on disk.

- [ ] **Step 1: Create a branch**

Run: `git switch -c build-note-format`
Expected: `Switched to a new branch 'build-note-format'`

- [ ] **Step 2: Check what will be committed**

Run: `git status --short`
Expected: ` M .gitignore`, `?? docs/`, `?? vault/`. `vault/.obsidian/workspace.json` must not appear (ignored).

- [ ] **Step 3: Commit**

```bash
git add .gitignore vault docs
git commit -m "docs: add Obsidian build vault, build note format spec and plan

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 1: Validator — parsing, null check, frontmatter rules

**Files:**
- Create: `tools/validate_builds.py`
- Create: `tests/test_validate_builds.py`
- Modify: `requirements.txt`

- [ ] **Step 1: Add PyYAML to requirements**

Append to `requirements.txt`:

```text
pyyaml>=6.0
```

- [ ] **Step 2: Write the failing tests**

Create `tests/test_validate_builds.py`:

```python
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
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `python -m unittest discover -s tests -v`
Expected: ERROR, `ModuleNotFoundError: No module named 'validate_builds'`

- [ ] **Step 4: Write the minimal implementation**

Create `tools/validate_builds.py`:

```python
"""Validate build notes against docs/superpowers/specs/2026-12-11-build-note-format-design.md."""

from __future__ import annotations

import datetime
import re
from typing import Any

import yaml

CLASSES = {"Titan", "Hunter", "Warlock"}
STATUSES = {"draft", "tested", "outdated"}
FM_REQUIRED = ("type", "class", "subclass", "exotic_armor", "activity", "artifact", "status", "created")

FM_RE = re.compile(r"\A---\n(.*?)\n---\n", re.S)
BLOCK_RE = re.compile(r"^```yaml d2-build\n(.*?)^```", re.S | re.M)


def _nulls(obj: Any, path: str) -> list[str]:
    """A null value in the block almost always means an unquoted comma split a flow mapping."""
    errors: list[str] = []
    if isinstance(obj, dict):
        for key, value in obj.items():
            sub = f"{path}.{key}"
            if value is None:
                errors.append(f"{sub}: null value (unquoted comma or colon?)")
            errors += _nulls(value, sub)
    elif isinstance(obj, list):
        for i, value in enumerate(obj):
            errors += _nulls(value, f"{path}[{i}]")
    return errors


def _check_frontmatter(fm: dict) -> list[str]:
    errors = [f"frontmatter: missing '{k}'" for k in FM_REQUIRED if k not in fm]
    if "type" in fm and fm["type"] != "build":
        errors.append("frontmatter: type must be 'build'")
    if "class" in fm and fm["class"] not in CLASSES:
        errors.append(f"frontmatter: class must be one of {', '.join(sorted(CLASSES))}")
    if "status" in fm and fm["status"] not in STATUSES:
        errors.append(f"frontmatter: status must be one of {', '.join(sorted(STATUSES))}")
    if "activity" in fm and not isinstance(fm["activity"], list):
        errors.append("frontmatter: activity must be a list")
    if "created" in fm and not isinstance(fm["created"], datetime.date):
        errors.append("frontmatter: created must be a YYYY-MM-DD date")
    return errors


def validate_text(text: str) -> list[str]:
    """Return a list of error strings; empty means the note is valid."""
    text = text.replace("\r\n", "\n")
    m = FM_RE.match(text)
    if not m:
        return ["missing frontmatter"]
    try:
        fm = yaml.safe_load(m.group(1))
    except yaml.YAMLError as exc:
        return [f"frontmatter: invalid YAML: {exc}"]
    if not isinstance(fm, dict):
        return ["frontmatter: must be a mapping"]

    errors = _check_frontmatter(fm)

    blocks = BLOCK_RE.findall(text)
    if len(blocks) != 1:
        return errors + [f"expected exactly one d2-build block, found {len(blocks)}"]
    try:
        block = yaml.safe_load(blocks[0])
    except yaml.YAMLError as exc:
        return errors + [f"d2-build: invalid YAML: {exc}"]
    if not isinstance(block, dict):
        return errors + ["d2-build: must be a mapping"]

    errors += _nulls(block, "d2-build")
    return errors
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `python -m unittest discover -s tests -v`
Expected: 7 tests, `OK`

- [ ] **Step 6: Commit**

```bash
git add requirements.txt tools/validate_builds.py tests/test_validate_builds.py
git commit -m "feat: validate build note frontmatter and d2-build block parsing

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: Validator — `d2-build` block rules

**Files:**
- Modify: `tools/validate_builds.py`
- Modify: `tests/test_validate_builds.py`

- [ ] **Step 1: Write the failing tests**

Add this class to `tests/test_validate_builds.py`, above the `if __name__ == "__main__":` line:

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m unittest discover -s tests -v`
Expected: the 6 new `BlockRules` tests FAIL (`AssertionError: ... not found in []`); the 7 Task 1 tests still pass.

- [ ] **Step 3: Implement the block rules**

In `tools/validate_builds.py`, add these constants under `FM_REQUIRED`:

```python
STATS = {"Weapons", "Health", "Class", "Grenade", "Super", "Melee"}
ARMOR_SLOTS = ("helmet", "gauntlets", "chest", "legs", "class")
ABILITIES = ("super", "class_ability", "movement", "melee", "grenade")
WEAPON_SLOTS = ("kinetic", "energy", "power")
```

Add these functions above `validate_text`:

```python
def _mapping(obj: Any) -> dict:
    return obj if isinstance(obj, dict) else {}


def _piece(entry: Any, path: str, *, need_hash: bool = False, weapon: bool = False) -> list[str]:
    """Check the shared piece-entry shape: name, core, role, optional alts, hash/perks where required."""
    if not isinstance(entry, dict):
        return [f"{path}: missing"]
    errors = []
    if not entry.get("name"):
        errors.append(f"{path}: missing name")
    if not isinstance(entry.get("core"), bool):
        errors.append(f"{path}: core must be true or false")
    if not entry.get("role"):
        errors.append(f"{path}: missing role")
    if "alts" in entry and not isinstance(entry["alts"], list):
        errors.append(f"{path}: alts must be a list")
    if need_hash and not isinstance(entry.get("hash"), int):
        errors.append(f"{path}: hash must be an integer")
    if weapon and not isinstance(entry.get("perks"), list):
        errors.append(f"{path}: perks must be a list")
    return errors


def _check_block(block: dict, fm: dict) -> list[str]:
    errors = []
    p = "d2-build"
    if block.get("schema") != 1:
        errors.append(f"{p}.schema: must be 1")
    if block.get("class") != fm.get("class"):
        errors.append(f"{p}.class: must match frontmatter class '{fm.get('class')}'")

    sub = _mapping(block.get("subclass"))
    if not sub:
        errors.append(f"{p}.subclass: missing")
    else:
        if not sub.get("name"):
            errors.append(f"{p}.subclass: missing name")
        if not isinstance(sub.get("hash"), int):
            errors.append(f"{p}.subclass: hash must be an integer")
        for ability in ABILITIES:
            errors += _piece(sub.get(ability), f"{p}.subclass.{ability}")
        for group in ("aspects", "fragments"):
            items = sub.get(group)
            if not isinstance(items, list):
                errors.append(f"{p}.subclass.{group}: must be a list")
                continue
            for i, item in enumerate(items):
                errors += _piece(item, f"{p}.subclass.{group}[{i}]")

    weapons = _mapping(block.get("weapons"))
    for slot in WEAPON_SLOTS:
        errors += _piece(weapons.get(slot), f"{p}.weapons.{slot}", need_hash=True, weapon=True)

    armor = _mapping(block.get("armor"))
    exotic = armor.get("exotic")
    errors += _piece(exotic, f"{p}.armor.exotic", need_hash=True)
    if isinstance(exotic, dict) and exotic.get("slot") not in ARMOR_SLOTS:
        errors.append(f"{p}.armor.exotic: slot must be one of {', '.join(ARMOR_SLOTS)}")
    if "set" in armor:
        armor_set = _mapping(armor["set"])
        if not armor_set.get("name"):
            errors.append(f"{p}.armor.set: missing name")
        if not isinstance(armor_set.get("pieces_needed"), int):
            errors.append(f"{p}.armor.set: pieces_needed must be an integer")
        if not isinstance(armor_set.get("core"), bool):
            errors.append(f"{p}.armor.set: core must be true or false")
        if not armor_set.get("role"):
            errors.append(f"{p}.armor.set: missing role")
    pieces = _mapping(armor.get("pieces"))
    for slot in ARMOR_SLOTS:
        piece = pieces.get(slot)
        path = f"{p}.armor.pieces.{slot}"
        if not isinstance(piece, dict):
            errors.append(f"{path}: missing")
            continue
        if not piece.get("name"):
            errors.append(f"{path}: missing name")
        if not isinstance(piece.get("hash"), int):
            errors.append(f"{path}: hash must be an integer")
        if not isinstance(piece.get("mods"), list):
            errors.append(f"{path}: mods must be a list")

    stats = _mapping(block.get("stats"))
    priority = stats.get("priority")
    if not isinstance(priority, list) or not priority:
        errors.append(f"{p}.stats.priority: must be a non-empty list")
    else:
        for i, entry in enumerate(priority):
            entry = _mapping(entry)
            if entry.get("stat") not in STATS:
                errors.append(f"{p}.stats.priority[{i}]: unknown stat '{entry.get('stat')}'")
            if "min" in entry and not isinstance(entry["min"], int):
                errors.append(f"{p}.stats.priority[{i}]: min must be an integer")
    for stat in stats.get("dump") or []:
        if stat not in STATS:
            errors.append(f"{p}.stats.dump: unknown stat '{stat}'")
    return errors
```

In `validate_text`, replace the last two lines:

```python
    errors += _nulls(block, "d2-build")
    return errors
```

with:

```python
    errors += _nulls(block, "d2-build")
    errors += _check_block(block, fm)
    return errors
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m unittest discover -s tests -v`
Expected: 13 tests, `OK`. `test_example_note_is_valid` passing proves the example note meets every block rule.

- [ ] **Step 5: Commit**

```bash
git add tools/validate_builds.py tests/test_validate_builds.py
git commit -m "feat: enforce d2-build block schema in build validator

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: Validator CLI

**Files:**
- Modify: `tools/validate_builds.py`
- Modify: `tests/test_validate_builds.py`

- [ ] **Step 1: Write the failing test**

Add to `tests/test_validate_builds.py`, above the `if __name__ == "__main__":` line:

```python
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_validate_builds.Cli -v`
Expected: FAIL. The script has no entry point, so the broken note exits 0, giving `AssertionError: 0 != 1`.

- [ ] **Step 3: Add the entry point**

Append to `tools/validate_builds.py`:

```python
def main(argv: list[str]) -> int:
    from pathlib import Path

    paths = [Path(a) for a in argv] or sorted(Path("vault/Builds").rglob("*.md"))
    failed = 0
    for path in paths:
        errors = validate_text(path.read_text(encoding="utf-8"))
        if errors:
            failed += 1
            print(f"FAIL {path}")
            for error in errors:
                print(f"  - {error}")
        else:
            print(f"ok   {path}")
    print(f"{len(paths) - failed}/{len(paths)} build notes valid")
    return 1 if failed else 0


if __name__ == "__main__":
    import sys

    sys.exit(main(sys.argv[1:]))
```

- [ ] **Step 4: Run all tests**

Run: `python -m unittest discover -s tests -v`
Expected: 14 tests, `OK`

- [ ] **Step 5: Run the CLI on the vault**

Run: `python tools/validate_builds.py`
Expected:

```text
ok   vault\Builds\Titan\Stronghold Swordmaster.md
1/1 build notes valid
```

- [ ] **Step 6: Commit**

```bash
git add tools/validate_builds.py tests/test_validate_builds.py
git commit -m "feat: add build validator CLI

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: Obsidian build template

**Files:**
- Create: `vault/_templates/Build.md`
- Create: `vault/.obsidian/templates.json`

- [ ] **Step 1: Point the Templates plugin at `_templates`**

Create `vault/.obsidian/templates.json`:

```json
{
  "folder": "_templates"
}
```

The core Templates plugin is already enabled in `vault/.obsidian/core-plugins.json` (`"templates": true`).

- [ ] **Step 2: Create the template**

Create `vault/_templates/Build.md`:

````markdown
---
type: build
class:
subclass: "[[]]"
exotic_armor: "[[]]"
exotic_weapon:
armor_set:
activity: []
tags: []
artifact:
status: draft
author:
created: {{date:YYYY-MM-DD}}
source:
---
# {{title}}

One or two sentences: what the build does and what it is built around.

```yaml d2-build
schema: 1
class:

subclass:
  name:
  hash:
  super:         {name: , core: false, role: ""}
  class_ability: {name: , core: false, role: ""}
  movement:      {name: , core: false, role: ""}
  melee:         {name: , core: false, role: ""}
  grenade:       {name: , core: false, role: ""}
  aspects:
    - {name: , core: true, role: ""}
    - {name: , core: false, role: ""}
  fragments:
    - {name: , core: false, role: ""}

weapons:
  kinetic: {name: , hash: , core: false, role: "", perks: [], alts: []}
  energy:  {name: , hash: , core: false, role: "", perks: [], alts: []}
  power:   {name: , hash: , core: false, role: "", perks: [], alts: []}

armor:
  exotic: {slot: , name: , hash: , core: true, role: "", alts: []}
  pieces:
    helmet:    {name: , hash: , mods: []}
    gauntlets: {name: , hash: , mods: []}
    chest:     {name: , hash: , mods: []}
    legs:      {name: , hash: , mods: []}
    class:     {name: , hash: , mods: []}

stats:
  confirmed: false
  priority:
    - {stat: Weapons}
  dump: []

artifact:
  name:
  perks: []
```

## How it plays

## Adapting it

## Open questions for the author
````

The template lives outside `vault/Builds/`, so the validator's default run does not check it; its blanks would otherwise fail as nulls. A note created from it fails validation until every blank is filled, which is the intended prompt to finish it.

- [ ] **Step 3: Verify the raw template is rejected**

Run: `python tools/validate_builds.py vault/_templates/Build.md`
Expected: exit code 1, `FAIL vault/_templates/Build.md` with the single error `frontmatter: invalid YAML: ...`. The unfilled `{{date:YYYY-MM-DD}}` placeholder parses as a nested flow mapping, which PyYAML rejects. This is expected: Obsidian replaces the placeholder with a bare date (e.g. `2026-12-11`) when the template is inserted, and the note then parses. Do not quote the placeholder; a quoted date becomes a string and fails the `created` date check.

- [ ] **Step 4: Commit**

```bash
git add vault/_templates/Build.md vault/.obsidian/templates.json
git commit -m "feat: add Obsidian build note template

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: README section

**Files:**
- Modify: `README.md` (insert before the `## Security Note` heading)

- [ ] **Step 1: Insert the section**

Insert directly above the line `## Security Note`:

```markdown
## Build Library (Obsidian vault)

`vault/` is an Obsidian vault of shareable builds. Open the folder in Obsidian with "Open folder as vault".

- Builds live in `vault/Builds/<Class>/<Build Name>.md`. Start a new one from the **Build** template (command palette → "Templates: Insert template").
- The format is defined in [`docs/superpowers/specs/2026-12-11-build-note-format-design.md`](docs/superpowers/specs/2026-12-11-build-note-format-design.md). Each note records what the build uses and why: every piece has a role, a core/flex flag and optional alternatives, so an assistant can substitute when a player is missing something.
- Example: [`vault/Builds/Titan/Stronghold Swordmaster.md`](vault/Builds/Titan/Stronghold%20Swordmaster.md).
- Check your notes before opening a pull request:

  ```bash
  python tools/validate_builds.py
  ```

---

```

- [ ] **Step 2: Verify the links resolve**

Run: `python -c "import pathlib; [print(p, pathlib.Path(p).exists()) for p in ['docs/superpowers/specs/2026-12-11-build-note-format-design.md', 'vault/Builds/Titan/Stronghold Swordmaster.md', 'tools/validate_builds.py']]"`
Expected: three lines ending in `True`.

- [ ] **Step 3: Commit**

```bash
git add README.md
git commit -m "docs: document the build library in README

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 6: Final check and hand-off

- [ ] **Step 1: Run everything**

Run: `python -m unittest discover -s tests -v && python tools/validate_builds.py`
Expected: 14 tests `OK`, then `1/1 build notes valid`.

- [ ] **Step 2: Ask the user before pushing**

The repo is shared (`nomax12/destiny2-mcp`). Do not push or open a pull request without the user's explicit go-ahead. When approved:

```bash
git push -u origin build-note-format
gh pr create --repo nomax12/destiny2-mcp --base main --title "Build note format: vault, spec, validator, template" --body "<summary of tasks 0-5>

🤖 Generated with [Claude Code](https://claude.com/claude-code)"
```
