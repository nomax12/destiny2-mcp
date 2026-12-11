"""Parser and executor for Destiny Item Manager (DIM) Export Data JSON loadouts."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from .bungie_client import BungieAPIError, BungieClient
from .config import CLASS_NAMES
from .manifest import ManifestStore


def load_dim_loadouts(export_path: str | Path) -> list[dict[str, Any]]:
    """Load DIM loadouts from a DIM Export Data JSON file."""
    path = Path(export_path).expanduser()
    if not path.exists():
        raise FileNotFoundError(f"DIM export file not found: {path}")

    raw = json.loads(path.read_text(encoding="utf-8"))
    loadouts: list[dict[str, Any]] = []

    if isinstance(raw, list):
        loadouts = raw
    elif isinstance(raw, dict):
        if isinstance(raw.get("loadouts"), list):
            loadouts.extend(raw["loadouts"])
        # Also check nested profile keys (older/alternate DIM export shapes)
        for key, value in raw.items():
            if isinstance(value, dict) and isinstance(value.get("loadouts"), list):
                loadouts.extend(value["loadouts"])
            elif key.startswith("loadouts-") and isinstance(value, list):
                loadouts.extend(value)

    return loadouts


def summarize_dim_loadout(loadout: dict[str, Any], manifest: ManifestStore) -> dict[str, Any]:
    """Return a clean human-readable summary of a DIM loadout."""
    equipped_names = []
    for item in loadout.get("equipped") or []:
        h = item.get("hash")
        name = manifest.get_item_name(int(h)) if h else "Unknown"
        equipped_names.append(
            {
                "name": name,
                "hash": h,
                "instanceId": item.get("id"),
                "socketOverrideCount": len(item.get("socketOverrides") or {}),
            }
        )

    class_type = loadout.get("classType", 3)
    return {
        "id": loadout.get("id"),
        "name": loadout.get("name", "Unnamed Loadout"),
        "class": CLASS_NAMES.get(class_type, "Any"),
        "classType": class_type,
        "notes": loadout.get("notes") or "",
        "equipped": equipped_names,
        "unequippedCount": len(loadout.get("unequipped") or []),
        "modsCount": len((loadout.get("parameters") or {}).get("mods") or []),
    }


def find_dim_loadout(
    loadouts: list[dict[str, Any]], query: str, class_type: int | None = None
) -> dict[str, Any] | None:
    """Find a DIM loadout by exact ID, exact name (case-insensitive), or partial name match."""
    q = query.strip().lower()
    candidates = loadouts
    if class_type is not None:
        filtered = [l for l in loadouts if l.get("classType") in (class_type, 3, None)]
        if filtered:
            candidates = filtered

    # 1. Exact ID match
    for l in candidates:
        if str(l.get("id", "")).lower() == q:
            return l
    # 2. Exact name match
    for l in candidates:
        if str(l.get("name", "")).strip().lower() == q:
            return l
    # 3. Substring name match
    for l in candidates:
        if q in str(l.get("name", "")).strip().lower():
            return l
    return None


async def apply_dim_loadout(
    *,
    client: BungieClient,
    manifest: ManifestStore,
    loadout: dict[str, Any],
    character_id: str,
    apply_socket_overrides: bool = True,
) -> dict[str, Any]:
    """Replay a DIM loadout against Bungie's API: transfer items, equip them, and apply socket overrides."""
    profile = await client.get_profile([102, 201, 205])

    equipped_entries = loadout.get("equipped") or []
    unequipped_entries = loadout.get("unequipped") or []

    transferred: list[dict[str, Any]] = []
    transfer_errors: list[dict[str, Any]] = []
    to_equip_ids: list[str] = []
    socket_jobs: list[tuple[str, str, int, int]] = []  # (item_name, instance_id, socket_idx, plug_hash)

    # Transfer equipped items first
    for entry in equipped_entries:
        inst_id = entry.get("id")
        item_hash = entry.get("hash")
        item_name = manifest.get_item_name(int(item_hash)) if item_hash else str(inst_id)

        if not inst_id:
            transfer_errors.append(
                {"item": item_name, "error": "No itemInstanceId saved in DIM loadout (template item)."}
            )
            continue

        inst_id = str(inst_id)
        try:
            res = await client.smart_move_to_character(
                item_instance_id=inst_id,
                target_character_id=character_id,
                profile=profile,
            )
            transferred.append({"item": item_name, "instanceId": inst_id, **res})
            to_equip_ids.append(inst_id)
            if apply_socket_overrides and entry.get("socketOverrides"):
                for sock_idx_str, plug_hash in entry["socketOverrides"].items():
                    socket_jobs.append((item_name, inst_id, int(sock_idx_str), int(plug_hash)))
        except Exception as exc:
            transfer_errors.append({"item": item_name, "instanceId": inst_id, "error": str(exc)})

    # Transfer unequipped items (into character inventory, not equipped)
    for entry in unequipped_entries:
        inst_id = entry.get("id")
        if not inst_id:
            continue
        item_hash = entry.get("hash")
        item_name = manifest.get_item_name(int(item_hash)) if item_hash else str(inst_id)
        try:
            res = await client.smart_move_to_character(
                item_instance_id=str(inst_id),
                target_character_id=character_id,
                profile=profile,
            )
            transferred.append({"item": item_name, "instanceId": str(inst_id), "unequipped": True, **res})
        except Exception as exc:
            transfer_errors.append(
                {"item": item_name, "instanceId": str(inst_id), "unequipped": True, "error": str(exc)}
            )

    # Equip items in safe order: non-Exotics first (clears Exotic slots), then Exotics.
    # Skip items already equipped on the target character.
    already_equipped_ids = {
        str(i.get("itemInstanceId"))
        for i in ((profile.get("characterEquipment") or {}).get("data") or {})
        .get(character_id, {})
        .get("items", [])
        if i.get("itemInstanceId")
    }

    equip_queue: list[tuple[int, str, str]] = []  # (priority, item_name, instance_id)
    for entry in equipped_entries:
        inst_id = str(entry.get("id") or "")
        if not inst_id or inst_id not in to_equip_ids or inst_id in already_equipped_ids:
            continue
        item_hash = entry.get("hash")
        defn = manifest.get_item(int(item_hash)) if item_hash else None
        item_name = (defn or {}).get("name") or inst_id
        is_exotic = ((defn or {}).get("tierTypeName") or "").lower() == "exotic"
        # Non-exotics = 0 (first), Exotics = 1 (second) so Exotic swaps never collide
        equip_queue.append((1 if is_exotic else 0, item_name, inst_id))

    equip_queue.sort(key=lambda x: x[0])

    equipped_ok: list[str] = []
    equip_errors: list[dict[str, str]] = []
    for _, item_name, inst_id in equip_queue:
        try:
            await client.equip_item(item_instance_id=inst_id, character_id=character_id)
            equipped_ok.append(item_name)
            await asyncio.sleep(0.05)
        except BungieAPIError as exc:
            equip_errors.append({"item": item_name, "instanceId": inst_id, "error": str(exc)})

    equip_error = "; ".join(f"{e['item']}: {e['error']}" for e in equip_errors) if equip_errors else None
    equip_result = {"equipped": equipped_ok, "errors": equip_errors}

    # Apply socket overrides (subclass aspects/fragments, armor mods, ornaments)
    sockets_applied: list[dict[str, Any]] = []
    socket_errors: list[dict[str, Any]] = []
    if apply_socket_overrides and socket_jobs and not equip_error:
        for item_name, inst_id, sock_idx, plug_hash in socket_jobs:
            plug_name = manifest.get_item_name(plug_hash)
            try:
                await client.insert_socket_plug_free(
                    item_instance_id=inst_id,
                    socket_index=sock_idx,
                    plug_item_hash=plug_hash,
                    character_id=character_id,
                )
                sockets_applied.append(
                    {"item": item_name, "socketIndex": sock_idx, "plug": plug_name, "plugHash": plug_hash}
                )
                # Gentle pacing to avoid Bungie write throttle
                await asyncio.sleep(0.15)
            except Exception as exc:
                socket_errors.append(
                    {
                        "item": item_name,
                        "socketIndex": sock_idx,
                        "plug": plug_name,
                        "error": str(exc),
                    }
                )

    return {
        "loadoutName": loadout.get("name"),
        "characterId": character_id,
        "transferred": transferred,
        "transferErrors": transfer_errors,
        "equippedCount": len(to_equip_ids) if not equip_error else 0,
        "equipResult": equip_result,
        "equipError": equip_error,
        "socketsApplied": sockets_applied,
        "socketErrors": socket_errors,
    }
