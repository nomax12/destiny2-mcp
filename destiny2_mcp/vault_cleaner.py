"""Vault cleaner, duplicate roll finder, and low-stat armor analyzer."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from .config import (
    ARMOR_BUCKET_HASHES,
    BUCKET_HASHES,
    BUCKET_NAMES,
    CLASS_NAMES,
    DAMAGE_TYPE_NAMES,
    WEAPON_BUCKET_HASHES,
)
from .stats import armor_stat_total, extract_item_stats, get_stats_map

VAULT_CAPACITY = 700
ITEM_STATE_LOCKED = 1


def _extract_perk_names(
    item_instance_id: str,
    sockets_map: dict[str, Any],
    manifest: Any,
) -> list[str]:
    if not item_instance_id or item_instance_id not in sockets_map:
        return []
    raw_sockets = (sockets_map[item_instance_id] or {}).get("sockets") or []
    perks: list[str] = []
    for s in raw_sockets:
        if not s.get("isVisible", True) or not s.get("isEnabled", True):
            continue
        plug_hash = s.get("plugHash")
        if not plug_hash:
            continue
        defn = manifest.get_item(int(plug_hash)) or {}
        name = (defn.get("name") or "").strip()
        if not name:
            continue
        # Skip cosmetic/shader/tracker/empty sockets to keep duplicate comparisons readable
        disp = (defn.get("itemTypeDisplayName") or "").lower()
        if any(skip in disp for skip in ("shader", "ornament", "tracker", "momento", "memento")):
            continue
        perks.append(name)
    return perks[:8]


def analyze_vault(
    profile: dict[str, Any],
    manifest: Any,
    *,
    category: str = "all",
    min_duplicates: int = 2,
    low_stat_threshold: int = 60,
    include_characters: bool = True,
    limit: int = 25,
) -> dict[str, Any]:
    """Analyze Vault usage, find duplicate weapon/armor rolls, and flag low-stat armor.

    Args:
        category: 'all', 'weapons', or 'armor'.
        min_duplicates: Minimum copies to be reported as a duplicate group (default 2).
        low_stat_threshold: Flag unlocked non-class-item legendary armor below this total stat roll.
        include_characters: Include items on characters when detecting duplicates.
        limit: Max duplicate groups and low-stat armor entries to return.
    """
    chars = (profile.get("characters") or {}).get("data") or {}
    instances = ((profile.get("itemComponents") or {}).get("instances") or {}).get("data") or {}
    sockets_map = ((profile.get("itemComponents") or {}).get("sockets") or {}).get("data") or {}
    stats_map = get_stats_map(profile)

    char_labels = {
        cid: CLASS_NAMES.get(int(c.get("classType", 3)), "Unknown")
        for cid, c in chars.items()
    }

    vault_items = ((profile.get("profileInventory") or {}).get("data") or {}).get("items", [])
    vault_count = len(vault_items)

    entries: list[tuple[dict[str, Any], str, str | None, bool]] = [
        (it, "vault", None, False) for it in vault_items
    ]
    if include_characters:
        for cid, cdata in ((profile.get("characterEquipment") or {}).get("data") or {}).items():
            for it in cdata.get("items", []):
                entries.append((it, f"{char_labels.get(cid, cid)} (equipped)", cid, True))
        for cid, cdata in ((profile.get("characterInventories") or {}).get("data") or {}).items():
            for it in cdata.get("items", []):
                is_pm = int(it.get("bucketHash", 0)) == BUCKET_HASHES["postmaster"]
                loc = f"{char_labels.get(cid, cid)} ({'postmaster' if is_pm else 'inventory'})"
                entries.append((it, loc, cid, False))

    cat = category.strip().lower()
    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    low_stat_armor: list[dict[str, Any]] = []
    weapon_count = 0
    armor_count = 0

    for item, loc, cid, is_equipped in entries:
        inst_id = str(item.get("itemInstanceId") or "")
        if not inst_id:
            continue
        item_hash = int(item["itemHash"])
        defn = manifest.get_item(item_hash)
        if not defn:
            continue

        bucket_hash = int(defn.get("bucketTypeHash") or item.get("bucketHash") or 0)
        is_weapon = bucket_hash in WEAPON_BUCKET_HASHES
        is_armor = bucket_hash in ARMOR_BUCKET_HASHES
        if not is_weapon and not is_armor:
            continue

        if loc == "vault":
            if is_weapon:
                weapon_count += 1
            elif is_armor:
                armor_count += 1

        if cat == "weapons" and not is_weapon:
            continue
        if cat == "armor" and not is_armor:
            continue

        name = defn.get("name") or f"Unknown ({item_hash})"
        slot = BUCKET_NAMES.get(bucket_hash, "")
        tier = defn.get("tierTypeName") or ""
        locked = bool(int(item.get("state", 0)) & ITEM_STATE_LOCKED)
        inst = instances.get(inst_id) or {}
        power = (inst.get("primaryStat") or {}).get("value")

        copy_info: dict[str, Any] = {
            "name": name,
            "slot": slot,
            "category": "weapon" if is_weapon else "armor",
            "tier": tier,
            "class": CLASS_NAMES.get(int(defn.get("classType", 3)), "Any"),
            "power": power,
            "locked": locked,
            "location": loc,
            "characterId": cid,
            "equipped": is_equipped,
            "itemInstanceId": inst_id,
            "itemHash": item_hash,
        }

        if is_weapon:
            copy_info["damageType"] = DAMAGE_TYPE_NAMES.get(
                int(inst.get("damageType") or defn.get("defaultDamageType") or 0), "None"
            )
            copy_info["perks"] = _extract_perk_names(inst_id, sockets_map, manifest)
        else:
            stats = extract_item_stats(inst_id, stats_map, manifest, armor_only=True)
            total = armor_stat_total(stats)
            copy_info["stats"] = stats
            copy_info["statTotal"] = total

            # Flag low-stat legendary armor (ignore class items which historically had 0 base stats,
            # though Armor 3.0 class items have stats; only flag when total > 0 and < threshold)
            if (
                low_stat_threshold > 0
                and tier.lower() == "legendary"
                and not is_equipped
                and not locked
                and 0 < total < low_stat_threshold
            ):
                low_stat_armor.append(copy_info)

        groups[(name.lower(), slot)].append(copy_info)

    duplicate_groups: list[dict[str, Any]] = []
    for (_, slot), copies in groups.items():
        if len(copies) < min_duplicates:
            continue
        copies.sort(
            key=lambda c: (c.get("locked", False), c.get("statTotal") or 0, c.get("power") or 0),
            reverse=True,
        )
        duplicate_groups.append(
            {
                "name": copies[0]["name"],
                "slot": slot,
                "category": copies[0]["category"],
                "tier": copies[0]["tier"],
                "count": len(copies),
                "lockedCount": sum(1 for c in copies if c["locked"]),
                "copies": copies,
            }
        )

    duplicate_groups.sort(key=lambda g: (g["count"], g["name"]), reverse=True)
    low_stat_armor.sort(key=lambda a: (a["statTotal"], a.get("power") or 0))

    return {
        "vaultUsage": {
            "used": vault_count,
            "capacity": VAULT_CAPACITY,
            "free": max(0, VAULT_CAPACITY - vault_count),
            "weaponsInVault": weapon_count,
            "armorInVault": armor_count,
        },
        "duplicateGroupCount": len(duplicate_groups),
        "duplicateGroups": duplicate_groups[:limit],
        "lowStatArmorThreshold": low_stat_threshold,
        "lowStatArmorCount": len(low_stat_armor),
        "lowStatArmor": low_stat_armor[:limit],
    }
