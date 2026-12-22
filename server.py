"""Destiny 2 MCP Server — manage characters, vault, loadouts, and mods on the fly."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError

from destiny2_mcp.activity_prep import check_champion_and_dungeon_prep
from destiny2_mcp.build_library import (
    check_build_against_inventory,
    find_build,
    list_builds as list_vault_builds,
)
from destiny2_mcp.bungie_client import BungieClient
from destiny2_mcp.config import (
    ARMOR_BUCKET_HASHES,
    BUCKET_HASHES,
    BUCKET_NAMES,
    CLASS_NAMES,
    DAMAGE_TYPE_NAMES,
    load_settings,
)
from destiny2_mcp.dim_loadouts import (
    apply_dim_loadout,
    find_dim_loadout,
    load_dim_loadouts,
    summarize_dim_loadout,
)
from destiny2_mcp.fireteam import (
    TRANSITORY_COMPONENT,
    active_character,
    analyze_team,
    class_name,
    load_knowledge,
    party_members,
    privacy_notes,
    resolve_member,
    resolve_player,
)
from destiny2_mcp.manifest import ManifestStore
from destiny2_mcp.postmaster import (
    inspect_postmaster,
    rescue_postmaster as run_rescue_postmaster,
)
from destiny2_mcp.stats import (
    ITEM_STATS_COMPONENT,
    armor_stat_total,
    collect_character_armor,
    extract_item_stats,
    get_stats_map,
    sum_armor_stats,
)
from destiny2_mcp.vault_cleaner import analyze_vault
from destiny2_mcp.vendors import inspect_vendors


class DestinyServer(MCPServer):
    """Passes our own error messages to the assistant; the SDK hides any exception but ToolError."""

    async def call_tool(self, *args: Any, **kwargs: Any) -> Any:
        try:
            return await super().call_tool(*args, **kwargs)
        except UnexpectedToolError as exc:
            if isinstance(exc.__cause__, RuntimeError):
                raise ToolError(str(exc.__cause__)) from exc
            raise


mcp = DestinyServer("destiny2")

_settings = load_settings()
_client = BungieClient(_settings)
_manifest = ManifestStore(_settings.api_key)


def _json(data: Any) -> str:
    return json.dumps(data, indent=2)


async def _ensure_manifest() -> None:
    await _manifest.ensure_loaded(force=False)


async def _load_profile(components: list[int], player: str = "") -> dict[str, Any]:
    """Fetch your own profile, or a teammate's when player is given."""
    if player.strip().lower() in ("", "me", "self"):
        return await _client.get_profile(components)
    target = await resolve_player(_client, player)
    return await _client.get_player_profile(
        target["membershipType"], target["membershipId"], components
    )


async def _resolve_character(
    character: str, profile: dict[str, Any] | None = None
) -> tuple[str, dict[str, Any]]:
    """Resolve a class name ('titan', 'hunter', 'warlock') or characterId to (characterId, charData)."""
    if profile is None:
        profile = await _client.get_profile([200])
    chars: dict[str, dict[str, Any]] = (profile.get("characters") or {}).get("data") or {}
    if not chars:
        raise RuntimeError("No Destiny 2 characters found on this account.")

    q = character.strip().lower()
    # Direct ID match
    if character.strip() in chars:
        cid = character.strip()
        return cid, chars[cid]

    # Class name match
    for cid, cdata in chars.items():
        cname = CLASS_NAMES.get(int(cdata.get("classType", 3)), "").lower()
        if q == cname or q in cname:
            return cid, cdata

    # "latest" / "active" -> most recently played character
    if q in ("latest", "active", "current", "last"):
        latest_cid = max(chars.keys(), key=lambda c: chars[c].get("dateLastPlayed", ""))
        return latest_cid, chars[latest_cid]

    available = [
        f"{CLASS_NAMES.get(int(d.get('classType', 3)), 'Unknown')} ({cid})"
        for cid, d in chars.items()
    ]
    raise RuntimeError(f"Character '{character}' not found. Available: {', '.join(available)}")


def _extract_item_sockets(
    item_instance_id: str | None,
    sockets_map: dict[str, Any],
) -> list[dict[str, Any]]:
    if not item_instance_id or item_instance_id not in sockets_map:
        return []
    raw_sockets = sockets_map[item_instance_id].get("sockets") or []
    result = []
    for idx, s in enumerate(raw_sockets):
        plug_hash = s.get("plugHash")
        if not plug_hash:
            continue
        if not s.get("isVisible", True):
            continue
        plug_def = _manifest.get_item(int(plug_hash))
        plug_name = (plug_def or {}).get("name") or f"Plug({plug_hash})"
        plug_type = (plug_def or {}).get("itemTypeDisplayName") or ""
        result.append(
            {
                "socketIndex": idx,
                "plugHash": int(plug_hash),
                "name": plug_name,
                "type": plug_type,
                "isEnabled": s.get("isEnabled", True),
            }
        )
    return result


@mcp.tool()
async def get_characters() -> str:
    """List all Destiny 2 characters on the account (class, power level, characterId, last played)."""
    profile = await _client.get_profile([100, 200])
    chars = (profile.get("characters") or {}).get("data") or {}
    out = []
    for cid, c in chars.items():
        out.append(
            {
                "characterId": cid,
                "class": CLASS_NAMES.get(int(c.get("classType", 3)), "Unknown"),
                "classType": int(c.get("classType", 3)),
                "light": c.get("light"),
                "dateLastPlayed": c.get("dateLastPlayed"),
                "minutesPlayedTotal": c.get("minutesPlayedTotal"),
            }
        )
    out.sort(key=lambda x: x.get("dateLastPlayed") or "", reverse=True)
    return _json({"characters": out})


@mcp.tool()
async def get_equipped(character: str = "active", player: str = "") -> str:
    """Show all currently equipped gear, subclass, perks, mods, and armor stats on a character.

    Args:
        character: 'titan', 'hunter', 'warlock', 'active' (most recently played), or a characterId.
        player: Optional teammate to inspect instead of you: a fireteam member's name, or any full Bungie name (Name#1234).
    """
    await _ensure_manifest()
    profile = await _load_profile([200, 205, 300, ITEM_STATS_COMPONENT, 305], player)
    cid, cdata = await _resolve_character(character, profile=profile)

    eq_items = ((profile.get("characterEquipment") or {}).get("data") or {}).get(cid, {}).get(
        "items", []
    )
    instances = ((profile.get("itemComponents") or {}).get("instances") or {}).get("data") or {}
    sockets_map = ((profile.get("itemComponents") or {}).get("sockets") or {}).get("data") or {}
    stats_map = get_stats_map(profile)

    equipped = []
    armor_stat_list: list[dict[str, int]] = []
    for item in eq_items:
        item_hash = int(item["itemHash"])
        inst_id = str(item.get("itemInstanceId") or "")
        bucket_hash = int(item.get("bucketHash", 0))
        slot = BUCKET_NAMES.get(bucket_hash, str(bucket_hash))
        defn = _manifest.get_item(item_hash) or {}
        inst = instances.get(inst_id) or {}
        power = (inst.get("primaryStat") or {}).get("value")
        damage_type = DAMAGE_TYPE_NAMES.get(
            int(inst.get("damageType") or defn.get("defaultDamageType") or 0), "None"
        )
        is_armor = bucket_hash in ARMOR_BUCKET_HASHES
        item_stats = extract_item_stats(inst_id, stats_map, _manifest, armor_only=is_armor)
        entry: dict[str, Any] = {
            "slot": slot,
            "name": defn.get("name", f"Unknown ({item_hash})"),
            "tier": defn.get("tierTypeName", ""),
            "type": defn.get("itemTypeDisplayName", ""),
            "power": power,
            "damageType": damage_type,
            "itemHash": item_hash,
            "itemInstanceId": inst_id,
            "sockets": _extract_item_sockets(inst_id, sockets_map),
        }
        if item_stats:
            entry["stats"] = item_stats
            if is_armor:
                entry["statTotal"] = armor_stat_total(item_stats)
                armor_stat_list.append(item_stats)
        equipped.append(entry)

    return _json(
        {
            "characterId": cid,
            "class": CLASS_NAMES.get(int(cdata.get("classType", 3)), "Unknown"),
            "light": cdata.get("light"),
            "armorStatTotals": sum_armor_stats(armor_stat_list),
            "equipped": equipped,
        }
    )


@mcp.tool()
async def search_inventory(
    query: str = "",
    slot: str = "",
    tier: str = "",
    damage_type: str = "",
    location: str = "",
    perk: str = "",
    min_stat_total: int = 0,
    limit: int = 25,
    player: str = "",
) -> str:
    """Search weapons, armor, and items across all characters, the Vault, and Postmaster.

    Args:
        query: Partial item name (e.g., 'Gjallarhorn', 'Sunshot', 'Synthoceps').
        slot: Optional slot filter: 'kinetic', 'energy', 'power', 'helmet', 'gauntlets', 'chest', 'legs', 'class', 'subclass', 'ghost'.
        tier: Optional tier filter: 'exotic', 'legendary'.
        damage_type: Optional element filter: 'kinetic', 'arc', 'solar', 'void', 'stasis', 'strand'.
        location: Optional filter: 'vault', 'postmaster', 'titan', 'hunter', 'warlock', or 'equipped'.
        perk: Optional partial perk/mod name to filter by (e.g., 'Incandescent', 'Recon').
        min_stat_total: Optional minimum total armor stats (e.g., 65) — filters to armor meeting the threshold.
        limit: Max items to return (default 25).
        player: Optional teammate to inspect instead of you: a fireteam member's name, or any full Bungie name (Name#1234).
    """
    await _ensure_manifest()
    profile = await _load_profile(
        [102, 200, 201, 205, 300, ITEM_STATS_COMPONENT, 305], player
    )
    chars = (profile.get("characters") or {}).get("data") or {}
    instances = ((profile.get("itemComponents") or {}).get("instances") or {}).get("data") or {}
    sockets_map = ((profile.get("itemComponents") or {}).get("sockets") or {}).get("data") or {}
    stats_map = get_stats_map(profile)

    char_labels = {
        cid: CLASS_NAMES.get(int(c.get("classType", 3)), "Unknown")
        for cid, c in chars.items()
    }

    all_entries: list[tuple[dict[str, Any], str, str | None, bool]] = []
    # Vault
    for item in ((profile.get("profileInventory") or {}).get("data") or {}).get("items", []):
        all_entries.append((item, "vault", None, False))
    # Character equipment
    for cid, cdata in ((profile.get("characterEquipment") or {}).get("data") or {}).items():
        for item in cdata.get("items", []):
            all_entries.append((item, f"{char_labels.get(cid, cid)} (equipped)", cid, True))
    # Character inventory + postmaster
    for cid, cdata in ((profile.get("characterInventories") or {}).get("data") or {}).items():
        for item in cdata.get("items", []):
            is_pm = int(item.get("bucketHash", 0)) == BUCKET_HASHES["postmaster"]
            loc_str = f"{char_labels.get(cid, cid)} ({'postmaster' if is_pm else 'inventory'})"
            all_entries.append((item, loc_str, cid, False))

    q_name = query.strip().lower()
    q_slot = slot.strip().lower()
    q_tier = tier.strip().lower()
    q_dmg = damage_type.strip().lower()
    q_loc = location.strip().lower()
    q_perk = perk.strip().lower()

    results = []
    for item, loc_str, cid, is_equipped in all_entries:
        inst_id = str(item.get("itemInstanceId") or "")
        item_hash = int(item["itemHash"])
        defn = _manifest.get_item(item_hash)
        if not defn:
            continue

        name = defn.get("name", "")
        if q_name and q_name not in name.lower():
            continue

        item_tier = defn.get("tierTypeName", "")
        if q_tier and q_tier not in item_tier.lower():
            continue

        bucket_hash = int(defn.get("bucketTypeHash") or item.get("bucketHash") or 0)
        slot_name = BUCKET_NAMES.get(bucket_hash, "")
        if q_slot and q_slot != slot_name:
            continue

        if q_loc and q_loc not in loc_str.lower():
            continue

        inst = instances.get(inst_id) or {}
        dmg = DAMAGE_TYPE_NAMES.get(
            int(inst.get("damageType") or defn.get("defaultDamageType") or 0), "None"
        )
        if q_dmg and q_dmg not in dmg.lower():
            continue

        sockets = _extract_item_sockets(inst_id, sockets_map)
        perk_names = [s["name"] for s in sockets if s.get("name")]
        if q_perk and not any(q_perk in p.lower() for p in perk_names):
            continue

        is_armor = bucket_hash in ARMOR_BUCKET_HASHES
        item_stats = extract_item_stats(inst_id, stats_map, _manifest, armor_only=is_armor)
        stat_total = armor_stat_total(item_stats) if is_armor else 0
        if min_stat_total and (not is_armor or stat_total < min_stat_total):
            continue

        power = (inst.get("primaryStat") or {}).get("value")
        entry: dict[str, Any] = {
            "name": name,
            "slot": slot_name,
            "tier": item_tier,
            "type": defn.get("itemTypeDisplayName", ""),
            "damageType": dmg,
            "power": power,
            "location": loc_str,
            "characterId": cid,
            "equipped": is_equipped,
            "itemInstanceId": inst_id,
            "itemHash": item_hash,
            "perksAndMods": perk_names[:10],
        }
        if item_stats:
            entry["stats"] = item_stats
            if is_armor:
                entry["statTotal"] = stat_total
        results.append(entry)
        if len(results) >= limit:
            break

    out: dict[str, Any] = {"count": len(results), "items": results}
    if notes := privacy_notes(profile, ("profileInventory", "characterInventories")):
        out["privacyNotes"] = notes
    return _json(out)


@mcp.tool()
async def transfer_item(
    item_instance_id: str,
    destination: str,
) -> str:
    """Transfer an instanced item to a character or to the Vault. Works even mid-activity!

    Automatically handles multi-hop transfers (e.g. Character A -> Vault -> Character B)
    and pulls from Postmaster if needed.

    Args:
        item_instance_id: The item's unique itemInstanceId (from search_inventory).
        destination: 'vault', 'titan', 'hunter', 'warlock', 'active', or a characterId.
    """
    if destination.strip().lower() == "vault":
        res = await _client.smart_move_to_vault(item_instance_id=item_instance_id)
        return _json({"status": "ok", "destination": "vault", **res})

    cid, cdata = await _resolve_character(destination)
    res = await _client.smart_move_to_character(
        item_instance_id=item_instance_id,
        target_character_id=cid,
    )
    return _json(
        {
            "status": "ok",
            "destination": CLASS_NAMES.get(int(cdata.get("classType", 3)), cid),
            "characterId": cid,
            **res,
        }
    )


@mcp.tool()
async def equip_items(
    item_instance_ids: list[str],
    character: str = "active",
    auto_transfer: bool = True,
) -> str:
    """Equip one or more items on a character (transfers from vault/other characters first if needed).

    Note: Bungie only allows equipping when in Orbit, a Social Space (Tower/HELM), or offline.

    Args:
        item_instance_ids: List of itemInstanceIds to equip.
        character: 'titan', 'hunter', 'warlock', 'active', or a characterId.
        auto_transfer: If True, automatically move items to the target character before equipping.
    """
    cid, cdata = await _resolve_character(character)
    transfers = []
    if auto_transfer:
        profile = await _client.get_profile([102, 201, 205])
        for inst_id in item_instance_ids:
            t_res = await _client.smart_move_to_character(
                item_instance_id=inst_id,
                target_character_id=cid,
                profile=profile,
            )
            transfers.append({"itemInstanceId": inst_id, **t_res})

    equip_res = await _client.equip_items(
        item_instance_ids=item_instance_ids,
        character_id=cid,
    )
    return _json(
        {
            "status": "ok",
            "character": CLASS_NAMES.get(int(cdata.get("classType", 3)), cid),
            "characterId": cid,
            "transfers": transfers,
            "equipResult": equip_res,
        }
    )


@mcp.tool()
async def list_ingame_loadouts(character: str = "active", player: str = "") -> str:
    """List all saved in-game Destiny 2 loadout slots for a character.

    Args:
        character: 'titan', 'hunter', 'warlock', 'active', or a characterId.
        player: Optional teammate to inspect instead of you: a fireteam member's name, or any full Bungie name (Name#1234).
    """
    await _ensure_manifest()
    profile = await _load_profile([200, 206, 102, 201, 205], player)
    cid, cdata = await _resolve_character(character, profile=profile)

    # Build quick lookup from itemInstanceId -> itemHash across account
    inst_to_hash: dict[str, int] = {}
    for item in ((profile.get("profileInventory") or {}).get("data") or {}).get("items", []):
        if item.get("itemInstanceId"):
            inst_to_hash[str(item["itemInstanceId"])] = int(item["itemHash"])
    for section in ("characterEquipment", "characterInventories"):
        for _, ch in ((profile.get(section) or {}).get("data") or {}).items():
            for item in ch.get("items", []):
                if item.get("itemInstanceId"):
                    inst_to_hash[str(item["itemInstanceId"])] = int(item["itemHash"])

    raw_loadouts = (
        ((profile.get("characterLoadouts") or {}).get("data") or {})
        .get(cid, {})
        .get("loadouts", [])
    )

    out = []
    for idx, lo in enumerate(raw_loadouts):
        loadout_index = int(lo.get("loadoutIndex", idx))
        name_hash = int(lo.get("nameHash", 0))
        name = _manifest.get_loadout_name(name_hash) or f"Slot {loadout_index + 1}"

        # Handle standard Bungie `items` array (or `equipped` if present)
        raw_items = lo.get("items") or lo.get("equipped") or []
        item_summaries = []
        non_empty = False
        for entry in raw_items:
            inst_id = str(entry.get("itemInstanceId") or "0")
            if inst_id == "0":
                continue
            non_empty = True
            ihash = entry.get("itemHash") or inst_to_hash.get(inst_id)
            iname = _manifest.get_item_name(int(ihash)) if ihash else f"Instance({inst_id})"
            item_summaries.append({"name": iname, "itemInstanceId": inst_id})

        if not non_empty:
            continue

        out.append(
            {
                "loadoutIndex": loadout_index,
                "slotNumber": loadout_index + 1,
                "name": name,
                "items": item_summaries,
            }
        )

    result: dict[str, Any] = {
        "character": CLASS_NAMES.get(int(cdata.get("classType", 3)), cid),
        "characterId": cid,
        "loadouts": out,
    }
    if notes := privacy_notes(
        profile, ("characterLoadouts", "profileInventory", "characterInventories")
    ):
        result["privacyNotes"] = notes
    return _json(result)


@mcp.tool()
async def equip_ingame_loadout(
    character: str = "active",
    loadout_index: int | None = None,
    loadout_name: str | None = None,
) -> str:
    """Equip a saved in-game Destiny 2 loadout slot in one fast API call.

    Note: Requires being in Orbit, a Social Space (Tower/HELM), or offline.

    Args:
        character: 'titan', 'hunter', 'warlock', 'active', or a characterId.
        loadout_index: 0-based loadout index (from list_ingame_loadouts).
        loadout_name: Optional loadout name to match (e.g., 'Raid', 'Trials') if loadout_index isn't given.
    """
    await _ensure_manifest()
    profile = await _client.get_profile([200, 206])
    cid, cdata = await _resolve_character(character, profile=profile)

    chosen_index = loadout_index
    matched_name = loadout_name or ""

    if chosen_index is None:
        if not loadout_name:
            raise RuntimeError("Provide either loadout_index (0-based) or loadout_name.")
        raw_loadouts = (
            ((profile.get("characterLoadouts") or {}).get("data") or {})
            .get(cid, {})
            .get("loadouts", [])
        )
        q = loadout_name.strip().lower()
        for idx, lo in enumerate(raw_loadouts):
            name = _manifest.get_loadout_name(int(lo.get("nameHash", 0)))
            if q in name.lower():
                chosen_index = int(lo.get("loadoutIndex", idx))
                matched_name = name
                break
        if chosen_index is None:
            raise RuntimeError(
                f"No in-game loadout matching '{loadout_name}' found on this character. "
                "Call list_ingame_loadouts to see available slots."
            )

    res = await _client.equip_loadout(loadout_index=chosen_index, character_id=cid)
    return _json(
        {
            "status": "ok",
            "character": CLASS_NAMES.get(int(cdata.get("classType", 3)), cid),
            "characterId": cid,
            "loadoutIndex": chosen_index,
            "loadoutName": matched_name,
            "response": res,
        }
    )


@mcp.tool()
async def get_item_sockets(item_instance_id: str) -> str:
    """Inspect all visible sockets (mods, perks, subclass aspects/fragments, shaders) on a specific item."""
    await _ensure_manifest()
    profile = await _client.get_profile([102, 201, 205, 305])
    loc = await _client.locate_instance(item_instance_id, profile=profile)
    if not loc:
        raise RuntimeError(f"Item instance {item_instance_id} not found.")
    sockets_map = ((profile.get("itemComponents") or {}).get("sockets") or {}).get("data") or {}
    sockets = _extract_item_sockets(item_instance_id, sockets_map)
    return _json(
        {
            "itemInstanceId": item_instance_id,
            "itemName": _manifest.get_item_name(loc["itemHash"]),
            "location": loc["location"],
            "characterId": loc["characterId"],
            "sockets": sockets,
        }
    )


@mcp.tool()
async def search_mods_and_plugs(query: str, limit: int = 15) -> str:
    """Search the Destiny 2 manifest for armor mods, subclass aspects/fragments, shaders, or ornaments by name.

    Returns plug hashes you can pass to swap_socket_plug.
    """
    await _ensure_manifest()
    matches = _manifest.search_plugs_by_name(query, limit=limit)
    return _json({"query": query, "matches": matches})


@mcp.tool()
async def swap_socket_plug(
    item_instance_id: str,
    socket_index: int,
    plug_hash: int | None = None,
    plug_name: str | None = None,
    character: str = "active",
) -> str:
    """Insert a free mod, subclass aspect/fragment, shader, ornament, or weapon perk into an item socket.

    Note: Requires being in Orbit, a Social Space, or offline.

    Args:
        item_instance_id: The item's itemInstanceId.
        socket_index: The 0-based socket index (from get_item_sockets).
        plug_hash: The manifest hash of the mod/plug to insert.
        plug_name: Optional exact/partial mod name if plug_hash is omitted.
        character: 'titan', 'hunter', 'warlock', 'active', or a characterId.
    """
    await _ensure_manifest()
    cid, cdata = await _resolve_character(character)

    target_hash = plug_hash
    if target_hash is None:
        if not plug_name:
            raise RuntimeError("Provide either plug_hash or plug_name.")
        matches = _manifest.search_plugs_by_name(plug_name, limit=5)
        if not matches:
            raise RuntimeError(f"No mod/plug found matching '{plug_name}'.")
        # Prefer exact match
        exact = [m for m in matches if m["name"].lower() == plug_name.strip().lower()]
        chosen = exact[0] if exact else matches[0]
        target_hash = int(chosen["hash"])

    res = await _client.insert_socket_plug_free(
        item_instance_id=item_instance_id,
        socket_index=socket_index,
        plug_item_hash=target_hash,
        character_id=cid,
    )
    return _json(
        {
            "status": "ok",
            "character": CLASS_NAMES.get(int(cdata.get("classType", 3)), cid),
            "itemInstanceId": item_instance_id,
            "socketIndex": socket_index,
            "plugHash": target_hash,
            "plugName": _manifest.get_item_name(target_hash),
            "response": res,
        }
    )


@mcp.tool()
async def list_dim_loadouts(
    dim_export_path: str | None = None,
    class_filter: str = "",
) -> str:
    """List saved loadouts from a DIM Export Data JSON file (DIM -> Settings -> Export Data).

    Args:
        dim_export_path: Optional path to the DIM JSON file (defaults to DIM_EXPORT_PATH in .env).
        class_filter: Optional filter: 'titan', 'hunter', or 'warlock'.
    """
    await _ensure_manifest()
    path = dim_export_path or _settings.dim_export_path
    if not path:
        raise RuntimeError(
            "No DIM export file configured. Export your data in DIM (Settings -> Export Data) "
            "and set DIM_EXPORT_PATH in .env or pass dim_export_path."
        )

    loadouts = load_dim_loadouts(path)
    summaries = [summarize_dim_loadout(lo, _manifest) for lo in loadouts]
    if class_filter.strip():
        cf = class_filter.strip().lower()
        summaries = [s for s in summaries if cf in s["class"].lower() or s["class"] == "Any"]

    return _json({"count": len(summaries), "loadouts": summaries})


@mcp.tool()
async def equip_dim_loadout(
    loadout_name_or_id: str,
    character: str = "active",
    apply_socket_overrides: bool = True,
    dim_export_path: str | None = None,
) -> str:
    """Equip a saved DIM loadout by name or ID: transfers gear, equips it, and applies socket overrides/mods.

    Args:
        loadout_name_or_id: Name (or partial name) or UUID of the DIM loadout.
        character: 'titan', 'hunter', 'warlock', 'active', or a characterId.
        apply_socket_overrides: If True, also apply saved subclass aspects/fragments/mods/ornaments.
        dim_export_path: Optional path to the DIM JSON file (defaults to DIM_EXPORT_PATH in .env).
    """
    await _ensure_manifest()
    path = dim_export_path or _settings.dim_export_path
    if not path:
        raise RuntimeError(
            "No DIM export file configured. Export your data in DIM (Settings -> Export Data) "
            "and set DIM_EXPORT_PATH in .env or pass dim_export_path."
        )

    cid, cdata = await _resolve_character(character)
    class_type = int(cdata.get("classType", 3))

    loadouts = load_dim_loadouts(path)
    chosen = find_dim_loadout(loadouts, loadout_name_or_id, class_type=class_type)
    if not chosen:
        raise RuntimeError(
            f"DIM loadout '{loadout_name_or_id}' not found in {path}. "
            "Call list_dim_loadouts to see available loadouts."
        )

    result = await apply_dim_loadout(
        client=_client,
        manifest=_manifest,
        loadout=chosen,
        character_id=cid,
        apply_socket_overrides=apply_socket_overrides,
    )
    return _json(result)


@mcp.tool()
async def get_armor_stats(
    character: str = "active",
    slot: str = "",
    include_vault: bool = True,
    min_total: int = 0,
    sort_by: str = "total",
    limit: int = 30,
) -> str:
    """Inspect armor pieces usable by a character with full ItemStats (component 304) rolls.

    Useful for optimizing armor sets toward a build's stat priorities and breakpoints.

    Args:
        character: 'titan', 'hunter', 'warlock', 'active', or a characterId.
        slot: Optional armor slot filter: 'helmet', 'gauntlets', 'chest', 'legs', or 'class'.
        include_vault: If True, include armor stored in the Vault (default True).
        min_total: Optional minimum total armor stats (e.g., 64).
        sort_by: Sort descending by 'total' (default) or a specific stat name (e.g., 'Weapons', 'Melee', 'Grenade', 'Class', 'Super', 'Health').
        limit: Max armor pieces to return (default 30).
    """
    await _ensure_manifest()
    components = [200, 201, 205, 300, ITEM_STATS_COMPONENT]
    if include_vault:
        components.insert(0, 102)
    profile = await _client.get_profile(components)
    cid, cdata = await _resolve_character(character, profile=profile)
    class_type = int(cdata.get("classType", 3))

    armor = collect_character_armor(
        profile,
        _manifest,
        character_id=cid,
        class_type=class_type,
        slot=slot,
        include_vault=include_vault,
        min_total=min_total,
        sort_by=sort_by,
        limit=limit,
    )
    return _json(
        {
            "characterId": cid,
            "class": CLASS_NAMES.get(class_type, "Unknown"),
            "slotFilter": slot or "all",
            "sortBy": sort_by or "total",
            "count": len(armor),
            "armor": armor,
        }
    )


@mcp.tool()
async def list_builds(
    class_filter: str = "",
    activity: str = "",
    tag: str = "",
    status: str = "",
) -> str:
    """List shareable Destiny 2 build notes from the Obsidian build library (vault/Builds/).

    Args:
        class_filter: Optional class filter: 'Titan', 'Hunter', or 'Warlock'.
        activity: Optional activity filter (e.g., 'GM', 'Raid', 'Crucible').
        tag: Optional tag filter (e.g., 'sword', 'melee', 'solar').
        status: Optional status filter: 'draft', 'tested', or 'outdated'.
    """
    builds = list_vault_builds(
        class_filter=class_filter,
        activity=activity,
        tag=tag,
        status=status,
    )
    return _json({"count": len(builds), "builds": builds})


@mcp.tool()
async def get_build(name: str) -> str:
    """Read a full build note from the Obsidian build library (frontmatter, d2-build schema, and prose guides).

    Args:
        name: Build name, partial name, or relative path (e.g., 'Stronghold Swordmaster').
    """
    parsed = find_build(name)
    if not parsed:
        available = [b["name"] for b in list_vault_builds()]
        raise RuntimeError(
            f"Build '{name}' not found in vault/Builds/. Available: {', '.join(available) or 'none'}"
        )
    return _json(parsed)


@mcp.tool()
async def check_build_readiness(
    name: str,
    character: str = "active",
    player: str = "",
) -> str:
    """Compare a build note from vault/Builds/ against your account inventory and armor stats.

    Reports owned matches (with itemInstanceIds & armor stats), owned alternatives from `alts`,
    missing core vs. flex pieces (with their `role` so you can substitute), and armor set coverage.

    Args:
        name: Build name or partial name (from list_builds).
        character: 'titan', 'hunter', 'warlock', 'active', or a characterId.
        player: Optional teammate to inspect instead of you: a fireteam member's name, or any full Bungie name (Name#1234).
    """
    parsed = find_build(name)
    if not parsed:
        available = [b["name"] for b in list_vault_builds()]
        raise RuntimeError(
            f"Build '{name}' not found in vault/Builds/. Available: {', '.join(available) or 'none'}"
        )

    await _ensure_manifest()
    profile = await _load_profile(
        [102, 200, 201, 205, 300, ITEM_STATS_COMPONENT, 305], player
    )
    cid, cdata = await _resolve_character(character, profile=profile)
    class_type = int(cdata.get("classType", 3))

    report = check_build_against_inventory(
        parsed,
        profile,
        _manifest,
        character_id=cid,
        class_type=class_type,
    )
    if notes := privacy_notes(profile, ("profileInventory", "characterInventories")):
        report["privacyNotes"] = notes + ["Pieces listed as missing may be owned but hidden."]
    return _json(report)


@mcp.tool()
async def check_postmaster(character: str = "all") -> str:
    """Check Postmaster capacity (out of 21), overflow risk level, and high-value items at risk.

    Args:
        character: 'all' (default, checks every character), 'titan', 'hunter', 'warlock', 'active', or a characterId.
    """
    await _ensure_manifest()
    profile = await _client.get_profile([200, 201, 300])
    cid: str | None = None
    if character.strip().lower() not in ("", "all"):
        cid, _ = await _resolve_character(character, profile=profile)

    report = inspect_postmaster(profile, _manifest, character_id=cid)
    return _json(report)


@mcp.tool()
async def rescue_postmaster(
    character: str = "active",
    move_to_vault: bool = True,
    high_value_only: bool = False,
    dry_run: bool = False,
) -> str:
    """Safely pull eligible items out of a character's Postmaster (prioritizing Exotics & endgame materials).

    Automatically clears a pocket slot to the Vault if a character weapon/armor bucket is full (9/9),
    and skips non-pullable items like Engrams with a clear warning. Works even mid-activity!

    Args:
        character: 'titan', 'hunter', 'warlock', 'active', or a characterId.
        move_to_vault: If True (default), transfer pulled weapons/armor into the Vault to keep pockets clear.
        high_value_only: If True, only rescue Exotics and endgame materials (Ascendant Shards/Alloys, Prisms, Spoils, etc.).
        dry_run: If True, preview the rescue plan without moving any items.
    """
    await _ensure_manifest()
    profile = await _client.get_profile([200, 201, 300])
    cid, _ = await _resolve_character(character, profile=profile)

    result = await run_rescue_postmaster(
        _client,
        _manifest,
        character_id=cid,
        profile=profile,
        move_to_vault=move_to_vault,
        high_value_only=high_value_only,
        dry_run=dry_run,
    )
    return _json(result)


@mcp.tool()
async def analyze_vault_cleaner(
    category: str = "all",
    min_duplicates: int = 2,
    low_stat_threshold: int = 60,
    include_characters: bool = True,
    limit: int = 25,
) -> str:
    """Analyze Vault usage, find duplicate weapon/armor rolls side by side, and flag low-stat unlocked armor.

    Pair with `set_item_lock` to lock keepers or unlock shard candidates.

    Args:
        category: 'all' (default), 'weapons', or 'armor'.
        min_duplicates: Minimum number of copies to report as a duplicate group (default 2).
        low_stat_threshold: Flag unlocked legendary armor below this total stat roll (default 60; set 0 to skip).
        include_characters: If True (default), also include items on characters when detecting duplicates.
        limit: Max duplicate groups and low-stat armor items to return (default 25).
    """
    await _ensure_manifest()
    profile = await _client.get_profile([102, 200, 201, 205, 300, ITEM_STATS_COMPONENT, 305])
    report = analyze_vault(
        profile,
        _manifest,
        category=category,
        min_duplicates=min_duplicates,
        low_stat_threshold=low_stat_threshold,
        include_characters=include_characters,
        limit=limit,
    )
    return _json(report)


@mcp.tool()
async def set_item_lock(
    item_instance_id: str,
    locked: bool,
    character: str = "active",
) -> str:
    """Lock or unlock an instanced weapon or armor piece (helpful after vault cleanup).

    Args:
        item_instance_id: The item's unique itemInstanceId.
        locked: True to lock the item, False to unlock it.
        character: 'titan', 'hunter', 'warlock', 'active', or a characterId (used for API context).
    """
    cid, cdata = await _resolve_character(character)
    res = await _client.set_lock_state(
        item_instance_id=item_instance_id,
        character_id=cid,
        locked=locked,
    )
    return _json(
        {
            "status": "ok",
            "itemInstanceId": item_instance_id,
            "locked": locked,
            "character": CLASS_NAMES.get(int(cdata.get("classType", 3)), cid),
            "response": res,
        }
    )


@mcp.tool()
async def check_vendors(
    vendor: str = "featured",
    character: str = "active",
    gear_only: bool = True,
) -> str:
    """Check live vendor inventories (Banshee-44, Ada-1, Xûr, etc.) with rolled perks/stats and Build Library matches.

    Highlights any weapons or armor currently sold that match a build (or its `alts`) in `vault/Builds/`.

    Args:
        vendor: 'featured' (Banshee-44, Ada-1, Xûr), 'all', or a specific vendor name ('banshee', 'ada', 'xur', 'rahool', 'zavala', 'shaxx', 'drifter', 'saint14').
        character: 'titan', 'hunter', 'warlock', 'active', or a characterId.
        gear_only: If True (default), filter sales to weapons and armor.
    """
    await _ensure_manifest()
    profile = await _client.get_profile([102, 200, 201, 205])
    cid, cdata = await _resolve_character(character, profile=profile)

    owned_hashes: set[int] = set()
    for it in ((profile.get("profileInventory") or {}).get("data") or {}).get("items", []):
        owned_hashes.add(int(it["itemHash"]))
    for section in ("characterEquipment", "characterInventories"):
        for _, ch in ((profile.get(section) or {}).get("data") or {}).items():
            for it in ch.get("items", []):
                owned_hashes.add(int(it["itemHash"]))

    vendors_resp = await _client.get_vendors(character_id=cid)
    report = inspect_vendors(
        vendors_resp,
        _manifest,
        vendor_filter=vendor,
        owned_hashes=owned_hashes,
        gear_only=gear_only,
    )
    report["characterId"] = cid
    report["class"] = CLASS_NAMES.get(int(cdata.get("classType", 3)), "Unknown")
    return _json(report)


@mcp.tool()
async def check_dungeon_prep(
    character: str = "active",
    required_champions: list[str] | None = None,
    activity_surge: str = "",
    activity_name: str = "",
) -> str:
    """Check a character's equipped loadout for Champion counters, elemental surge alignment, and dungeon survivability.

    Inspects intrinsic weapon breakers, active perks/artifact mods, subclass verbs, chest resist mods,
    orb/sustain mods, and equipped armor stat totals (component 304).

    Args:
        character: 'titan', 'hunter', 'warlock', 'active', or a characterId.
        required_champions: Optional list of Champion types needed, e.g. ['Barrier', 'Overload'] or ['Overload', 'Unstoppable']. Defaults to all three.
        activity_surge: Optional elemental surge to verify alignment, e.g. 'Solar', 'Arc', 'Void', 'Stasis', 'Strand'.
        activity_name: Optional label for the dungeon/GM/raid encounter (e.g., 'Warlord\\'s Ruin', 'GM Nightfall').
    """
    await _ensure_manifest()
    profile = await _client.get_profile([200, 205, 300, ITEM_STATS_COMPONENT, 305])
    cid, _ = await _resolve_character(character, profile=profile)

    report = check_champion_and_dungeon_prep(
        profile,
        _manifest,
        character_id=cid,
        required_champions=required_champions,
        activity_surge=activity_surge,
        activity_name=activity_name,
    )
    return _json(report)


async def _load_fireteam(
    components: list[int], players: list[str] | None = None
) -> tuple[list[dict[str, Any]], list[dict[str, str]], dict[str, Any]]:
    """Return (guardians, unavailable, your transitory data). You are always the first guardian."""
    own = await _client.get_profile([*components, TRANSITORY_COMPONENT])
    _, own_id = await _client.get_primary_membership()
    transitory = (own.get("profileTransitoryData") or {}).get("data") or {}
    party = party_members(own)

    async def _load(name: str, member: dict[str, Any] | None) -> dict[str, Any]:
        if member is None:
            target = await resolve_player(_client, name, party)
        else:
            target = await resolve_member(_client, member)
        profile = own
        if target["membershipId"] != own_id:
            profile = await _client.get_player_profile(
                target["membershipType"], target["membershipId"], components
            )
        cid, character = active_character(profile)
        return {
            "player": target["bungieName"],
            "membershipId": target["membershipId"],
            "isLeader": bool(target.get("isLeader")),
            "characterId": cid,
            "character": character,
            "profile": profile,
        }

    if players:
        wanted: list[tuple[str, dict[str, Any] | None]] = [(p, None) for p in players]
    else:
        wanted = [(m["displayName"], m) for m in party if m["membershipId"] != own_id]
    loaded = await asyncio.gather(*(_load(n, m) for n, m in wanted), return_exceptions=True)

    cid, character = active_character(own)
    guardians = [
        {
            "player": "You",
            "membershipId": own_id,
            "isLeader": any(m["isLeader"] for m in party if m["membershipId"] == own_id),
            "characterId": cid,
            "character": character,
            "profile": own,
        }
    ]
    unavailable = []
    seen = {own_id}
    for (name, _), result in zip(wanted, loaded):
        if isinstance(result, BaseException):
            unavailable.append({"player": name, "reason": str(result)})
        elif result["membershipId"] not in seen:
            seen.add(result["membershipId"])
            guardians.append(result)
    return guardians, unavailable, transitory


@mcp.tool()
async def get_fireteam() -> str:
    """List who is in your current fireteam: Bungie name, class, power, and whether their vault is visible.

    Works while you are online in Destiny 2, including mid-activity. Matchmade players outside your
    fireteam are not listed by Bungie. To see a teammate's gear, pass their name as `player` to
    get_equipped, search_inventory, list_ingame_loadouts or check_build_readiness.
    """
    guardians, unavailable, transitory = await _load_fireteam([102, 200, 201, 206])
    out: dict[str, Any] = {
        "online": bool(transitory),
        "currentActivity": transitory.get("currentActivity"),
        "fireteam": [
            {
                "player": g["player"],
                "isLeader": g["isLeader"],
                "class": class_name(g["character"]),
                "light": g["character"].get("light"),
                "characterId": g["characterId"],
                "privacyNotes": privacy_notes(
                    g["profile"], ("profileInventory", "characterInventories", "characterLoadouts")
                ),
            }
            for g in guardians
        ],
        "unavailable": unavailable,
    }
    if not transitory:
        out["note"] = (
            "Bungie reports no live session for you. Its fireteam data can lag by a minute or so after "
            "you log in. You can still compare builds by passing full Bungie names to analyze_fireteam."
        )
    return _json(out)


@mcp.tool()
async def analyze_fireteam(
    players: list[str] | None = None,
    required_champions: list[str] | None = None,
    activity_surge: str = "",
    activity_name: str = "",
) -> str:
    """Compare your equipped build with your teammates' and find synergies, overlaps and gaps.

    Returns each player's equipped gear, perks, mods and armor stats, plus team Champion coverage, the
    mechanics each build provides, and matching combos/conflicts from the knowledge base. Use it to
    suggest changes for every player, not only the account owner.

    Args:
        players: Optional teammates to compare with: fireteam names or full Bungie names (Name#1234). Defaults to your whole current fireteam.
        required_champions: Optional Champion types in the activity, e.g. ['Barrier', 'Overload']. Defaults to all three.
        activity_surge: Optional elemental surge, e.g. 'Solar'.
        activity_name: Optional label for the activity.
    """
    await _ensure_manifest()
    guardians, unavailable, _ = await _load_fireteam(
        [200, 205, 300, ITEM_STATS_COMPONENT, 305], players
    )
    report = analyze_team(
        guardians,
        _manifest,
        load_knowledge(),
        required_champions=required_champions,
        activity_surge=activity_surge,
        activity_name=activity_name,
    )
    report["unavailable"] = unavailable
    if len(guardians) == 1:
        report["note"] = (
            "No teammates were loaded, so this covers only you. Pass full Bungie names in `players` "
            "if Bungie isn't listing your fireteam yet."
        )
    return _json(report)


@mcp.tool()
async def refresh_manifest() -> str:
    """Force-refresh the local Destiny 2 manifest cache (run after a Destiny 2 patch or expansion)."""
    info = await _manifest.ensure_loaded(force=True)
    return _json(info)


if __name__ == "__main__":
    mcp.run()
