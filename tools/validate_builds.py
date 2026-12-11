"""Validate build notes against docs/superpowers/specs/2026-12-11-build-note-format-design.md."""

from __future__ import annotations

import datetime
import re
from typing import Any

import yaml

CLASSES = {"Titan", "Hunter", "Warlock"}
STATUSES = {"draft", "tested", "outdated"}
FM_REQUIRED = ("type", "class", "subclass", "exotic_armor", "activity", "artifact", "status", "created")
STATS = {"Weapons", "Health", "Class", "Grenade", "Super", "Melee"}
ARMOR_SLOTS = ("helmet", "gauntlets", "chest", "legs", "class")
ABILITIES = ("super", "class_ability", "movement", "melee", "grenade")
WEAPON_SLOTS = ("kinetic", "energy", "power")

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
    errors += _check_block(block, fm)
    return errors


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
