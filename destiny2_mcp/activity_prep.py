"""Champion counter & dungeon/endgame activity prep checker."""

from __future__ import annotations

from typing import Any

from .config import (
    ARMOR_BUCKET_HASHES,
    BUCKET_NAMES,
    CLASS_NAMES,
    DAMAGE_TYPE_NAMES,
    WEAPON_BUCKET_HASHES,
)
from .stats import extract_item_stats, get_stats_map, sum_armor_stats

CHAMPION_TYPES = ("Barrier", "Overload", "Unstoppable")

# Bungie DestinyBreakerType enum on DestinyInventoryItemDefinition
BREAKER_TYPE_TO_CHAMPION = {
    1: "Barrier",
    2: "Overload",
    3: "Unstoppable",
}

# Text markers in weapon/perk/artifact descriptions
CHAMPION_TEXT_MARKERS: dict[str, tuple[str, ...]] = {
    "Barrier": ("anti-barrier", "barrier champion", "pierce barrier"),
    "Overload": ("overload champion", "disrupts combatants", "strong against overload"),
    "Unstoppable": ("unstoppable champion", "staggers unshielded", "strong against unstoppable"),
}

# Subclass verb keywords that stun champions in Destiny 2
SUBCLASS_VERB_TO_CHAMPION: dict[str, tuple[str, ...]] = {
    "Barrier": ("radiant", "volatile rounds", "unraveling rounds"),
    "Overload": ("jolt", "suppress", "slow"),
    "Unstoppable": ("ignition", "ignite", "blind", "shatter", "suspend"),
}

RESIST_MOD_KEYWORDS = (
    "damage resistance",
    "concussive dampener",
    "sniper damage",
    "melee damage",
    "arc resistance",
    "solar resistance",
    "void resistance",
    "stasis resistance",
    "strand resistance",
)

SUSTAIN_MOD_KEYWORDS = (
    "siphon",
    "recuperation",
    "better already",
    "heavy handed",
    "firepower",
)


def _detect_champions_in_text(text: str, markers: dict[str, tuple[str, ...]]) -> list[str]:
    low = text.lower()
    found: list[str] = []
    for champ, phrases in markers.items():
        if any(p in low for p in phrases):
            found.append(champ)
    return found


def check_champion_and_dungeon_prep(
    profile: dict[str, Any],
    manifest: Any,
    *,
    character_id: str,
    required_champions: list[str] | None = None,
    activity_surge: str = "",
    activity_name: str = "",
) -> dict[str, Any]:
    """Inspect a character's equipped loadout for Champion counters, surge alignment, and dungeon survivability."""
    chars = (profile.get("characters") or {}).get("data") or {}
    cdata = chars.get(character_id) or {}
    char_class = CLASS_NAMES.get(int(cdata.get("classType", 3)), "Unknown")

    eq_items = (
        ((profile.get("characterEquipment") or {}).get("data") or {})
        .get(character_id, {})
        .get("items", [])
    )
    instances = ((profile.get("itemComponents") or {}).get("instances") or {}).get("data") or {}
    sockets_map = ((profile.get("itemComponents") or {}).get("sockets") or {}).get("data") or {}
    stats_map = get_stats_map(profile)

    sources: dict[str, list[dict[str, str]]] = {c: [] for c in CHAMPION_TYPES}
    seen_source: set[tuple[str, str, str]] = set()

    def _add_source(champ: str, source_name: str, source_type: str, detail: str) -> None:
        sig = (champ, source_name, detail)
        if sig not in seen_source:
            seen_source.add(sig)
            sources[champ].append(
                {"source": source_name, "sourceType": source_type, "detail": detail}
            )

    weapon_elements: list[dict[str, Any]] = []
    subclass_name = ""
    subclass_element = "None"
    chest_resist_mods: list[str] = []
    sustain_mods: list[str] = []
    armor_stat_list: list[dict[str, int]] = []
    has_power_weapon = False

    for item in eq_items:
        item_hash = int(item["itemHash"])
        inst_id = str(item.get("itemInstanceId") or "")
        bucket_hash = int(item.get("bucketHash", 0))
        slot = BUCKET_NAMES.get(bucket_hash, "")
        defn = manifest.get_item(item_hash) or {}
        item_name = defn.get("name") or f"Unknown ({item_hash})"
        inst = instances.get(inst_id) or {}
        dmg = DAMAGE_TYPE_NAMES.get(
            int(inst.get("damageType") or defn.get("defaultDamageType") or 0), "None"
        )

        # 1. Intrinsic breakerType on the item itself
        breaker = int(defn.get("breakerType") or 0)
        if breaker in BREAKER_TYPE_TO_CHAMPION:
            _add_source(
                BREAKER_TYPE_TO_CHAMPION[breaker],
                item_name,
                "weapon_intrinsic",
                f"Intrinsic Anti-{BREAKER_TYPE_TO_CHAMPION[breaker]}",
            )

        # 2. Item description check
        desc = defn.get("description") or ""
        for champ in _detect_champions_in_text(desc, CHAMPION_TEXT_MARKERS):
            _add_source(champ, item_name, "item_description", item_name)

        if bucket_hash in WEAPON_BUCKET_HASHES:
            if slot == "power":
                has_power_weapon = True
            weapon_elements.append(
                {
                    "slot": slot,
                    "name": item_name,
                    "damageType": dmg,
                    "power": (inst.get("primaryStat") or {}).get("value"),
                }
            )
        elif slot == "subclass":
            subclass_name = item_name
            subclass_element = dmg
        elif bucket_hash in ARMOR_BUCKET_HASHES:
            stats = extract_item_stats(inst_id, stats_map, manifest, armor_only=True)
            if stats:
                armor_stat_list.append(stats)

        # 3. Inspect active sockets (perks, mods, aspects, fragments, artifact perks)
        raw_sockets = (sockets_map.get(inst_id) or {}).get("sockets") or []
        for s in raw_sockets:
            if not s.get("isVisible", True) or not s.get("isEnabled", True):
                continue
            plug_hash = s.get("plugHash")
            if not plug_hash:
                continue
            pdef = manifest.get_item(int(plug_hash)) or {}
            pname = (pdef.get("name") or "").strip()
            pdesc = (pdef.get("description") or "").strip()
            combined = f"{pname} {pdesc}"

            for champ in _detect_champions_in_text(combined, CHAMPION_TEXT_MARKERS):
                _add_source(champ, item_name, "perk_or_artifact", pname)

            if slot == "subclass":
                for champ in _detect_champions_in_text(combined, SUBCLASS_VERB_TO_CHAMPION):
                    _add_source(champ, item_name, "subclass_verb", pname)

            if slot == "chest" and any(k in pname.lower() for k in RESIST_MOD_KEYWORDS):
                chest_resist_mods.append(pname)
            if bucket_hash in ARMOR_BUCKET_HASHES and any(k in pname.lower() for k in SUSTAIN_MOD_KEYWORDS):
                sustain_mods.append(pname)

    # Normalize requested champions
    if required_champions:
        req = []
        for rc in required_champions:
            norm = rc.strip().capitalize()
            if norm in CHAMPION_TYPES and norm not in req:
                req.append(norm)
    else:
        req = list(CHAMPION_TYPES)

    covered = [c for c in req if sources[c]]
    missing = [c for c in req if not sources[c]]

    # Surge alignment check
    surge_report: dict[str, Any] | None = None
    surge_clean = activity_surge.strip().lower()
    if surge_clean:
        matching_weapons = [w["name"] for w in weapon_elements if w["damageType"].lower() == surge_clean]
        subclass_matches = (
            subclass_element.lower() == surge_clean
            or surge_clean in subclass_name.lower()
            or "prismatic" in subclass_name.lower()
        )
        surge_report = {
            "activitySurge": activity_surge.strip().capitalize(),
            "subclassMatches": subclass_matches,
            "matchingWeapons": matching_weapons,
            "aligned": bool(matching_weapons) or subclass_matches,
        }

    warnings: list[str] = []
    if missing:
        warnings.append(f"Missing Champion counter(s): {', '.join(missing)}.")
    if not chest_resist_mods:
        warnings.append("No chest damage resistance mods detected (consider Elemental Resist or Concussive Dampener).")
    if not sustain_mods:
        warnings.append("No Orb generation or healing mods detected (e.g., Siphon, Recuperation, Heavy Handed).")
    if not has_power_weapon:
        warnings.append("No Power/Heavy weapon equipped.")
    if surge_report and not surge_report["aligned"]:
        warnings.append(
            f"Equipped weapons and subclass do not match the {surge_report['activitySurge']} surge."
        )

    return {
        "activity": activity_name or "General Endgame / Dungeon",
        "characterId": character_id,
        "class": char_class,
        "light": cdata.get("light"),
        "subclass": subclass_name,
        "ready": len(missing) == 0 and bool(chest_resist_mods),
        "champions": {
            "required": req,
            "covered": covered,
            "missing": missing,
            "sources": sources,
        },
        "surgeAlignment": surge_report,
        "survivability": {
            "chestResistMods": chest_resist_mods,
            "sustainAndOrbMods": sustain_mods,
            "armorStatTotals": sum_armor_stats(armor_stat_list),
        },
        "equippedWeapons": weapon_elements,
        "warnings": warnings,
    }
