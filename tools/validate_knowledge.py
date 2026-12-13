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
