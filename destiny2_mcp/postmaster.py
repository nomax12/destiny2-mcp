"""Postmaster capacity monitoring and safe auto-rescue helpers."""

from __future__ import annotations

from typing import Any

from .bungie_client import BungieAPIError
from .config import BUCKET_HASHES, BUCKET_NAMES, CLASS_NAMES, EQUIPPABLE_BUCKET_HASHES

POSTMASTER_CAPACITY = 21
POSTMASTER_WARNING_THRESHOLD = 14
POSTMASTER_CRITICAL_THRESHOLD = 18
CHARACTER_BUCKET_CAPACITY = 9  # Max unequipped items per weapon/armor slot

HIGH_VALUE_ITEM_NAMES = {
    "ascendant shard",
    "ascendant alloy",
    "enhancement prism",
    "spoils of conquest",
    "exotic cipher",
    "deepsight harmonizer",
    "nightfall cipher",
    "nightfall cipher (adept)",
}


def _is_engram(defn: dict[str, Any]) -> bool:
    bucket_hash = int(defn.get("bucketTypeHash") or 0)
    if bucket_hash == BUCKET_HASHES["engrams"]:
        return True
    display_type = (defn.get("itemTypeDisplayName") or "").lower()
    return "engram" in display_type


def _is_high_value(defn: dict[str, Any]) -> bool:
    tier = (defn.get("tierTypeName") or "").lower()
    if tier == "exotic":
        return True
    name = (defn.get("name") or "").strip().lower()
    if name in HIGH_VALUE_ITEM_NAMES:
        return True
    if "prime engram" in name or "exotic engram" in name:
        return True
    return False


def _status_for_count(count: int) -> str:
    if count >= POSTMASTER_CRITICAL_THRESHOLD:
        return "critical"
    if count >= POSTMASTER_WARNING_THRESHOLD:
        return "warning"
    return "ok"


def inspect_postmaster(
    profile: dict[str, Any],
    manifest: Any,
    *,
    character_id: str | None = None,
) -> dict[str, Any]:
    """Inspect Postmaster fullness, risk level, and high-value items for one or all characters."""
    chars = (profile.get("characters") or {}).get("data") or {}
    inv_data = (profile.get("characterInventories") or {}).get("data") or {}
    instances = ((profile.get("itemComponents") or {}).get("instances") or {}).get("data") or {}

    target_cids = [character_id] if character_id else list(chars.keys())
    reports: list[dict[str, Any]] = []
    any_critical = False
    any_warning = False

    for cid in target_cids:
        if cid not in chars:
            continue
        cdata = chars[cid]
        char_class = CLASS_NAMES.get(int(cdata.get("classType", 3)), "Unknown")
        raw_items = (inv_data.get(cid) or {}).get("items", [])

        pm_items: list[dict[str, Any]] = []
        for item in raw_items:
            if int(item.get("bucketHash", 0)) != BUCKET_HASHES["postmaster"]:
                continue

            item_hash = int(item["itemHash"])
            inst_id = str(item.get("itemInstanceId") or "")
            quantity = int(item.get("quantity", 1))
            defn = manifest.get_item(item_hash) or {}

            name = defn.get("name") or f"Unknown ({item_hash})"
            tier = defn.get("tierTypeName") or ""
            item_type = defn.get("itemTypeDisplayName") or ""
            target_bucket_hash = int(defn.get("bucketTypeHash") or 0)
            slot = BUCKET_NAMES.get(target_bucket_hash, "")
            engram = _is_engram(defn)
            high_value = _is_high_value(defn)
            inst = instances.get(inst_id) or {}
            power = (inst.get("primaryStat") or {}).get("value")

            pullable = not engram
            skip_reason = "Engrams must be claimed in-game at the Postmaster." if engram else None

            pm_items.append(
                {
                    "name": name,
                    "tier": tier,
                    "type": item_type,
                    "slot": slot,
                    "targetBucketHash": target_bucket_hash,
                    "quantity": quantity,
                    "power": power,
                    "isHighValue": high_value,
                    "pullable": pullable,
                    "skipReason": skip_reason,
                    "itemHash": item_hash,
                    "itemInstanceId": inst_id,
                }
            )

        count = len(pm_items)
        free_slots = max(0, POSTMASTER_CAPACITY - count)
        status = _status_for_count(count)
        if status == "critical":
            any_critical = True
        elif status == "warning":
            any_warning = True

        at_risk_high_value = [it for it in pm_items if it["isHighValue"]]
        reports.append(
            {
                "characterId": cid,
                "class": char_class,
                "count": count,
                "capacity": POSTMASTER_CAPACITY,
                "freeSlots": free_slots,
                "status": status,
                "highValueCount": len(at_risk_high_value),
                "atRiskHighValue": [
                    {"name": it["name"], "quantity": it["quantity"], "pullable": it["pullable"]}
                    for it in at_risk_high_value
                ],
                "items": pm_items,
            }
        )

    reports.sort(key=lambda r: r["count"], reverse=True)
    overall_status = "critical" if any_critical else ("warning" if any_warning else "ok")
    return {
        "overallStatus": overall_status,
        "capacityPerCharacter": POSTMASTER_CAPACITY,
        "characters": reports,
    }


async def rescue_postmaster(
    client: Any,
    manifest: Any,
    *,
    character_id: str,
    profile: dict[str, Any] | None = None,
    move_to_vault: bool = True,
    high_value_only: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Pull eligible items out of a character's Postmaster, making pocket space via Vault if needed."""
    if profile is None:
        profile = await client.get_profile([200, 201, 300])

    inspection = inspect_postmaster(profile, manifest, character_id=character_id)
    if not inspection["characters"]:
        raise RuntimeError(f"Character '{character_id}' not found in profile.")

    char_report = inspection["characters"][0]
    pm_items = char_report["items"]

    # Track unequipped items in each character bucket so we can clear a pocket slot if full
    inv_items = (
        ((profile.get("characterInventories") or {}).get("data") or {})
        .get(character_id, {})
        .get("items", [])
    )
    bucket_pockets: dict[int, list[dict[str, Any]]] = {}
    for item in inv_items:
        bhash = int(item.get("bucketHash", 0))
        if bhash == BUCKET_HASHES["postmaster"]:
            continue
        bucket_pockets.setdefault(bhash, []).append(item)

    # Prioritize high-value items first, then instanced gear, then stackables
    ordered_items = sorted(
        pm_items,
        key=lambda it: (not it["isHighValue"], not bool(it["itemInstanceId"])),
    )

    rescued: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    pocket_clears: list[dict[str, Any]] = []

    for it in ordered_items:
        if high_value_only and not it["isHighValue"]:
            skipped.append({"name": it["name"], "reason": "high_value_only filter"})
            continue

        if not it["pullable"]:
            skipped.append({"name": it["name"], "reason": it["skipReason"] or "Not pullable via API"})
            continue

        inst_id = it["itemInstanceId"]
        item_hash = int(it["itemHash"])
        quantity = int(it["quantity"])
        target_bucket = int(it["targetBucketHash"])
        is_equippable_instanced = bool(inst_id) and target_bucket in EQUIPPABLE_BUCKET_HASHES
        will_vault = move_to_vault and is_equippable_instanced

        # Check if pocket bucket is full (9 unequipped items) and needs a vault clear first
        pocket_list = bucket_pockets.get(target_bucket, [])
        need_pocket_clear = is_equippable_instanced and len(pocket_list) >= CHARACTER_BUCKET_CAPACITY
        clear_candidate = None
        if need_pocket_clear:
            for candidate in pocket_list:
                if candidate.get("itemInstanceId"):
                    clear_candidate = candidate
                    break

        if dry_run:
            rescued.append(
                {
                    "name": it["name"],
                    "quantity": quantity,
                    "isHighValue": it["isHighValue"],
                    "plannedDestination": "vault" if will_vault else "character_inventory",
                    "needsPocketClear": need_pocket_clear,
                }
            )
            continue

        try:
            if need_pocket_clear:
                if not clear_candidate:
                    failed.append(
                        {
                            "name": it["name"],
                            "error": f"Character {it['slot'] or 'slot'} inventory is full and no movable item was found.",
                        }
                    )
                    continue
                c_inst = str(clear_candidate["itemInstanceId"])
                c_hash = int(clear_candidate["itemHash"])
                await client.transfer_item_raw(
                    item_hash=c_hash,
                    item_instance_id=c_inst,
                    character_id=character_id,
                    transfer_to_vault=True,
                )
                pocket_list.remove(clear_candidate)
                pocket_clears.append(
                    {
                        "movedToVault": manifest.get_item_name(c_hash),
                        "itemInstanceId": c_inst,
                        "slot": it["slot"],
                    }
                )

            await client.pull_from_postmaster(
                item_hash=item_hash,
                item_instance_id=inst_id or "0",
                character_id=character_id,
                stack_size=quantity,
            )

            destination = "character_inventory"
            if will_vault:
                await client.transfer_item_raw(
                    item_hash=item_hash,
                    item_instance_id=inst_id,
                    character_id=character_id,
                    transfer_to_vault=True,
                )
                destination = "vault"
            elif is_equippable_instanced:
                bucket_pockets.setdefault(target_bucket, []).append(
                    {"itemHash": item_hash, "itemInstanceId": inst_id, "bucketHash": target_bucket}
                )

            rescued.append(
                {
                    "name": it["name"],
                    "quantity": quantity,
                    "isHighValue": it["isHighValue"],
                    "destination": destination,
                    "itemInstanceId": inst_id,
                }
            )
        except (BungieAPIError, RuntimeError) as exc:
            failed.append({"name": it["name"], "quantity": quantity, "error": str(exc)})

    remaining_count = char_report["count"] - (0 if dry_run else len(rescued))
    return {
        "characterId": character_id,
        "class": char_report["class"],
        "dryRun": dry_run,
        "beforeCount": char_report["count"],
        "afterCount": remaining_count,
        "capacity": POSTMASTER_CAPACITY,
        "statusAfter": _status_for_count(remaining_count),
        "rescuedCount": len(rescued),
        "skippedCount": len(skipped),
        "failedCount": len(failed),
        "pocketClears": pocket_clears,
        "rescued": rescued,
        "skipped": skipped,
        "failed": failed,
    }
