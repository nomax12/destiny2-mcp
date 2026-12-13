"""Vendor inventory inspector (Banshee-44, Ada-1, Xûr, etc.) cross-referenced against the Build Library."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .build_library import list_builds, parse_build_note
from .config import (
    ARMOR_BUCKET_HASHES,
    BUCKET_NAMES,
    DEFAULT_BUILDS_DIR,
    VENDOR_DISPLAY_NAMES,
    VENDOR_HASHES,
    WEAPON_BUCKET_HASHES,
)
from .stats import armor_stat_total, extract_item_stats

FEATURED_VENDOR_HASHES = (
    VENDOR_HASHES["banshee"],
    VENDOR_HASHES["ada"],
    VENDOR_HASHES["xur"],
)


def _collect_build_wishlist(builds_dir: Path | str | None = None) -> dict[str, list[dict[str, Any]]]:
    """Build a lookup of item_name_lower / str(hash) -> list of builds that want that item."""
    root = Path(builds_dir) if builds_dir else DEFAULT_BUILDS_DIR
    wishlist: dict[str, list[dict[str, Any]]] = {}
    if not root.exists():
        return wishlist

    def _add(key: str, entry: dict[str, Any]) -> None:
        k = key.strip().lower()
        if not k:
            return
        wishlist.setdefault(k, []).append(entry)

    for path in sorted(root.rglob("*.md")):
        try:
            parsed = parse_build_note(path, root_dir=root)
        except Exception:
            continue
        bname = parsed["name"]
        block = parsed["build"]

        # Weapons
        for slot, w in (block.get("weapons") or {}).items():
            if not isinstance(w, dict):
                continue
            info = {"build": bname, "slot": f"weapons.{slot}", "core": bool(w.get("core", False)), "matchType": "exact"}
            if w.get("name"):
                _add(str(w["name"]), info)
            if w.get("hash"):
                _add(f"hash:{w['hash']}", info)
            for alt in w.get("alts") or []:
                _add(str(alt), {"build": bname, "slot": f"weapons.{slot}", "core": False, "matchType": "alt"})

        # Exotic armor
        armor = block.get("armor") or {}
        exotic = armor.get("exotic")
        if isinstance(exotic, dict):
            info = {"build": bname, "slot": "armor.exotic", "core": bool(exotic.get("core", False)), "matchType": "exact"}
            if exotic.get("name"):
                _add(str(exotic["name"]), info)
            if exotic.get("hash"):
                _add(f"hash:{exotic['hash']}", info)
            for alt in exotic.get("alts") or []:
                _add(str(alt), {"build": bname, "slot": "armor.exotic", "core": False, "matchType": "alt"})

        # Armor pieces
        for slot, p in (armor.get("pieces") or {}).items():
            if not isinstance(p, dict):
                continue
            info = {"build": bname, "slot": f"armor.{slot}", "core": False, "matchType": "exact"}
            if p.get("name"):
                _add(str(p["name"]), info)
            if p.get("hash"):
                _add(f"hash:{p['hash']}", info)

    return wishlist


def _resolve_vendor_hashes(vendor_filter: str, available_vendor_hashes: set[int]) -> list[int]:
    q = vendor_filter.strip().lower()
    if q in ("", "featured"):
        return [h for h in FEATURED_VENDOR_HASHES if h in available_vendor_hashes]
    if q == "all":
        return sorted(available_vendor_hashes)
    if q.isdigit():
        vh = int(q)
        return [vh] if vh in available_vendor_hashes else []
    for key, vh in VENDOR_HASHES.items():
        if q == key or q in VENDOR_DISPLAY_NAMES.get(vh, "").lower():
            return [vh] if vh in available_vendor_hashes else []
    return []


def _extract_sale_perks(
    sale_key: str,
    sockets_map: dict[str, Any],
    manifest: Any,
) -> list[str]:
    raw_sockets = (sockets_map.get(sale_key) or {}).get("sockets") or []
    perks: list[str] = []
    for s in raw_sockets:
        if not s.get("isVisible", True) or not s.get("isEnabled", True):
            continue
        plug_hash = s.get("plugHash")
        if not plug_hash:
            continue
        defn = manifest.get_item(int(plug_hash)) or {}
        name = (defn.get("name") or "").strip()
        if name:
            perks.append(name)
    return perks[:8]


def inspect_vendors(
    vendors_resp: dict[str, Any],
    manifest: Any,
    *,
    vendor_filter: str = "featured",
    builds_dir: Path | str | None = None,
    owned_hashes: set[int] | None = None,
    gear_only: bool = True,
) -> dict[str, Any]:
    """Parse Bungie GetVendors response, extract perks/stats, and flag items wanted by saved builds."""
    sales_by_vendor = (vendors_resp.get("sales") or {}).get("data") or {}
    item_comps = vendors_resp.get("itemComponents") or {}
    available_hashes = {int(k) for k in sales_by_vendor.keys()}
    target_hashes = _resolve_vendor_hashes(vendor_filter, available_hashes)

    wishlist = _collect_build_wishlist(builds_dir)
    owned = owned_hashes or set()

    vendor_reports: list[dict[str, Any]] = []
    all_build_matches: list[dict[str, Any]] = []

    for vh in target_hashes:
        v_key = str(vh)
        v_name = VENDOR_DISPLAY_NAMES.get(vh, f"Vendor ({vh})")
        sale_items = (sales_by_vendor.get(v_key) or {}).get("saleItems") or {}

        v_comps = item_comps.get(v_key) or {}
        v_sockets = ((v_comps.get("sockets") or {}).get("data")) or {}
        v_stats = ((v_comps.get("stats") or {}).get("data")) or {}

        items_out: list[dict[str, Any]] = []
        for sale_idx, sale in sale_items.items():
            item_hash = int(sale.get("itemHash") or 0)
            if not item_hash:
                continue
            defn = manifest.get_item(item_hash) or {}
            name = defn.get("name") or f"Unknown ({item_hash})"
            bucket_hash = int(defn.get("bucketTypeHash") or 0)
            is_weapon = bucket_hash in WEAPON_BUCKET_HASHES
            is_armor = bucket_hash in ARMOR_BUCKET_HASHES

            if gear_only and not (is_weapon or is_armor):
                continue

            entry: dict[str, Any] = {
                "name": name,
                "itemHash": item_hash,
                "slot": BUCKET_NAMES.get(bucket_hash, ""),
                "tier": defn.get("tierTypeName") or "",
                "type": defn.get("itemTypeDisplayName") or "",
                "owned": item_hash in owned,
            }

            if is_weapon:
                perks = _extract_sale_perks(str(sale_idx), v_sockets, manifest)
                if perks:
                    entry["perks"] = perks
            elif is_armor:
                stats = extract_item_stats(str(sale_idx), v_stats, manifest, armor_only=True)
                if stats:
                    entry["stats"] = stats
                    entry["statTotal"] = armor_stat_total(stats)

            # Check build library wishlist by hash or exact name
            matches = wishlist.get(f"hash:{item_hash}", []) + wishlist.get(name.lower(), [])
            if matches:
                # Deduplicate by (build, slot)
                seen: set[tuple[str, str]] = set()
                unique_matches = []
                for m in matches:
                    sig = (m["build"], m["slot"])
                    if sig not in seen:
                        seen.add(sig)
                        unique_matches.append(m)
                entry["buildMatches"] = unique_matches
                all_build_matches.append(
                    {
                        "vendor": v_name,
                        "item": name,
                        "itemHash": item_hash,
                        "owned": entry["owned"],
                        "builds": unique_matches,
                    }
                )

            items_out.append(entry)

        vendor_reports.append(
            {
                "vendor": v_name,
                "vendorHash": vh,
                "itemCount": len(items_out),
                "items": items_out,
            }
        )

    return {
        "vendorFilter": vendor_filter,
        "vendorCount": len(vendor_reports),
        "buildMatchCount": len(all_build_matches),
        "buildMatches": all_build_matches,
        "vendors": vendor_reports,
        "savedBuildsScanned": len(list_builds(builds_dir)),
    }
