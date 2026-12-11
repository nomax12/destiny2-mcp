"""Destiny 2 MCP Server — manage characters, vault, loadouts, and mods on the fly."""

from __future__ import annotations

import json
from typing import Any

from mcp.server.mcpserver import MCPServer

from destiny2_mcp.bungie_client import BungieClient
from destiny2_mcp.config import (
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
from destiny2_mcp.manifest import ManifestStore

mcp = MCPServer("destiny2")

_settings = load_settings()
_client = BungieClient(_settings)
_manifest = ManifestStore(_settings.api_key)


def _json(data: Any) -> str:
    return json.dumps(data, indent=2)


async def _ensure_manifest() -> None:
    await _manifest.ensure_loaded(force=False)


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
async def get_equipped(character: str = "active") -> str:
    """Show all currently equipped gear, subclass, perks, and mods on a character.

    Args:
        character: 'titan', 'hunter', 'warlock', 'active' (most recently played), or a characterId.
    """
    await _ensure_manifest()
    profile = await _client.get_profile([200, 205, 300, 305])
    cid, cdata = await _resolve_character(character, profile=profile)

    eq_items = ((profile.get("characterEquipment") or {}).get("data") or {}).get(cid, {}).get(
        "items", []
    )
    instances = ((profile.get("itemComponents") or {}).get("instances") or {}).get("data") or {}
    sockets_map = ((profile.get("itemComponents") or {}).get("sockets") or {}).get("data") or {}

    equipped = []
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
        equipped.append(
            {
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
        )

    return _json(
        {
            "characterId": cid,
            "class": CLASS_NAMES.get(int(cdata.get("classType", 3)), "Unknown"),
            "light": cdata.get("light"),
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
    limit: int = 25,
) -> str:
    """Search weapons, armor, and items across all characters, the Vault, and Postmaster.

    Args:
        query: Partial item name (e.g., 'Gjallarhorn', 'Sunshot', 'Synthoceps').
        slot: Optional slot filter: 'kinetic', 'energy', 'power', 'helmet', 'gauntlets', 'chest', 'legs', 'class', 'subclass', 'ghost'.
        tier: Optional tier filter: 'exotic', 'legendary'.
        damage_type: Optional element filter: 'kinetic', 'arc', 'solar', 'void', 'stasis', 'strand'.
        location: Optional filter: 'vault', 'postmaster', 'titan', 'hunter', 'warlock', or 'equipped'.
        perk: Optional partial perk/mod name to filter by (e.g., 'Incandescent', 'Recon').
        limit: Max items to return (default 25).
    """
    await _ensure_manifest()
    profile = await _client.get_profile([102, 200, 201, 205, 300, 305])
    chars = (profile.get("characters") or {}).get("data") or {}
    instances = ((profile.get("itemComponents") or {}).get("instances") or {}).get("data") or {}
    sockets_map = ((profile.get("itemComponents") or {}).get("sockets") or {}).get("data") or {}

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

        power = (inst.get("primaryStat") or {}).get("value")
        results.append(
            {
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
        )
        if len(results) >= limit:
            break

    return _json({"count": len(results), "items": results})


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
async def list_ingame_loadouts(character: str = "active") -> str:
    """List all saved in-game Destiny 2 loadout slots for a character.

    Args:
        character: 'titan', 'hunter', 'warlock', 'active', or a characterId.
    """
    await _ensure_manifest()
    profile = await _client.get_profile([200, 206, 102, 201, 205])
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

    return _json(
        {
            "character": CLASS_NAMES.get(int(cdata.get("classType", 3)), cid),
            "characterId": cid,
            "loadouts": out,
        }
    )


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
async def refresh_manifest() -> str:
    """Force-refresh the local Destiny 2 manifest cache (run after a Destiny 2 patch or expansion)."""
    info = await _manifest.ensure_loaded(force=True)
    return _json(info)


if __name__ == "__main__":
    mcp.run()
