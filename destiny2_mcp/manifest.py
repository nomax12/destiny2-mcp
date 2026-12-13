"""Local SQLite cache for Bungie Destiny 2 Manifest definitions."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

import httpx

from .config import (
    BUNGIE_BASE_URL,
    MANIFEST_DB_PATH,
    MANIFEST_META_PATH,
    ensure_data_dirs,
)

MANIFEST_TABLES = [
    "DestinyInventoryItemDefinition",
    "DestinyLoadoutNameDefinition",
    "DestinyLoadoutIconDefinition",
    "DestinyLoadoutColorDefinition",
    "DestinyInventoryBucketDefinition",
    "DestinyStatDefinition",
    "DestinySocketCategoryDefinition",
]


class ManifestStore:
    """Downloads and caches key Destiny 2 manifest tables in local SQLite."""

    def __init__(self, api_key: str) -> None:
        self.api_key = api_key
        self._conn: sqlite3.Connection | None = None

    def _get_conn(self) -> sqlite3.Connection:
        ensure_data_dirs()
        if self._conn is None:
            self._conn = sqlite3.connect(MANIFEST_DB_PATH)
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._init_schema(self._conn)
        return self._conn

    @staticmethod
    def _init_schema(conn: sqlite3.Connection) -> None:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS definitions (
                table_name TEXT NOT NULL,
                hash INTEGER NOT NULL,
                name TEXT NOT NULL DEFAULT '',
                name_lower TEXT NOT NULL DEFAULT '',
                item_type_display TEXT NOT NULL DEFAULT '',
                tier_type TEXT NOT NULL DEFAULT '',
                bucket_hash INTEGER NOT NULL DEFAULT 0,
                class_type INTEGER NOT NULL DEFAULT 3,
                data_json TEXT NOT NULL,
                PRIMARY KEY (table_name, hash)
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_def_name ON definitions (table_name, name_lower)"
        )
        conn.commit()

    def get_cached_version(self) -> str | None:
        if not MANIFEST_META_PATH.exists():
            return None
        try:
            meta = json.loads(MANIFEST_META_PATH.read_text(encoding="utf-8"))
            return meta.get("version")
        except Exception:
            return None

    async def ensure_loaded(self, force: bool = False) -> dict[str, Any]:
        """Download or update manifest tables if missing or version changed."""
        if not force and MANIFEST_DB_PATH.exists() and self.get_cached_version():
            conn = self._get_conn()
            count = conn.execute(
                "SELECT COUNT(*) FROM definitions WHERE table_name = 'DestinyInventoryItemDefinition'"
            ).fetchone()[0]
            if count > 0:
                return {"status": "cached", "version": self.get_cached_version(), "items": count}

        headers = {"X-API-Key": self.api_key}
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.get(f"{BUNGIE_BASE_URL}/Destiny2/Manifest/", headers=headers)
            resp.raise_for_status()
            payload = resp.json()
            if payload.get("ErrorCode", 1) != 1:
                raise RuntimeError(f"Bungie manifest error: {payload.get('Message')}")

            manifest = payload["Response"]
            version = manifest["version"]
            en_paths = manifest["jsonWorldComponentContentPaths"]["en"]

            if not force and version == self.get_cached_version():
                return {"status": "up_to_date", "version": version}

            conn = self._get_conn()
            total_rows = 0
            for table in MANIFEST_TABLES:
                rel_path = en_paths.get(table)
                if not rel_path:
                    continue
                url = f"https://www.bungie.net{rel_path}"
                t_resp = await client.get(url)
                t_resp.raise_for_status()
                table_data: dict[str, dict[str, Any]] = t_resp.json()

                conn.execute("DELETE FROM definitions WHERE table_name = ?", (table,))
                rows = []
                for hash_str, item in table_data.items():
                    h = int(hash_str)
                    display = item.get("displayProperties") or {}
                    name = (display.get("name") or item.get("name") or "").strip()
                    item_type_display = (item.get("itemTypeDisplayName") or "").strip()
                    inv = item.get("inventory") or {}
                    tier_type = (inv.get("tierTypeName") or "").strip()
                    bucket_hash = int(inv.get("bucketTypeHash") or 0)
                    class_type = int(item.get("classType", 3))

                    # Store a slimmed version for inventory items so SQLite stays small & fast
                    if table == "DestinyInventoryItemDefinition":
                        slim = {
                            "hash": h,
                            "name": name,
                            "description": display.get("description", ""),
                            "itemTypeDisplayName": item_type_display,
                            "tierTypeName": tier_type,
                            "bucketTypeHash": bucket_hash,
                            "classType": class_type,
                            "defaultDamageType": item.get("defaultDamageType", 0),
                            "breakerType": item.get("breakerType", 0),
                            "equippable": item.get("equippable", False),
                            "plug": item.get("plug", {}),
                            "sockets": {
                                "socketCategories": (item.get("sockets") or {}).get(
                                    "socketCategories", []
                                )
                            }
                            if item.get("sockets")
                            else None,
                        }
                        raw_json = json.dumps(slim, separators=(",", ":"))
                    else:
                        raw_json = json.dumps(item, separators=(",", ":"))

                    rows.append(
                        (
                            table,
                            h,
                            name,
                            name.lower(),
                            item_type_display,
                            tier_type,
                            bucket_hash,
                            class_type,
                            raw_json,
                        )
                    )

                conn.executemany(
                    """
                    INSERT OR REPLACE INTO definitions (
                        table_name, hash, name, name_lower,
                        item_type_display, tier_type, bucket_hash, class_type, data_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    rows,
                )
                total_rows += len(rows)

            conn.commit()
            ensure_data_dirs()
            MANIFEST_META_PATH.write_text(
                json.dumps({"version": version}, indent=2), encoding="utf-8"
            )
            return {"status": "updated", "version": version, "rows": total_rows}

    def get_definition(self, table_name: str, item_hash: int) -> dict[str, Any] | None:
        conn = self._get_conn()
        row = conn.execute(
            "SELECT data_json FROM definitions WHERE table_name = ? AND hash = ?",
            (table_name, int(item_hash)),
        ).fetchone()
        if not row:
            return None
        return json.loads(row[0])

    def get_item(self, item_hash: int) -> dict[str, Any] | None:
        return self.get_definition("DestinyInventoryItemDefinition", item_hash)

    def get_item_name(self, item_hash: int) -> str:
        item = self.get_item(item_hash)
        if not item:
            return f"Unknown ({item_hash})"
        return item.get("name") or f"Unnamed ({item_hash})"

    def get_loadout_name(self, name_hash: int) -> str:
        if not name_hash:
            return ""
        defn = self.get_definition("DestinyLoadoutNameDefinition", name_hash)
        if not defn:
            return ""
        return defn.get("name") or ""

    def get_stat_name(self, stat_hash: int) -> str:
        defn = self.get_definition("DestinyStatDefinition", stat_hash)
        if not defn:
            return str(stat_hash)
        return (defn.get("displayProperties") or {}).get("name") or str(stat_hash)

    def search_plugs_by_name(self, query: str, limit: int = 15) -> list[dict[str, Any]]:
        """Search manifest for mods, shaders, ornaments, perks, aspects, fragments by name."""
        conn = self._get_conn()
        q = f"%{query.strip().lower()}%"
        rows = conn.execute(
            """
            SELECT hash, name, item_type_display, tier_type, data_json
            FROM definitions
            WHERE table_name = 'DestinyInventoryItemDefinition'
              AND name_lower LIKE ?
            LIMIT ?
            """,
            (q, limit * 3),
        ).fetchall()

        results = []
        for h, name, display_type, tier, data_json in rows:
            data = json.loads(data_json)
            plug = data.get("plug") or {}
            if plug.get("plugCategoryIdentifier"):
                results.append(
                    {
                        "hash": h,
                        "name": name,
                        "type": display_type,
                        "tier": tier,
                        "plugCategoryIdentifier": plug.get("plugCategoryIdentifier"),
                        "description": data.get("description", ""),
                    }
                )
            if len(results) >= limit:
                break
        return results
