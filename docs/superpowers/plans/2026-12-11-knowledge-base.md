# Knowledge Base Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a knowledge base to the vault that an AI assistant can use to adapt and judge builds: a note-creating script, a validator, templates, AI instructions and 41 first notes.

**Architecture:** `tools/kb_item.py` reads Bungie's public manifest files and writes the official text of an item or mechanic between two markers in a note, leaving hand-written facts alone. `tools/validate_knowledge.py` checks all notes and their links, and warns when a build lacks a note it needs. Both reuse the parsing constants in `tools/validate_builds.py`.

**Tech Stack:** Python 3.11+, standard library plus PyYAML (already in `requirements.txt`), `unittest`, Obsidian core Templates plugin.

**Spec:** `docs/superpowers/specs/2026-12-11-knowledge-base-design.md`

All code below was run in a scratch copy of the repo against manifest `245114.26.10.13.2000-1-bnet.66137`. If Bungie has published a newer version, official text may differ slightly.

---

## File Structure

| File | Action | Responsibility |
|---|---|---|
| `tools/kb_item.py` | Create | Download the manifest, extract official text, create and refresh notes. |
| `tests/test_kb_item.py` | Create | Tests against a tiny fake manifest. No network. |
| `tools/validate_knowledge.py` | Create | Validate knowledge notes; warn about notes a build lacks. |
| `tests/test_validate_knowledge.py` | Create | Tests with temporary notes, plus a check of the real vault. |
| `vault/_templates/Mechanic.md`, `Interaction.md` | Create | Templates for hand-written notes. Item notes come from the script. |
| `vault/Knowledge/**` | Create | 27 items, 9 mechanics, 5 interactions. |
| `vault/Builds/Titan/Stronghold Swordmaster.md` | Modify | Add the points the spec lists. |
| `AGENTS.md`, `CLAUDE.md` | Create | How an AI assistant uses the vault. |
| `README.md` | Modify | Knowledge base section. |

All commands run from the repo root, `K:\Projects\destiny2-mcp`.

---

### Task 0: Branch and commit the spec and plan

- [ ] **Step 1: Create a branch**

Run: `git switch -c knowledge-base`
Expected: `Switched to a new branch 'knowledge-base'`

- [ ] **Step 2: Commit**

```bash
git add docs
git commit -m "docs: add knowledge base spec and plan

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 1: Note script

**Files:**
- Create: `tests/test_kb_item.py`
- Create: `tools/kb_item.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_kb_item.py`:

```python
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


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m unittest discover -s tests -p "test_kb_item.py"`
Expected: ERROR, `ModuleNotFoundError: No module named 'kb_item'`

- [ ] **Step 3: Write the implementation**

Create `tools/kb_item.py`:

```python
"""Create knowledge notes from Bungie's public manifest, or refresh their official text.

Design: docs/superpowers/specs/2026-12-11-knowledge-base-design.md
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import yaml

from validate_builds import FM_RE

ROOT = Path(__file__).resolve().parents[1]
KNOWLEDGE = ROOT / "vault/Knowledge"
CACHE = ROOT / "data/manifest"
BUNGIE = "https://www.bungie.net"

ITEMS = "DestinyInventoryItemDefinition"
PERKS = "DestinySandboxPerkDefinition"
SETS = "DestinyEquipableItemSetDefinition"
TRAITS = "DestinyTraitDefinition"
STATS = "DestinyStatDefinition"
TABLES = (ITEMS, PERKS, SETS, TRAITS, STATS)

START, END = "<!-- official:start -->", "<!-- official:end -->"
OFFICIAL_RE = re.compile(re.escape(START) + r"\n(.*?)\n?" + re.escape(END), re.S)

CLASS_NAMES = {0: "Titan", 1: "Hunter", 2: "Warlock"}
DAMAGE = {1: "Kinetic", 2: "Arc", 3: "Solar", 4: "Void", 6: "Stasis", 7: "Strand"}
AMMO = {1: "Primary", 2: "Special", 3: "Heavy"}


@dataclass(frozen=True)
class Entry:
    type: str  # "item" or "mechanic"
    category: str  # "" for mechanics
    name: str
    hash: int
    text: str
    guardian_class: str | None = None


# --- manifest -------------------------------------------------------------


def _download(path: str) -> bytes:
    request = urllib.request.Request(BUNGIE + path, headers={"User-Agent": "destiny2-mcp"})
    with urllib.request.urlopen(request, timeout=600) as response:
        return response.read()


def load_manifest(cache: Path = CACHE) -> dict[str, dict]:
    """Return the tables we need, downloading them only when Bungie's version changes."""
    index = json.loads(_download("/Platform/Destiny2/Manifest/"))["Response"]
    version_file = cache / "version.txt"
    cached = version_file.read_text(encoding="utf-8") if version_file.exists() else None
    if cached != index["version"]:
        print(f"Downloading manifest {index['version']} (about 200 MB)...")
        cache.mkdir(parents=True, exist_ok=True)
        for table in TABLES:
            data = _download(index["jsonWorldComponentContentPaths"]["en"][table])
            (cache / f"{table}.json").write_bytes(data)
        version_file.write_text(index["version"], encoding="utf-8")  # last, so a failed download is retried
    return {t: json.loads((cache / f"{t}.json").read_text(encoding="utf-8")) for t in TABLES}


# --- official text --------------------------------------------------------


def _display(definition: dict | None, key: str) -> str:
    return ((definition or {}).get("displayProperties") or {}).get(key) or ""


def clean(text: str) -> str:
    """Drop icon glyphs and the [Arc]-style tags Bungie puts in front of them."""
    text = re.sub(r"[-]", "", text)
    text = re.sub(r"\[(?:Arc|Solar|Void|Stasis|Strand|Kinetic|Prismatic|Stagger|Shield-Piercing|Disruption)\]\s*", "", text)
    lines = (re.sub(r"[ \t]+", " ", line).replace(" :", ":").strip() for line in text.splitlines())
    return "\n".join(line for line in lines if line)


def _perk_text(man: dict, item: dict) -> str:
    """Sandbox perk text, preferring the perk named after the item; falls back to the item description."""
    found = []
    for ref in item.get("perks") or []:
        perk = man[PERKS].get(str(ref["perkHash"]))
        text = clean(_display(perk, "description"))
        if text and not re.match(r"^[+-]\d+ ", text):  # "+10 Melee" lines come from investmentStats instead
            found.append((_display(perk, "name"), text))
    own = [text for name, text in found if name == _display(item, "name")]
    texts = own or [text for _, text in found]
    return "\n".join(dict.fromkeys(texts)) or clean(_display(item, "description"))


def _plug_text(man: dict, plug: dict) -> str:
    """For weapon and exotic perks either source can be a stub, so take the fuller one."""
    return max(clean(_display(plug, "description")), _perk_text(man, plug), key=len)


def category_of(item: dict) -> str | None:
    kind = item.get("itemTypeDisplayName") or ""
    tier = (item.get("inventory") or {}).get("tierTypeName")
    item_type = item.get("itemType")
    if item_type in (2, 3):
        noun = "armor" if item_type == 2 else "weapon"
        if tier == "Exotic":
            return f"exotic {noun}"
        return "legendary weapon" if item_type == 3 and tier == "Legendary" else None
    if item_type == 16:
        return "subclass"
    if item_type != 19:
        return None
    if kind.endswith("Armor Mod"):
        return "armor mod"
    if kind == "Artifact Perk":
        return "artifact perk"
    if kind in ("Trait", "Enhanced Trait", "Origin Trait"):
        return "weapon perk"
    plug = (item.get("plug") or {}).get("plugCategoryIdentifier") or ""
    for suffix, category in (
        (".supers", "super"), (".aspects", "aspect"), (".fragments", "fragment"),
        (".grenades", "ability"), (".melee", "ability"), (".class_abilities", "ability"), (".movement", "ability"),
    ):
        if plug.endswith(suffix):
            return category
    return None


def item_text(man: dict, item: dict, category: str) -> str:
    stats = {
        _display(man[STATS].get(str(s["statTypeHash"])), "name"): s["value"]
        for s in item.get("investmentStats") or []
    }
    if category in ("exotic armor", "exotic weapon"):
        lines = []
        for socket in (item.get("sockets") or {}).get("socketEntries") or []:
            plug = man[ITEMS].get(str(socket.get("singleInitialItemHash"))) or {}
            # "... Mod" intrinsics are leftovers from the old armor stat system
            if plug.get("itemTypeDisplayName") in ("Intrinsic", "Trait") and not _display(plug, "name").endswith(" Mod"):
                text = _plug_text(man, plug).replace("\n", " ")
                if text:
                    lines.append(f"**{_display(plug, 'name')}:** {text}")
        return "\n\n".join(lines)
    if category == "legendary weapon":
        ammo = AMMO.get((item.get("equippingBlock") or {}).get("ammoType"), "Unknown")
        damage = DAMAGE.get(item.get("defaultDamageType"), "Unknown")
        return f"{damage} {item.get('itemTypeDisplayName')}, {ammo} ammo."
    if category == "weapon perk":
        return _plug_text(man, item)
    if category in ("super", "ability"):
        return clean(_display(item, "description")) or _perk_text(man, item)
    text = _perk_text(man, item)
    if category == "fragment":
        bonuses = [f"{name} {value:+d}" for name, value in stats.items() if value and name in
                   ("Weapons", "Health", "Class", "Grenade", "Super", "Melee")]
        if bonuses:
            text += f"\n\nStats: {', '.join(bonuses)}."
    if category == "aspect" and stats.get("Aspect Energy Capacity"):
        text += f"\n\nFragment slots: {stats['Aspect Energy Capacity']}."
    return text


def _item_class(item: dict) -> str | None:
    if item.get("classType") in CLASS_NAMES:
        return CLASS_NAMES[item["classType"]]
    prefix = ((item.get("plug") or {}).get("plugCategoryIdentifier") or "").split(".")[0]
    return prefix.capitalize() if prefix.capitalize() in CLASS_NAMES.values() else None


def all_entries(man: dict, name: str | None = None, hash_: int | None = None) -> list[Entry]:
    """Every manifest entry that can have a note, filtered by exact name and/or hash."""

    def wanted(key: str, definition: dict) -> bool:
        label = _display(definition, "name")
        return bool(label) and (name is None or label.casefold() == name.casefold()) and (
            hash_ is None or int(key) == hash_)

    found = []
    for key, item in man[ITEMS].items():
        if wanted(key, item) and (category := category_of(item)):
            found.append(Entry("item", category, _display(item, "name"), int(key),
                               item_text(man, item, category), _item_class(item)))
    for key, armor_set in man[SETS].items():
        if wanted(key, armor_set):
            lines = []
            for bonus in armor_set.get("setPerks") or []:
                perk = man[PERKS].get(str(bonus["sandboxPerkHash"]))
                effect = clean(_display(perk, "description")).replace("\n", " ")
                lines.append(f"**{bonus['requiredSetCount']} pieces, {_display(perk, 'name')}:** {effect}")
            found.append(Entry("item", "armor set", _display(armor_set, "name"), int(key), "\n\n".join(lines)))
    for key, trait in man[TRAITS].items():
        if wanted(key, trait) and _display(trait, "description"):
            found.append(Entry("mechanic", "", _display(trait, "name"), int(key), clean(_display(trait, "description"))))
    return found


# --- notes ----------------------------------------------------------------


def safe_name(name: str) -> str:
    return re.sub(r'\s*[\\/:*?"<>|#^\[\]]\s*', " - ", name).strip(" -")


def _official(text: str) -> str:
    return f"{START}\n{text or 'No official description.'}\n{END}"


def render(entries: list[Entry]) -> str:
    first = entries[0]
    hashes = sorted(e.hash for e in entries)
    lines = ["---", f"type: {first.type}", f"name: {json.dumps(first.name, ensure_ascii=False)}"]
    if first.type == "item":
        lines += [f"category: {first.category}", f"hashes: {json.dumps(hashes)}"]
        classes = {e.guardian_class for e in entries}
        if len(classes) == 1 and None not in classes:
            lines.append(f"class: {classes.pop()}")
        lines += ["aliases: []", "provides: []", "needs: []"]
    else:
        lines += [f"hash: {first.hash}", "aliases: []", "kind_of: []"]
    return "\n".join(lines) + f"\n---\n# {first.name}\n\n{_official(first.text)}\n\n## Facts\n"


def note_hashes(text: str) -> list[int]:
    match = FM_RE.match(text)
    fm = (yaml.safe_load(match.group(1)) if match else None) or {}
    return list(fm.get("hashes") or ([fm["hash"]] if fm.get("hash") else []))


def replace_official(note: str, text: str) -> str:
    if len(OFFICIAL_RE.findall(note)) != 1:
        raise ValueError("expected exactly one official block")
    return OFFICIAL_RE.sub(lambda _: _official(text), note)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def upsert(man: dict, name: str, hash_: int | None, knowledge: Path) -> int:
    entries = all_entries(man, name, hash_)
    if not entries:
        names = {_display(d, "name") for t in (ITEMS, SETS, TRAITS) for d in man[t].values()} - {""}
        close = difflib.get_close_matches(name, names, n=5)
        print(f"No usable manifest entry for '{name}'." + (f" Close names: {', '.join(close)}" if close else ""))
        return 1
    if len({(e.type, e.category, e.text) for e in entries}) > 1:
        print(f"'{name}' matches different things. Run again with --hash:")
        for e in entries:
            print(f"  {e.hash}  {e.category or 'mechanic'}  {e.text[:90]!r}")
        return 1

    first, hashes = entries[0], {e.hash for e in entries}
    for path in knowledge.rglob("*.md"):
        note = path.read_text(encoding="utf-8")
        if hashes & set(note_hashes(note)):
            updated = replace_official(note, first.text)
            if updated != note:
                _write(path, updated)
            print(f"{'refreshed' if updated != note else 'unchanged'} {path}")
            return 0

    taken = {p.stem.casefold() for p in knowledge.rglob("*.md")}
    stem = safe_name(first.name)
    if stem.casefold() in taken:
        stem += f" ({(first.category or 'mechanic').title()})"
    path = knowledge / ("Items" if first.type == "item" else "Mechanics") / f"{stem}.md"
    if path.exists():
        print(f"{path} already exists and covers something else; not overwritten.")
        return 1
    _write(path, render(entries))
    print(f"created {path}")
    return 0


def refresh(man: dict, knowledge: Path) -> int:
    by_hash = {e.hash: e for e in all_entries(man)}
    failed = changed = 0
    for path in sorted(knowledge.rglob("*.md")):
        note = path.read_text(encoding="utf-8")
        hashes = note_hashes(note)
        if not hashes:
            continue
        entry = next((by_hash[h] for h in hashes if h in by_hash), None)
        if entry is None:
            failed += 1
            print(f"MISSING  {path}: no manifest entry for {hashes}")
            continue
        updated = replace_official(note, entry.text)
        if updated != note:
            changed += 1
            _write(path, updated)
            print(f"changed  {path}: check its facts")
    print(f"{changed} changed, {failed} missing from the manifest")
    return 1 if failed else 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("name", nargs="?", help="exact in-game name")
    parser.add_argument("--hash", type=int, help="pick one manifest entry when a name is ambiguous")
    parser.add_argument("--refresh", action="store_true", help="refresh every existing note")
    args = parser.parse_args(argv)
    if bool(args.name) == args.refresh:
        parser.error("give a name, or --refresh")
    man = load_manifest()
    return refresh(man, KNOWLEDGE) if args.refresh else upsert(man, args.name, args.hash, KNOWLEDGE)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m unittest discover -s tests`
Expected: 21 tests, `OK` (14 existing, 7 new)

- [ ] **Step 5: Try an ambiguous name on the real manifest**

Run: `python tools/kb_item.py "Power from Pain"`
Expected: the manifest downloads to `data/manifest/` (about 200 MB, git-ignored), then exit code 1 and two candidates, `4037132133` and `3834273539`. No note is written.

- [ ] **Step 6: Commit**

```bash
git add tools/kb_item.py tests/test_kb_item.py
git commit -m "feat: create knowledge notes from the Bungie manifest

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: Knowledge validator

**Files:**
- Create: `tests/test_validate_knowledge.py`
- Create: `tools/validate_knowledge.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_validate_knowledge.py`:

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m unittest discover -s tests -p "test_validate_knowledge.py"`
Expected: ERROR, `ModuleNotFoundError: No module named 'validate_knowledge'`

- [ ] **Step 3: Write the implementation**

Create `tools/validate_knowledge.py`:

```python
"""Validate knowledge notes against docs/superpowers/specs/2026-12-11-knowledge-base-design.md."""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

import yaml

from validate_builds import ABILITIES, BLOCK_RE, CLASSES, FM_RE, WEAPON_SLOTS

ROOT = Path(__file__).resolve().parents[1]
FOLDERS = {"Items": "item", "Mechanics": "mechanic", "Interactions": "interaction"}
CATEGORIES = {
    "subclass", "super", "ability", "aspect", "fragment", "exotic armor", "exotic weapon",
    "legendary weapon", "weapon perk", "armor mod", "artifact perk", "armor set",
}
CHOICES = {
    "kind": {"combo", "conflict", "bug"},
    "status": {"active", "fixed", "disproved"},
    "confidence": {"official", "tested", "claimed"},
}
REQUIRED = {
    "item": ("name", "category", "hashes"),
    "mechanic": ("name",),
    "interaction": ("kind", "status", "involves", "confidence", "source", "as_of"),
}
LINK_FIELDS = {"item": ("provides", "needs"), "mechanic": ("kind_of",), "interaction": ("involves",)}
LINK_RE = re.compile(r"\[\[([^\]|#]+)\]\]")
FACT_RE = re.compile(r"- \[(?:official|tested|claimed)(?:, bug)?\] .+ \(.+, .+\)")


def parse(text: str) -> tuple[dict | None, str]:
    """Return (frontmatter, body); frontmatter is None when missing or invalid."""
    text = text.replace("\r\n", "\n")
    match = FM_RE.match(text)
    if not match:
        return None, text
    try:
        fm = yaml.safe_load(match.group(1))
    except yaml.YAMLError:
        fm = None
    return (fm if isinstance(fm, dict) else None), text[match.end():]


def link_target(value: Any) -> str | None:
    match = LINK_RE.fullmatch(value) if isinstance(value, str) else None
    return match.group(1) if match else None


def _check_note(kind: str, fm: dict, body: str, types: dict[str, str]) -> list[str]:
    errors = [f"missing '{k}'" for k in REQUIRED[kind] if not fm.get(k)]
    if fm.get("type") != kind:
        errors.append(f"type must be '{kind}' in this folder")

    if kind == "item":
        if fm.get("category") and fm["category"] not in CATEGORIES:
            errors.append(f"unknown category '{fm['category']}'")
        hashes = fm.get("hashes")
        if hashes and not (isinstance(hashes, list) and all(isinstance(h, int) for h in hashes)):
            errors.append("hashes must be a list of integers")
        if fm.get("class") and fm["class"] not in CLASSES:
            errors.append(f"unknown class '{fm['class']}'")
    if kind == "interaction":
        for field, allowed in CHOICES.items():
            if fm.get(field) and fm[field] not in allowed:
                errors.append(f"{field} must be one of {', '.join(sorted(allowed))}")
        if isinstance(fm.get("involves"), list) and len(fm["involves"]) < 2:
            errors.append("involves needs at least two links")

    for field in LINK_FIELDS[kind]:
        links = fm.get(field) or []
        if not isinstance(links, list):
            errors.append(f"{field} must be a list")
            continue
        for link in links:
            target = link_target(link)
            if target is None:
                errors.append(f"{field}: {link!r} is not a quoted wikilink")
            elif target not in types:
                errors.append(f"{field}: no knowledge note named '{target}'")
            elif field != "involves" and types[target] != "mechanic":
                errors.append(f"{field}: '{target}' is not a mechanic")
            elif types[target] == "interaction":
                errors.append(f"{field}: '{target}' is an interaction")

    if kind == "item" or (kind == "mechanic" and fm.get("hash")):
        if body.count("<!-- official:start -->") != 1 or body.count("<!-- official:end -->") != 1:
            errors.append("expected exactly one official block")
    if kind != "interaction":
        facts = re.search(r"^## Facts\n(.*?)(?=^## |\Z)", body, re.S | re.M)
        for line in (facts.group(1).splitlines() if facts else []):
            if line.strip() and not FACT_RE.fullmatch(line.strip()):
                errors.append(f"bad fact: {line.strip()[:60]}")
    return errors


def validate_knowledge(knowledge: Path) -> dict[str, list[str]]:
    """Return {note path: errors} for every note that has errors."""
    notes = [(kind, p) for folder, kind in FOLDERS.items() for p in sorted((knowledge / folder).glob("*.md"))]
    types: dict[str, str] = {}
    problems: dict[str, list[str]] = {}
    for kind, path in notes:
        if path.stem.casefold() in {s.casefold() for s in types}:
            problems.setdefault(str(path), []).append("file name is used by another knowledge note")
        types[path.stem] = kind
    for kind, path in notes:
        fm, body = parse(path.read_text(encoding="utf-8"))
        errors = ["missing or invalid frontmatter"] if fm is None else _check_note(kind, fm, body, types)
        if errors:
            problems.setdefault(str(path), []).extend(errors)
    return problems


def missing_for_build(text: str, known: set[str]) -> list[str]:
    """Names of notes a build calls for that do not exist. `known` holds case-folded names and file stems."""
    fm, body = parse(text)
    blocks = BLOCK_RE.findall(body)
    if fm is None or len(blocks) != 1:
        return []  # validate_builds.py reports these
    try:
        block = yaml.safe_load(blocks[0])
        sub, armor = block["subclass"], block["armor"]
        pieces = [sub[a] for a in ABILITIES] + sub["aspects"] + sub["fragments"]
        pieces += [block["weapons"][s] for s in WEAPON_SLOTS] + [armor["exotic"], armor.get("set") or {}]
        wanted = [p["name"] for p in pieces if p.get("core")]
    except (yaml.YAMLError, KeyError, TypeError, AttributeError):
        return []
    wanted += [link_target(fm.get(f)) for f in ("subclass", "exotic_armor", "exotic_weapon", "armor_set")]
    return [n for n in dict.fromkeys(wanted) if n and n.casefold() not in known]


def main() -> int:
    knowledge = ROOT / "vault/Knowledge"
    problems = validate_knowledge(knowledge)
    for path, errors in problems.items():
        print(f"FAIL {path}")
        for error in errors:
            print(f"  - {error}")

    known = set()
    for path in knowledge.rglob("*.md"):
        fm, _ = parse(path.read_text(encoding="utf-8"))
        known |= {path.stem.casefold(), str((fm or {}).get("name", "")).casefold()}
    for build in sorted((ROOT / "vault/Builds").rglob("*.md")):
        for name in missing_for_build(build.read_text(encoding="utf-8"), known):
            print(f"warn {build.stem}: no knowledge note for '{name}'")

    total = sum(1 for f in FOLDERS for _ in (knowledge / f).glob("*.md"))
    print(f"{total - len(problems)}/{total} knowledge notes valid")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m unittest discover -s tests`
Expected: 32 tests, `OK`

- [ ] **Step 5: Run it on the still-empty knowledge base**

Run: `python tools/validate_knowledge.py`
Expected: 8 `warn Stronghold Swordmaster: no knowledge note for ...` lines, then `0/0 knowledge notes valid`, exit code 0.

- [ ] **Step 6: Commit**

```bash
git add tools/validate_knowledge.py tests/test_validate_knowledge.py
git commit -m "feat: validate knowledge notes and their links

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: Templates

**Files:**
- Create: `vault/_templates/Mechanic.md`
- Create: `vault/_templates/Interaction.md`

- [ ] **Step 1: Create `vault/_templates/Mechanic.md`**

```markdown
---
type: mechanic
name: "{{title}}"
aliases: []
kind_of: []
---
# {{title}}

What the effect does.

## Facts
```

- [ ] **Step 2: Create `vault/_templates/Interaction.md`**

```markdown
---
type: interaction
kind: combo
status: active
involves: ["[[]]", "[[]]"]
confidence: claimed
source:
as_of:
---
# {{title}}

What happens, then what to do about it.
```

- [ ] **Step 3: Commit**

```bash
git add vault/_templates
git commit -m "feat: add mechanic and interaction templates

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: First notes

**Files:**
- Create: `vault/Knowledge/**`
- Temporary: `seed.py` at the repo root, deleted in step 3

- [ ] **Step 1: Create the one-off `seed.py`**

```python
"""One-off: fill the first knowledge notes. Run once from the repo root, then delete."""
import re
import sys
from pathlib import Path

sys.path.insert(0, "tools")
sys.stdout.reconfigure(encoding="utf-8")
import kb_item

K = Path("vault/Knowledge")
AS_OF = "Monument of Triumph"
VIDEO = {"L": ("Llama", "qnErjJHa63U"), "H": ("xHOUNDISHx", "JmwHaT9I404")}


def src(key, clock):
    who, video = VIDEO[key]
    minutes, seconds = map(int, clock.split(":"))
    return who, f"https://www.youtube.com/watch?v={video}&t={minutes * 60 + seconds}s"


def fact(key, clock, text, label="claimed"):
    who, url = src(key, clock)
    return f"- [{label}] {text} ([{who}, {clock}]({url}), {AS_OF})"


# name: (hash or None, {list field: values}, [facts])
NOTES = {
    # needed by the Titan example build
    "Prismatic Titan": (None, {}, []),
    "Glacier Grenade": (None, {}, []),
    "Facet of Ruin": (None, {}, []),
    "Unbreakable": (None, {"provides": ["Devour", "Overshield"]}, [
        fact("L", "6:41", "The Devour granted by the blast lasts 10 seconds.")]),
    "Facet of Protection": (None, {}, [
        fact("L", "8:20", "The resistance is 15% and needs at least three enemies nearby.")]),
    "Stronghold": (None, {"provides": ["Restoration", "Resist"]}, [
        fact("L", "14:51", "Blocking gives Resist x4, about 50% damage resistance, which ends when the guard drops."),
        fact("L", "2:55", "The Restoration it grants is Restoration x2."),
        fact("L", "2:29", "Special ammo swords such as Praxic Blade drain guard energy normally; only heavy swords can block without limit.")]),
    "Praxic Blade": (None, {"provides": ["Bolt Charge"]}, [
        fact("L", "10:34", "With the Impact Core, its hits apply the effect that matches the equipped super. An Arc super gives Bolt Charge, eight stacks per full combo."),
        fact("L", "10:00", "The offensive form deals 15% more damage to bosses and vehicles.")]),
    "Swordmaster": (None, {"provides": ["Resist"]}, [
        fact("L", "14:51", "With Stronghold, the 4-piece bonus keeps Resist x4 for 3 to 4 seconds after the guard drops.")]),
    # claims from the Praxic Blade video
    "Facet of Hope": (None, {}, [
        fact("L", "9:33", "With two elemental buffs active, the class ability regenerates 60% faster.")]),
    "Hyperblade": (None, {"provides": ["Amplified"]}, [
        fact("L", "11:44", "Guarding while taking fall or wall impact damage also triggers it.")]),
    "Thunderclap": (None, {}, [
        fact("L", "5:47", "Charging it gives 80% damage resistance.")]),
    "Singularity Blade": (None, {"provides": ["Weaken"], "needs": ["Void Buff"]}, [
        fact("L", "16:37", "Both Devour and an Overshield count as the Void buff.")]),
    "Power from Pain": (3834273539, {"provides": ["Devour"], "needs": ["Weaken"]}, []),
    "Kinetic Synthesis": (None, {}, [
        fact("L", "17:42", "Praxic Blade counts as a Kinetic weapon here, so it can keep itself supplied with ammo.")]),
    "Riposte": (None, {"aliases": ["Repulse"]}, [
        fact("L", "17:26", "The perk currently does nothing.", "claimed, bug")]),
    "Sage Protector": (None, {}, [
        fact("L", "13:58", "The 2-piece bonus returns class energy faster than grenade energy."),
        fact("L", "13:58", "The 4-piece bonus doubles the energy returned.")]),
    "Techsec": (None, {"aliases": ["Tech Sec"]}, [
        fact("L", "14:25", "The 2-piece bonus is 15% against vehicles and constructs, and 200% against shields.")]),
    "Kinetic Weapon Surge": (14520248, {}, [
        fact("L", "18:29", "Three copies give 22% more Kinetic weapon damage.")]),
    # claims from the broken combos video
    "Turncoat": (None, {"aliases": ["Turn Coat"]}, []),
    "Hazardous Propulsion": (None, {}, []),
    "Hierarchy of Needs": (None, {}, [
        fact("H", "3:31", "Up to three Guidance Rings stack, giving nine seekers per shot.")]),
    "Shadowshot: Moebius Quiver": (None, {"aliases": ["Mobius Quiver", "Moebius Quiver"]}, []),
    "Argent Quiver": (None, {"aliases": ["Ardent Quiver"]}, [
        fact("H", "3:45", "The damage bonus is 35%.")]),
    "Winter's Guile": (None, {}, [
        fact("H", "5:12", "After ten melee kills, the next melee starts a 10 second buff worth about 500% melee damage.")]),
    "Celestial Fire": (None, {}, []),
    "Song of Flame": (None, {}, [
        fact("H", "5:40", "It adds 100 to the Melee stat while active.")]),
    "Touch of Malice": (None, {}, [
        fact("H", "0:59", "In activities with the Grip modifier, firing the final round costs no health but keeps the damage bonus.", "claimed, bug")]),
    # mechanics described by the manifest
    "Devour": (None, {"kind_of": ["Void Buff"]}, []),
    "Overshield": (None, {"kind_of": ["Void Buff"]}, []),
    "Restoration": (None, {}, []),
    "Amplified": (None, {}, [
        fact("L", "11:28", "It gives 15% damage resistance from all sources.")]),
    "Bolt Charge": (None, {"aliases": ["Volt Charge"]}, []),
    "Weaken": (None, {}, []),
}

HAND_WRITTEN = {
    "Void Buff": ("Any Void effect that helps the player. The manifest's Light Buffs entry lists Devour, Invisibility and Overshield.", []),
    "Resist": ("General damage resistance that stacks, shown in game as Resist x1 to x4. The manifest has no entry for it.", []),
    "Weapons Stat": ("The Weapons armor stat, from 0 to 200.", [
        fact("L", "12:32", "At 200, special ammo weapons deal 15% more damage to all targets.")]),
}

# title: (kind, involves, video, clock, body)
INTERACTIONS = {
    "Resist stacks cancel Facet of Protection": ("conflict", ["Resist", "Facet of Protection"], "L", "15:23",
        "While any Resist stacks are active, the resistance from Facet of Protection is said to stop working entirely.\n\n"
        "**What to do:** keep whichever gives more. With Stronghold or Swordmaster supplying Resist x4, the fragment only helps "
        "while no Resist is active, apart from its +10 Melee."),
    "Unbreakable keeps Singularity Blade active": ("combo", ["Unbreakable", "Devour", "Singularity Blade"], "L", "18:47",
        "Open with a kill from Unbreakable's blast to gain Devour. Devour counts as a Void buff, so every sword hit then weakens, "
        "and sword kills keep Devour going."),
    "Hierarchy of Needs rings multiply Moebius Quiver": ("combo", ["Hierarchy of Needs", "Shadowshot - Moebius Quiver"], "H", "2:50",
        "Place the Guidance Ring, then fire the super through it. The seekers build the super's bow damage bonus faster. "
        "It works best from some distance, and with up to three rings.\n\n"
        "The creator calls this overtuned rather than a bug. [[Argent Quiver]] adds more bow damage."),
    "Winter's Guile supercharges Celestial Fire": ("combo", ["Winter's Guile", "Celestial Fire", "Song of Flame"], "H", "4:52",
        "Build ten melee kills for the Winter's Guile buff, cast Song of Flame, then use Celestial Fire. With a base Melee stat "
        "of 100, Song of Flame brings it to 200.\n\nGlaive melee kills and finishers both build the buff."),
    "Turncoat buffs Hazardous Propulsion rockets": ("bug", ["Turncoat", "Hazardous Propulsion"], "H", "1:25",
        "Turncoat's special reload buff also applies to Exodus micro-missiles, for around 300% more damage. The same buff is said "
        "to apply to any rocket or micro-missile fired while it lasts."),
}


def set_list(text, field, values):
    quoted = [f'"[[{v}]]"' if field != "aliases" else f'"{v}"' for v in values]
    new, count = re.subn(rf"^{field}: \[\]$", lambda _: f"{field}: [{', '.join(quoted)}]", text, count=1, flags=re.M)
    assert count == 1, (field, text[:200])
    return new


man = kb_item.load_manifest()
for name, (hash_, lists, facts) in NOTES.items():
    assert kb_item.upsert(man, name, hash_, K) == 0, name
    path = next(p for p in K.rglob(f"{kb_item.safe_name(name)}.md"))
    text = path.read_text(encoding="utf-8")
    for field, values in lists.items():
        text = set_list(text, field, values)
    if facts:
        text += "\n" + "\n".join(facts) + "\n"
    kb_item._write(path, text)

for name, (intro, facts) in HAND_WRITTEN.items():
    body = f"---\ntype: mechanic\nname: {name}\naliases: []\nkind_of: []\n---\n# {name}\n\n{intro}\n\n## Facts\n"
    kb_item._write(K / "Mechanics" / f"{name}.md", body + ("\n" + "\n".join(facts) + "\n" if facts else ""))

for title, (kind, involves, video, clock, body) in INTERACTIONS.items():
    links = ", ".join(f'"[[{i}]]"' for i in involves)
    kb_item._write(K / "Interactions" / f"{title}.md",
        f"---\ntype: interaction\nkind: {kind}\nstatus: active\ninvolves: [{links}]\nconfidence: claimed\n"
        f"source: {src(video, clock)[1]}\nas_of: {AS_OF}\n---\n# {title}\n\n{body}\n")
```

- [ ] **Step 2: Run it and validate**

Run: `python seed.py && python tools/validate_knowledge.py`
Expected: 33 `created` lines, then `41/41 knowledge notes valid` and no `warn` lines. If the script stops on an assertion, delete `vault/Knowledge/` before running it again.

- [ ] **Step 3: Delete the script and check that a refresh changes nothing**

Run: `rm seed.py && python tools/kb_item.py --refresh && python -m unittest discover -s tests`
Expected: `0 changed, 0 missing from the manifest`, then 32 tests, `OK`

- [ ] **Step 4: Commit**

```bash
git add vault/Knowledge
git commit -m "feat: add first knowledge notes

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: Update the Titan example build

**Files:**
- Modify: `vault/Builds/Titan/Stronghold Swordmaster.md`

- [ ] **Step 1: Make three edits**

Replace:

```text
    role: sword guarding defense, pairs with Swordmaster 4pc
```

with:

```text
    role: sword guarding defense, Restoration after blocking, pairs with Swordmaster 4pc
```

Replace:

```text
- **Stats:** reach the Weapons minimum first
```

with:

```text
- **Possible conflict (claimed):** [[Resist stacks cancel Facet of Protection]]. Stronghold is said to give Resist while blocking, and Swordmaster 4-piece to hold it briefly afterwards, so the fragment may do little here beyond its +10 Melee.
- **Set alternative (claimed):** two-piece [[Sage Protector]] with two-piece [[Techsec]] trades the Swordmaster bonuses for faster abilities and more damage to shields and vehicles.
- **Stats:** reach the Weapons minimum first
```

Replace:

```text
- Is Weapons 100 the real breakpoint?
```

with:

```text
- Is Weapons 100 the real breakpoint? It was a guess. One Praxic Blade build aims for 200 (claimed, see [[Weapons Stat]]).
- Is Facet of Protection worth keeping, given the possible Resist conflict?
```

- [ ] **Step 2: Validate**

Run: `python tools/validate_builds.py && python -m unittest discover -s tests`
Expected: `1/1 build notes valid`, then 32 tests, `OK`

- [ ] **Step 3: Commit**

```bash
git add vault/Builds
git commit -m "docs: add claimed conflict and alternatives to Titan build

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 6: AI instructions and README

**Files:**
- Create: `AGENTS.md`
- Create: `CLAUDE.md`
- Modify: `README.md`

- [ ] **Step 1: Create `AGENTS.md`**

```markdown
# Using the build vault

Rules for any AI assistant working with builds in `vault/`. The formats are defined in
`docs/superpowers/specs/2026-12-11-build-note-format-design.md` and
`docs/superpowers/specs/2026-12-11-knowledge-base-design.md`.

## Loading, adapting or reviewing a build

1. Read the note in `vault/Knowledge/` of every piece in the build that has one.
2. Read every interaction with `status: active` whose `involves` links are all present in the build, either as a piece or as a mechanic that a piece `provides`. A mechanic also counts as whatever its `kind_of` names.
3. Warn about each `conflict`.
4. To replace a missing piece, use the first owned entry in its `alts`. If none is owned, pick an owned item that fills the same `role`: prefer items whose `provides` covers what the missing piece provided and whose `needs` the build still meets. If a `core` piece has no replacement, say the build will not work as designed, and why.
5. After choosing substitutes, repeat steps 2 and 3 for the changed build.
6. Do not build around a `bug` unless the player asks. If the build already relies on one, say so.
7. Report every substitution, and list every `claimed` fact the answer relied on.

`official` and `tested` facts outrank `claimed` ones. If `official` and `tested` disagree, report both.

## Adding knowledge

- Create item and mechanic notes with `python tools/kb_item.py "<exact name>"`. Never edit text between the `official` markers.
- Write facts in your own words with a timestamped source link. Never paste transcript text, and never commit `vault/Clippings/`.
- Transcripts mishear names. Check each one against the manifest, put the misheard form in `aliases`, and leave out any name you cannot match.
- Run `python tools/validate_builds.py` and `python tools/validate_knowledge.py` before committing.
```

- [ ] **Step 2: Create `CLAUDE.md`**

```markdown
@AGENTS.md
```

- [ ] **Step 3: Update `README.md`**

Replace:

````markdown
- Check your notes before opening a pull request:

  ```bash
  python tools/validate_builds.py
  ```
````

with:

````markdown
- Check your notes before opening a pull request:

  ```bash
  python tools/validate_builds.py
  python tools/validate_knowledge.py
  ```

### Knowledge base

`vault/Knowledge/` holds facts the builds rely on: what each item does, shared mechanics, and combos, conflicts and bugs. Every fact is marked `official`, `tested` or `claimed`, with its source.

- Add an item or mechanic with `python tools/kb_item.py "Facet of Hope"`. It copies the official text from Bungie's public manifest. No API key is needed; the first run downloads about 200 MB.
- After a game update, run `python tools/kb_item.py --refresh` to see which official text changed.
- The format is defined in [`docs/superpowers/specs/2026-12-11-knowledge-base-design.md`](docs/superpowers/specs/2026-12-11-knowledge-base-design.md), and [`AGENTS.md`](AGENTS.md) tells AI assistants how to use it.
````

- [ ] **Step 4: Commit**

```bash
git add AGENTS.md CLAUDE.md README.md
git commit -m "docs: tell AI assistants and contributors how to use the knowledge base

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 7: Final check and hand-off

- [ ] **Step 1: Run everything**

Run: `python -m unittest discover -s tests && python tools/validate_builds.py && python tools/validate_knowledge.py && git status --short`
Expected: 32 tests `OK`, `1/1 build notes valid`, `41/41 knowledge notes valid`, and a clean working tree.

- [ ] **Step 2: Walk the AI rules through the Titan build**

Follow `AGENTS.md` steps 1 to 3 by hand for `Stronghold Swordmaster`. `Resist stacks cancel Facet of Protection` must surface, because Stronghold provides Resist and the fragment is in the build.

- [ ] **Step 3: Ask the user before pushing**

The repo is shared. Do not push or open a pull request without the user's go-ahead. Never merge it.
