"""Helpers for extracting and aggregating Destiny 2 ItemStats (component 304)."""

from __future__ import annotations

from typing import Any

from .config import ARMOR_BUCKET_HASHES, BUCKET_HASHES, BUCKET_NAMES, CLASS_NAMES

# Bungie profile component ID for ItemStats
ITEM_STATS_COMPONENT = 304

# Canonical armor stat hashes (Bungie kept the same 6 stat hashes across Armor 2.0 -> 3.0;
# the manifest supplies the live display names, e.g. Weapons/Health/Class/Grenade/Super/Melee).
ARMOR_STAT_HASHES = (
    2996146975,  # Weapons (formerly Mobility)
    392767087,   # Health (formerly Resilience)
    1943323491,  # Class (formerly Recovery)
    1735777505,  # Grenade (formerly Discipline)
    144602215,   # Super (formerly Intellect)
    4244567218,  # Melee (formerly Strength)
)

ARMOR_STAT_HASH_SET = set(ARMOR_STAT_HASHES)

# Recognised armor stat display names (Armor 3.0 + legacy names) for filtering/sorting
ARMOR_STAT_NAMES = {
    "Weapons",
    "Health",
    "Class",
    "Grenade",
    "Super",
    "Melee",
    "Mobility",
    "Resilience",
    "Recovery",
    "Discipline",
    "Intellect",
    "Strength",
}


def get_stats_map(profile: dict[str, Any]) -> dict[str, Any]:
    """Return the itemComponents.stats.data mapping from a Bungie profile response."""
    return ((profile.get("itemComponents") or {}).get("stats") or {}).get("data") or {}


def extract_item_stats(
    item_instance_id: str | None,
    stats_map: dict[str, Any],
    manifest: Any,
    *,
    armor_only: bool = False,
) -> dict[str, int]:
    """Extract {statName: value} for an item instance from component 304 data.

    When armor_only=True, restricts output to the 6 core armor stats in canonical order.
    """
    if not item_instance_id or item_instance_id not in stats_map:
        return {}

    raw_stats = (stats_map[item_instance_id] or {}).get("stats") or {}
    if not raw_stats:
        return {}

    parsed: dict[int, int] = {}
    for hash_key, stat_obj in raw_stats.items():
        if not isinstance(stat_obj, dict):
            continue
        stat_hash = int(stat_obj.get("statHash") or hash_key)
        value = stat_obj.get("value")
        if value is None:
            continue
        if armor_only and stat_hash not in ARMOR_STAT_HASH_SET:
            continue
        parsed[stat_hash] = int(value)

    ordered: dict[str, int] = {}
    if armor_only:
        for stat_hash in ARMOR_STAT_HASHES:
            if stat_hash in parsed:
                name = manifest.get_stat_name(stat_hash)
                ordered[name] = parsed[stat_hash]
    else:
        # Put canonical armor stats first if present, then remaining stats
        for stat_hash in ARMOR_STAT_HASHES:
            if stat_hash in parsed:
                ordered[manifest.get_stat_name(stat_hash)] = parsed.pop(stat_hash)
        for stat_hash, value in parsed.items():
            ordered[manifest.get_stat_name(stat_hash)] = value
    return ordered


def armor_stat_total(stats: dict[str, int]) -> int:
    """Sum the values of armor stats."""
    return sum(int(v) for v in stats.values())


def sum_armor_stats(stat_dicts: list[dict[str, int]]) -> dict[str, int]:
    """Aggregate armor stat totals across multiple armor pieces."""
    totals: dict[str, int] = {}
    for stats in stat_dicts:
        for name, value in stats.items():
            totals[name] = totals.get(name, 0) + int(value)
    return totals


def collect_character_armor(
    profile: dict[str, Any],
    manifest: Any,
    *,
    character_id: str,
    class_type: int,
    slot: str = "",
    include_vault: bool = True,
    min_total: int = 0,
    sort_by: str = "total",
    limit: int = 30,
) -> list[dict[str, Any]]:
    """Collect armor pieces usable by a character's class with ItemStats (component 304)."""
    chars = (profile.get("characters") or {}).get("data") or {}
    instances = ((profile.get("itemComponents") or {}).get("instances") or {}).get("data") or {}
    stats_map = get_stats_map(profile)

    char_labels = {
        cid: CLASS_NAMES.get(int(c.get("classType", 3)), "Unknown")
        for cid, c in chars.items()
    }

    entries: list[tuple[dict[str, Any], str, str | None, bool]] = []
    if include_vault:
        for item in ((profile.get("profileInventory") or {}).get("data") or {}).get("items", []):
            entries.append((item, "vault", None, False))
    for cid, cdata in ((profile.get("characterEquipment") or {}).get("data") or {}).items():
        for item in cdata.get("items", []):
            entries.append((item, f"{char_labels.get(cid, cid)} (equipped)", cid, True))
    for cid, cdata in ((profile.get("characterInventories") or {}).get("data") or {}).items():
        for item in cdata.get("items", []):
            is_pm = int(item.get("bucketHash", 0)) == BUCKET_HASHES["postmaster"]
            loc_str = f"{char_labels.get(cid, cid)} ({'postmaster' if is_pm else 'inventory'})"
            entries.append((item, loc_str, cid, False))

    q_slot = slot.strip().lower()
    results: list[dict[str, Any]] = []

    for item, loc_str, cid, is_equipped in entries:
        inst_id = str(item.get("itemInstanceId") or "")
        if not inst_id:
            continue
        item_hash = int(item["itemHash"])
        defn = manifest.get_item(item_hash)
        if not defn:
            continue

        bucket_hash = int(defn.get("bucketTypeHash") or item.get("bucketHash") or 0)
        if bucket_hash not in ARMOR_BUCKET_HASHES:
            continue

        item_class = int(defn.get("classType", 3))
        if item_class != 3 and item_class != class_type:
            continue

        slot_name = BUCKET_NAMES.get(bucket_hash, "")
        if q_slot and q_slot != slot_name:
            continue

        stats = extract_item_stats(inst_id, stats_map, manifest, armor_only=True)
        total = armor_stat_total(stats)
        if min_total and total < min_total:
            continue

        inst = instances.get(inst_id) or {}
        power = (inst.get("primaryStat") or {}).get("value")
        results.append(
            {
                "name": defn.get("name", f"Unknown ({item_hash})"),
                "slot": slot_name,
                "tier": defn.get("tierTypeName", ""),
                "power": power,
                "statTotal": total,
                "stats": stats,
                "location": loc_str,
                "characterId": cid,
                "equipped": is_equipped and cid == character_id,
                "itemInstanceId": inst_id,
                "itemHash": item_hash,
            }
        )

    sort_key_lower = sort_by.strip().lower()
    if sort_key_lower in ("", "total"):
        results.sort(key=lambda x: (x["statTotal"], x.get("power") or 0), reverse=True)
    else:
        def _stat_sort_key(piece: dict[str, Any]) -> tuple[int, int]:
            for k, v in piece["stats"].items():
                if k.lower() == sort_key_lower:
                    return (int(v), piece["statTotal"])
            return (0, piece["statTotal"])

        results.sort(key=_stat_sort_key, reverse=True)

    return results[:limit]
