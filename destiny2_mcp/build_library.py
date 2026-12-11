"""Load, search, and check Obsidian build notes against a player's Destiny 2 inventory."""

from __future__ import annotations

import datetime
import re
from pathlib import Path
from typing import Any

import yaml

from .config import (
    ARMOR_BUCKET_HASHES,
    BUCKET_HASHES,
    BUCKET_NAMES,
    CLASS_NAMES,
    DEFAULT_BUILDS_DIR,
)
from .stats import armor_stat_total, extract_item_stats, get_stats_map

FM_RE = re.compile(r"\A---\n(.*?)\n---\n", re.S)
BLOCK_RE = re.compile(r"^```yaml d2-build\n(.*?)^```", re.S | re.M)
WIKILINK_RE = re.compile(r"^\[\[([^\]|]+)(?:\|[^\]]+)?\]\]$")
SECTION_RE = re.compile(r"^##\s+(.+?)\s*$", re.M)

WEAPON_SLOTS = ("kinetic", "energy", "power")
ARMOR_SLOTS = ("helmet", "gauntlets", "chest", "legs", "class")


def _strip_wikilink(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    m = WIKILINK_RE.match(text)
    return m.group(1).strip() if m else text


def _json_safe(obj: Any) -> Any:
    """Recursively convert YAML-loaded values (like datetime.date) into JSON-serializable types."""
    if isinstance(obj, (datetime.date, datetime.datetime)):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {str(k): _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_json_safe(v) for v in obj]
    return obj


def _extract_prose_sections(body: str) -> dict[str, str]:
    """Extract markdown H2 sections after the d2-build block."""
    # Strip the d2-build block so headers inside code fences aren't matched
    cleaned = BLOCK_RE.sub("", body)
    matches = list(SECTION_RE.finditer(cleaned))
    sections: dict[str, str] = {}
    for idx, m in enumerate(matches):
        heading = m.group(1).strip()
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(cleaned)
        sections[heading] = cleaned[start:end].strip()
    return sections


def _extract_summary(body: str) -> str:
    """Extract the intro summary lines between the H1 title and the d2-build block."""
    block_match = BLOCK_RE.search(body)
    prefix = body[: block_match.start()] if block_match else body
    lines = []
    for line in prefix.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith(">"):
            continue
        lines.append(stripped)
    return " ".join(lines)


def parse_build_note(path: Path, *, root_dir: Path | None = None) -> dict[str, Any]:
    """Parse an Obsidian build note into structured frontmatter, d2-build data, and prose."""
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    fm_match = FM_RE.match(text)
    if not fm_match:
        raise ValueError(f"Build note '{path}' is missing YAML frontmatter.")

    fm = yaml.safe_load(fm_match.group(1))
    if not isinstance(fm, dict):
        raise ValueError(f"Build note '{path}' has invalid frontmatter.")

    body = text[fm_match.end() :]
    blocks = BLOCK_RE.findall(body)
    if len(blocks) != 1:
        raise ValueError(
            f"Build note '{path}' must contain exactly one 'yaml d2-build' block (found {len(blocks)})."
        )

    block = yaml.safe_load(blocks[0])
    if not isinstance(block, dict):
        raise ValueError(f"Build note '{path}' has an invalid d2-build YAML block.")

    rel_path = str(path.relative_to(root_dir)) if root_dir and path.is_relative_to(root_dir) else str(path)

    return {
        "name": path.stem,
        "path": rel_path,
        "summary": _extract_summary(body),
        "frontmatter": _json_safe(fm),
        "build": _json_safe(block),
        "sections": _extract_prose_sections(body),
    }


def summarize_build_note(parsed: dict[str, Any]) -> dict[str, Any]:
    """Return a compact summary suitable for listing builds."""
    fm = parsed["frontmatter"]
    return {
        "name": parsed["name"],
        "path": parsed["path"],
        "class": fm.get("class") or "",
        "subclass": _strip_wikilink(fm.get("subclass")),
        "exoticArmor": _strip_wikilink(fm.get("exotic_armor")),
        "exoticWeapon": _strip_wikilink(fm.get("exotic_weapon")),
        "armorSet": _strip_wikilink(fm.get("armor_set")),
        "activity": fm.get("activity") or [],
        "tags": fm.get("tags") or [],
        "artifact": fm.get("artifact") or "",
        "status": fm.get("status") or "",
        "author": fm.get("author") or "",
        "created": fm.get("created") or "",
        "source": fm.get("source") or "",
        "summary": parsed.get("summary") or "",
    }


def list_builds(
    builds_dir: Path | str | None = None,
    *,
    class_filter: str = "",
    activity: str = "",
    tag: str = "",
    status: str = "",
) -> list[dict[str, Any]]:
    """List and optionally filter all build notes under vault/Builds."""
    root = Path(builds_dir) if builds_dir else DEFAULT_BUILDS_DIR
    if not root.exists():
        return []

    q_class = class_filter.strip().lower()
    q_act = activity.strip().lower()
    q_tag = tag.strip().lower()
    q_status = status.strip().lower()

    results: list[dict[str, Any]] = []
    for path in sorted(root.rglob("*.md")):
        try:
            parsed = parse_build_note(path, root_dir=root)
        except Exception:
            continue
        summary = summarize_build_note(parsed)

        if q_class and q_class != summary["class"].lower():
            continue
        if q_status and q_status != summary["status"].lower():
            continue
        if q_act and not any(q_act in str(a).lower() for a in summary["activity"]):
            continue
        if q_tag and not any(q_tag in str(t).lower() for t in summary["tags"]):
            continue

        results.append(summary)

    return results


def find_build(name_or_path: str, builds_dir: Path | str | None = None) -> dict[str, Any] | None:
    """Find a build note by exact name, relative path, or partial name match."""
    root = Path(builds_dir) if builds_dir else DEFAULT_BUILDS_DIR
    if not root.exists():
        return None

    q = name_or_path.strip().lower()
    if not q:
        return None

    candidates = sorted(root.rglob("*.md"))
    # 1. Exact stem or relative path match
    for path in candidates:
        rel = str(path.relative_to(root)).lower()
        if path.stem.lower() == q or rel == q or rel.removesuffix(".md") == q:
            return parse_build_note(path, root_dir=root)

    # 2. Substring match on stem or relative path
    for path in candidates:
        rel = str(path.relative_to(root)).lower()
        if q in path.stem.lower() or q in rel:
            return parse_build_note(path, root_dir=root)

    return None


def _index_account_inventory(
    profile: dict[str, Any],
    manifest: Any,
    *,
    class_type: int,
) -> list[dict[str, Any]]:
    """Flatten all owned items (vault, character equipment, character inventories) usable by class_type."""
    chars = (profile.get("characters") or {}).get("data") or {}
    instances = ((profile.get("itemComponents") or {}).get("instances") or {}).get("data") or {}
    stats_map = get_stats_map(profile)

    char_labels = {
        cid: CLASS_NAMES.get(int(c.get("classType", 3)), "Unknown")
        for cid, c in chars.items()
    }

    raw_entries: list[tuple[dict[str, Any], str, str | None, bool]] = []
    for item in ((profile.get("profileInventory") or {}).get("data") or {}).get("items", []):
        raw_entries.append((item, "vault", None, False))
    for cid, cdata in ((profile.get("characterEquipment") or {}).get("data") or {}).items():
        for item in cdata.get("items", []):
            raw_entries.append((item, f"{char_labels.get(cid, cid)} (equipped)", cid, True))
    for cid, cdata in ((profile.get("characterInventories") or {}).get("data") or {}).items():
        for item in cdata.get("items", []):
            is_pm = int(item.get("bucketHash", 0)) == BUCKET_HASHES["postmaster"]
            loc = f"{char_labels.get(cid, cid)} ({'postmaster' if is_pm else 'inventory'})"
            raw_entries.append((item, loc, cid, False))

    indexed: list[dict[str, Any]] = []
    for item, loc, cid, is_equipped in raw_entries:
        item_hash = int(item["itemHash"])
        defn = manifest.get_item(item_hash)
        if not defn:
            continue

        item_class = int(defn.get("classType", 3))
        if item_class != 3 and item_class != class_type:
            continue

        inst_id = str(item.get("itemInstanceId") or "")
        bucket_hash = int(defn.get("bucketTypeHash") or item.get("bucketHash") or 0)
        slot_name = BUCKET_NAMES.get(bucket_hash, "")
        inst = instances.get(inst_id) or {}
        power = (inst.get("primaryStat") or {}).get("value")

        entry: dict[str, Any] = {
            "name": defn.get("name", ""),
            "nameLower": (defn.get("name") or "").lower(),
            "itemHash": item_hash,
            "itemInstanceId": inst_id,
            "slot": slot_name,
            "bucketHash": bucket_hash,
            "tier": defn.get("tierTypeName", ""),
            "power": power,
            "location": loc,
            "characterId": cid,
            "equipped": is_equipped,
        }
        if bucket_hash in ARMOR_BUCKET_HASHES and inst_id:
            stats = extract_item_stats(inst_id, stats_map, manifest, armor_only=True)
            entry["stats"] = stats
            entry["statTotal"] = armor_stat_total(stats)

        indexed.append(entry)
    return indexed


def _find_owned_matches(
    owned: list[dict[str, Any]],
    *,
    item_hash: int | None = None,
    name: str = "",
    slot: str = "",
) -> list[dict[str, Any]]:
    """Find owned items matching by hash first, falling back to exact case-insensitive name."""
    matches: list[dict[str, Any]] = []
    if item_hash is not None:
        matches = [
            it
            for it in owned
            if it["itemHash"] == int(item_hash) and (not slot or it["slot"] == slot)
        ]
    if not matches and name:
        target = name.strip().lower()
        matches = [
            it
            for it in owned
            if it["nameLower"] == target and (not slot or it["slot"] == slot)
        ]

    # Sort best candidates first (highest statTotal for armor, then highest power)
    matches.sort(key=lambda x: (x.get("statTotal") or 0, x.get("power") or 0), reverse=True)
    return matches


def _compact_owned(item: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "name": item["name"],
        "itemHash": item["itemHash"],
        "itemInstanceId": item["itemInstanceId"],
        "slot": item["slot"],
        "power": item["power"],
        "location": item["location"],
    }
    if "stats" in item:
        out["statTotal"] = item["statTotal"]
        out["stats"] = item["stats"]
    return out


def check_build_against_inventory(
    parsed_build: dict[str, Any],
    profile: dict[str, Any],
    manifest: Any,
    *,
    character_id: str,
    class_type: int,
) -> dict[str, Any]:
    """Compare a parsed build note against a player's owned items and report readiness & substitutions."""
    block = parsed_build["build"]
    build_class = str(block.get("class") or "")
    char_class = CLASS_NAMES.get(class_type, "Unknown")
    class_mismatch = bool(build_class and build_class.lower() != char_class.lower())

    owned = _index_account_inventory(profile, manifest, class_type=class_type)

    matched: list[dict[str, Any]] = []
    substitutions: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []

    def _check_piece(slot_label: str, entry: dict[str, Any], expected_slot: str = "") -> None:
        name = str(entry.get("name") or "")
        item_hash = entry.get("hash")
        core = bool(entry.get("core", False))
        role = str(entry.get("role") or "")
        alts = entry.get("alts") or []

        hits = _find_owned_matches(
            owned,
            item_hash=int(item_hash) if item_hash is not None else None,
            name=name,
            slot=expected_slot,
        )
        if hits:
            matched.append(
                {
                    "slot": slot_label,
                    "requested": name,
                    "core": core,
                    "role": role,
                    "ownedCount": len(hits),
                    "bestMatch": _compact_owned(hits[0]),
                }
            )
            return

        # Try ranked alts
        for alt in alts:
            alt_name = str(alt).strip()
            alt_hits = _find_owned_matches(owned, name=alt_name, slot=expected_slot)
            if alt_hits:
                substitutions.append(
                    {
                        "slot": slot_label,
                        "requested": name,
                        "core": core,
                        "role": role,
                        "substitutedWith": alt_name,
                        "ownedCount": len(alt_hits),
                        "bestMatch": _compact_owned(alt_hits[0]),
                    }
                )
                return

        missing.append(
            {
                "slot": slot_label,
                "requested": name,
                "hash": item_hash,
                "core": core,
                "role": role,
                "alts": alts,
            }
        )

    # 1. Subclass
    sub = block.get("subclass") or {}
    if sub.get("name"):
        _check_piece(
            "subclass",
            {"name": sub.get("name"), "hash": sub.get("hash"), "core": True, "role": "build subclass"},
            expected_slot="subclass",
        )

    # 2. Weapons
    weapons = block.get("weapons") or {}
    for wslot in WEAPON_SLOTS:
        if isinstance(weapons.get(wslot), dict):
            _check_piece(f"weapons.{wslot}", weapons[wslot], expected_slot=wslot)

    # 3. Exotic armor
    armor = block.get("armor") or {}
    exotic = armor.get("exotic")
    if isinstance(exotic, dict):
        exotic_slot = str(exotic.get("slot") or "")
        _check_piece(f"armor.exotic ({exotic_slot})", exotic, expected_slot=exotic_slot)

    # 4. Armor set coverage (if build specifies an armor set bonus)
    armor_set_status: dict[str, Any] | None = None
    armor_set = armor.get("set")
    if isinstance(armor_set, dict) and armor_set.get("name"):
        set_name = str(armor_set["name"])
        needed = int(armor_set.get("pieces_needed") or 0)
        pieces_cfg = armor.get("pieces") or {}
        exotic_slot = str((exotic or {}).get("slot") or "")
        owned_slots: dict[str, dict[str, Any]] = {}
        missing_slots: list[str] = []

        for aslot in ARMOR_SLOTS:
            if aslot == exotic_slot:
                continue
            piece_cfg = pieces_cfg.get(aslot) or {}
            piece_hash = piece_cfg.get("hash")
            piece_name = str(piece_cfg.get("name") or "")
            # Match by piece hash/name, or by armor set name prefix in that slot
            hits = _find_owned_matches(
                owned,
                item_hash=int(piece_hash) if piece_hash is not None else None,
                name=piece_name,
                slot=aslot,
            )
            if not hits:
                hits = [
                    it
                    for it in owned
                    if it["slot"] == aslot and set_name.lower() in it["nameLower"]
                ]
                hits.sort(key=lambda x: (x.get("statTotal") or 0, x.get("power") or 0), reverse=True)
            if hits:
                owned_slots[aslot] = _compact_owned(hits[0])
            else:
                missing_slots.append(aslot)

        armor_set_status = {
            "name": set_name,
            "piecesNeeded": needed,
            "ownedSlotsCount": len(owned_slots),
            "meetsRequirement": len(owned_slots) >= needed,
            "core": bool(armor_set.get("core", False)),
            "role": armor_set.get("role") or "",
            "ownedBySlot": owned_slots,
            "missingSlots": missing_slots,
        }

    missing_core = [m for m in missing if m["core"]]
    if armor_set_status and armor_set_status["core"] and not armor_set_status["meetsRequirement"]:
        set_core_blocked = True
    else:
        set_core_blocked = False

    ready = not class_mismatch and not missing_core and not set_core_blocked

    return {
        "build": parsed_build["name"],
        "path": parsed_build["path"],
        "buildClass": build_class,
        "characterId": character_id,
        "characterClass": char_class,
        "classMismatch": class_mismatch,
        "ready": ready,
        "missingCoreCount": len(missing_core),
        "matched": matched,
        "substitutions": substitutions,
        "missing": missing,
        "armorSetStatus": armor_set_status,
        "statGoals": block.get("stats") or {},
        "artifact": block.get("artifact") or {},
    }
