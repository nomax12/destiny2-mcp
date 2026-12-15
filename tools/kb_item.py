"""Create knowledge notes from Bungie's public manifest, or refresh their official text.

Design: docs/superpowers/specs/2026-12-11-knowledge-base-design.md
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import yaml

from validate_builds import FM_RE

ROOT = Path(__file__).resolve().parents[1]
KNOWLEDGE = ROOT / "vault/Knowledge"
CACHE = ROOT / "data/manifest"
BUNGIE = "https://www.bungie.net"
CLARITY = "https://database-clarity.github.io/Live-Clarity-Database"
CLARITY_CACHE = ROOT / "data/clarity"
CLARITY_CREDIT = ("Source: Clarity, community research (https://d2clarity.com). "
                  "Report errors to Clarity: https://d2clarity.com/discord")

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


def _get(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "destiny2-mcp"})
    with urllib.request.urlopen(request, timeout=600) as response:
        return response.read()


def _download(path: str) -> bytes:
    return _get(BUNGIE + path)


def _cache_ready(cache: Path) -> bool:
    return (cache / "version.txt").exists() and all((cache / f"{t}.json").exists() for t in TABLES)


def load_manifest(cache: Path = CACHE, *, offline: bool = False) -> dict[str, dict]:
    """Return the tables we need, downloading them only when Bungie's version changes."""
    version_file = cache / "version.txt"
    if offline:
        if not _cache_ready(cache):
            raise RuntimeError(f"No cached manifest found in {cache}; run without --offline first.")
        return {t: json.loads((cache / f"{t}.json").read_text(encoding="utf-8")) for t in TABLES}

    try:
        index = json.loads(_download("/Platform/Destiny2/Manifest/"))["Response"]
    except (urllib.error.URLError, TimeoutError) as exc:
        if _cache_ready(cache):
            print(f"Warning: could not reach Bungie ({exc}); using cached manifest.")
            return {t: json.loads((cache / f"{t}.json").read_text(encoding="utf-8")) for t in TABLES}
        raise

    cached = version_file.read_text(encoding="utf-8") if version_file.exists() else None
    if cached != index["version"]:
        print(f"Downloading manifest {index['version']} (about 200 MB)...")
        cache.mkdir(parents=True, exist_ok=True)
        for table in TABLES:
            data = _download(index["jsonWorldComponentContentPaths"]["en"][table])
            (cache / f"{table}.json").write_bytes(data)
        version_file.write_text(index["version"], encoding="utf-8")  # last, so a failed download is retried
    return {t: json.loads((cache / f"{t}.json").read_text(encoding="utf-8")) for t in TABLES}


# --- Clarity --------------------------------------------------------------
# Clarity's terms ask for credit, a feedback link, and only their latest data,
# so their text is looked up live and never copied into notes.


def load_clarity(cache: Path = CLARITY_CACHE, *, offline: bool = False) -> dict[str, dict]:
    """Return Clarity's descriptions, downloading them only when versions.json changes."""
    data_file, version_file = cache / "dim.json", cache / "version.txt"
    if not offline:
        try:
            version = str(json.loads(_get(CLARITY + "/versions.json"))["descriptions"])
            cached = version_file.read_text(encoding="utf-8") if version_file.exists() else None
            if cached != version or not data_file.exists():
                cache.mkdir(parents=True, exist_ok=True)
                data_file.write_bytes(_get(CLARITY + "/descriptions/dim.json"))
                version_file.write_text(version, encoding="utf-8")
        except (urllib.error.URLError, TimeoutError) as exc:
            if not data_file.exists():
                raise
            print(f"Warning: could not reach Clarity ({exc}); using cached copy.")
    elif not data_file.exists():
        raise RuntimeError(f"No cached Clarity data in {cache}; run without --offline first.")
    return json.loads(data_file.read_text(encoding="utf-8"))


def clarity_text(entry: dict) -> str:
    lines = []
    for block in entry.get("descriptions", {}).get("en", []):
        if "spacer" in (block.get("classNames") or []):
            lines.append("")
        else:
            lines.append("".join(part.get("text", "") for part in block.get("linesContent") or []).rstrip())
    return "\n".join(lines).strip()


def clarity_for(man: dict, clarity: dict, hashes: list[int]) -> list[tuple[str, str]]:
    """(name, text) of every Clarity entry for these hashes, their perks or their set bonuses."""
    keys = {str(h) for h in hashes}
    for h in hashes:
        item = man[ITEMS].get(str(h)) or {}
        keys |= {str(s.get("singleInitialItemHash")) for s in (item.get("sockets") or {}).get("socketEntries", [])}
        keys |= {str(p["sandboxPerkHash"]) for p in (man[SETS].get(str(h)) or {}).get("setPerks", [])}
    found = {}
    for key, entry in clarity.items():
        if key in keys or str(entry.get("itemHash")) in {str(h) for h in hashes}:
            text = clarity_text(entry)
            if text and text not in found.values():
                found[entry.get("name", key)] = text
    return list(found.items())


def show_clarity(man: dict, clarity: dict, name: str, hash_: int | None) -> int:
    entries = all_entries(man, name, hash_)
    if not entries:
        print(f"No manifest entry for '{name}'. Check the exact in-game name.")
        return 1
    found = clarity_for(man, clarity, [e.hash for e in entries])
    if not found:
        print(f"Clarity has nothing for '{name}'.")
        return 1
    for perk, text in found:
        print(f"## {perk}\n{text}\n")
    print(CLARITY_CREDIT)
    return 0


PERCENT_RE = re.compile(r"\d+(?:\.\d+)?%")


def clarity_mismatches(man: dict, clarity: dict, knowledge: Path) -> list[tuple[Path, str, list[str]]]:
    """Claimed facts with a percentage that Clarity's text for the same note never mentions.

    Note: matches numbers only, not what they describe, so a hit means "check this", not "wrong".
    """
    found = []
    for path in sorted(knowledge.rglob("*.md")):
        note = path.read_text(encoding="utf-8").replace("\r\n", "\n")
        hashes = note_hashes(note)
        texts = [text for _, text in clarity_for(man, clarity, hashes)] if hashes else []
        known = list(dict.fromkeys(PERCENT_RE.findall("\n".join(texts))))
        if not known:
            continue
        for line in note.splitlines():
            if not line.startswith("- [claimed") or "Clarity" in line:
                continue
            claimed = PERCENT_RE.findall(line.rsplit(" (", 1)[0])
            if claimed and not set(claimed) & set(known):
                found.append((path, line, known))
    return found


def check_clarity(man: dict, clarity: dict, knowledge: Path) -> int:
    found = clarity_mismatches(man, clarity, knowledge)
    for path, line, known in found:
        print(f"{path.stem}\n  fact:    {line.rsplit(' (', 1)[0][2:]}\n  Clarity: {' '.join(known)}")
    print(f"{len(found)} claimed facts to check against Clarity (python tools/kb_item.py --clarity \"<name>\")")
    return 0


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
        (".totems", "aspect"), (".trinkets", "fragment"),  # Stasis names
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
    match = FM_RE.match(text.replace("\r\n", "\n"))
    fm = (yaml.safe_load(match.group(1)) if match else None) or {}
    return list(fm.get("hashes") or ([fm["hash"]] if fm.get("hash") else []))


def replace_official(note: str, text: str) -> str:
    normalized = note.replace("\r\n", "\n")
    if len(OFFICIAL_RE.findall(normalized)) != 1:
        raise ValueError("expected exactly one official block")
    return OFFICIAL_RE.sub(lambda _: _official(text), normalized)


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
        note = path.read_text(encoding="utf-8").replace("\r\n", "\n")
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
        note = path.read_text(encoding="utf-8").replace("\r\n", "\n")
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
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--refresh", action="store_true", help="refresh every existing note")
    mode.add_argument("--clarity", action="store_true", help="print Clarity's community research for the name")
    mode.add_argument("--check-clarity", action="store_true",
                      help="list claimed facts whose percentages Clarity's text never mentions")
    parser.add_argument("--offline", action="store_true", help="use cached manifest without contacting Bungie")
    args = parser.parse_args(argv)
    if args.clarity and not args.name:
        parser.error("--clarity needs a name")
    if (args.refresh or args.check_clarity) and args.name:
        parser.error("do not pass a name with --refresh or --check-clarity")
    if not (args.refresh or args.check_clarity) and not args.name:
        parser.error("give a name, --refresh, or --check-clarity")
    man = load_manifest(offline=args.offline)
    if args.check_clarity:
        return check_clarity(man, load_clarity(offline=args.offline), KNOWLEDGE)
    if args.clarity:
        return show_clarity(man, load_clarity(offline=args.offline), args.name, args.hash)
    return refresh(man, KNOWLEDGE) if args.refresh else upsert(man, args.name, args.hash, KNOWLEDGE)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
