"""Async Bungie.net Destiny 2 API client with automatic OAuth token refresh."""

from __future__ import annotations

import asyncio
import base64
import time
from typing import Any

import httpx

from .config import (
    BUCKET_HASHES,
    BUNGIE_BASE_URL,
    BUNGIE_OAUTH_TOKEN_URL,
    Settings,
    load_tokens,
    save_tokens,
)


class BungieAPIError(RuntimeError):
    """Raised when Bungie returns a non-success ErrorCode."""

    def __init__(self, error_code: int, error_status: str, message: str) -> None:
        self.error_code = error_code
        self.error_status = error_status
        self.api_message = message
        hint = ""
        if error_status == "DestinyCannotPerformActionAtThisLocation":
            hint = (
                " (Bungie blocks equipping/mod swaps while in an active combat zone. "
                "Go to Orbit or a Social Space like the Tower/HELM, or use transfer_item to move gear to your pockets.)"
            )
        super().__init__(f"Bungie API error [{error_code} {error_status}]: {message}{hint}")


class BungieClient:
    """Handles OAuth tokens, profile queries, transfers, equips, loadouts, and sockets."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._token_lock = asyncio.Lock()
        self._membership_cache: tuple[int, str] | None = None

    def _basic_auth_header(self) -> str:
        raw = f"{self.settings.client_id}:{self.settings.client_secret}".encode("utf-8")
        return "Basic " + base64.b64encode(raw).decode("ascii")

    async def _ensure_access_token(self) -> str:
        async with self._token_lock:
            tokens = load_tokens()
            if not tokens or not tokens.get("access_token"):
                raise RuntimeError(
                    "Not authenticated with Bungie yet. Run `python auth.py` once to log in."
                )

            expires_at = float(tokens.get("expires_at", 0))
            # Refresh if within 2 minutes of expiry
            if time.time() < expires_at - 120:
                return str(tokens["access_token"])

            refresh_token = tokens.get("refresh_token")
            if not refresh_token:
                raise RuntimeError(
                    "Access token expired and no refresh token is saved. Run `python auth.py` again."
                )

            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(
                    BUNGIE_OAUTH_TOKEN_URL,
                    headers={
                        "Authorization": self._basic_auth_header(),
                        "Content-Type": "application/x-www-form-urlencoded",
                    },
                    data={
                        "grant_type": "refresh_token",
                        "refresh_token": refresh_token,
                    },
                )
                if resp.status_code != 200:
                    raise RuntimeError(
                        f"Failed to refresh Bungie OAuth token ({resp.status_code}): {resp.text}. "
                        "Re-run `python auth.py`."
                    )
                new_tokens = resp.json()
                now = time.time()
                new_tokens["obtained_at"] = now
                new_tokens["expires_at"] = now + int(new_tokens.get("expires_in", 3600))
                if "refresh_expires_in" in new_tokens:
                    new_tokens["refresh_expires_at"] = now + int(new_tokens["refresh_expires_in"])
                save_tokens(new_tokens)
                return str(new_tokens["access_token"])

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> Any:
        token = await self._ensure_access_token()
        headers = {
            "X-API-Key": self.settings.api_key,
            "Authorization": f"Bearer {token}",
        }
        if json_body is not None:
            headers["Content-Type"] = "application/json"

        url = f"{BUNGIE_BASE_URL}{path}"
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.request(
                method, url, headers=headers, params=params, json=json_body
            )
            data = resp.json()

        error_code = data.get("ErrorCode", 1)
        if error_code != 1:
            raise BungieAPIError(
                error_code=error_code,
                error_status=data.get("ErrorStatus", "Unknown"),
                message=data.get("Message", "Unknown Bungie error"),
            )
        return data.get("Response")

    async def get_primary_membership(self) -> tuple[int, str]:
        """Return (membershipType, destinyMembershipId), honoring Cross-Save."""
        if self._membership_cache is not None:
            return self._membership_cache

        resp = await self.request("GET", "/User/GetMembershipsForCurrentUser/")
        destiny_memberships = resp.get("destinyMemberships") or []
        if not destiny_memberships:
            raise RuntimeError("No Destiny 2 memberships found for this Bungie account.")

        primary_id = resp.get("primaryMembershipId")
        chosen = None
        if primary_id:
            for m in destiny_memberships:
                if str(m.get("membershipId")) == str(primary_id):
                    chosen = m
                    break
        if chosen is None:
            # Prefer cross-save primary if set
            for m in destiny_memberships:
                if m.get("crossSaveOverride") and m.get("crossSaveOverride") == m.get(
                    "membershipType"
                ):
                    chosen = m
                    break
        if chosen is None:
            chosen = destiny_memberships[0]

        result = (int(chosen["membershipType"]), str(chosen["membershipId"]))
        self._membership_cache = result
        return result

    async def get_profile(self, components: list[int]) -> dict[str, Any]:
        membership_type, membership_id = await self.get_primary_membership()
        comp_str = ",".join(str(c) for c in components)
        return await self.request(
            "GET",
            f"/Destiny2/{membership_type}/Profile/{membership_id}/",
            params={"components": comp_str},
        )

    async def get_player_profile(
        self, membership_type: int, membership_id: str, components: list[int]
    ) -> dict[str, Any]:
        """Fetch another player's profile. Bungie omits sections their privacy settings hide."""
        return await self.request(
            "GET",
            f"/Destiny2/{int(membership_type)}/Profile/{membership_id}/",
            params={"components": ",".join(str(c) for c in components)},
        )

    async def get_linked_profiles(self, membership_id: str) -> dict[str, Any]:
        """Look up the platforms behind a membership ID when its type is unknown (-1 = any)."""
        return await self.request("GET", f"/Destiny2/-1/Profile/{membership_id}/LinkedProfiles/")

    async def search_player(self, name: str, code: int) -> list[dict[str, Any]]:
        """Find a player's Destiny memberships by exact Bungie name and code (Name#1234)."""
        return await self.request(
            "POST",
            "/Destiny2/SearchDestinyPlayerByBungieName/-1/",
            json_body={"displayName": name, "displayNameCode": int(code)},
        )

    async def transfer_item_raw(
        self,
        *,
        item_hash: int,
        item_instance_id: str,
        character_id: str,
        transfer_to_vault: bool,
        stack_size: int = 1,
    ) -> Any:
        membership_type, _ = await self.get_primary_membership()
        return await self.request(
            "POST",
            "/Destiny2/Actions/Items/TransferItem/",
            json_body={
                "itemReferenceHash": int(item_hash),
                "stackSize": int(stack_size),
                "transferToVault": bool(transfer_to_vault),
                "itemId": str(item_instance_id or "0"),
                "characterId": str(character_id),
                "membershipType": membership_type,
            },
        )

    async def pull_from_postmaster(
        self,
        *,
        item_hash: int,
        item_instance_id: str,
        character_id: str,
        stack_size: int = 1,
    ) -> Any:
        membership_type, _ = await self.get_primary_membership()
        return await self.request(
            "POST",
            "/Destiny2/Actions/Items/PullFromPostmaster/",
            json_body={
                "itemReferenceHash": int(item_hash),
                "stackSize": int(stack_size),
                "itemId": str(item_instance_id or "0"),
                "characterId": str(character_id),
                "membershipType": membership_type,
            },
        )

    async def equip_item(self, *, item_instance_id: str, character_id: str) -> Any:
        membership_type, _ = await self.get_primary_membership()
        return await self.request(
            "POST",
            "/Destiny2/Actions/Items/EquipItem/",
            json_body={
                "itemId": str(item_instance_id),
                "characterId": str(character_id),
                "membershipType": membership_type,
            },
        )

    async def equip_items(self, *, item_instance_ids: list[str], character_id: str) -> Any:
        membership_type, _ = await self.get_primary_membership()
        return await self.request(
            "POST",
            "/Destiny2/Actions/Items/EquipItems/",
            json_body={
                "itemIds": [str(i) for i in item_instance_ids],
                "characterId": str(character_id),
                "membershipType": membership_type,
            },
        )

    async def equip_loadout(self, *, loadout_index: int, character_id: str) -> Any:
        membership_type, _ = await self.get_primary_membership()
        return await self.request(
            "POST",
            "/Destiny2/Actions/Loadouts/EquipLoadout/",
            json_body={
                "loadoutIndex": int(loadout_index),
                "characterId": str(character_id),
                "membershipType": membership_type,
            },
        )

    async def insert_socket_plug_free(
        self,
        *,
        item_instance_id: str,
        socket_index: int,
        plug_item_hash: int,
        character_id: str,
        socket_array_type: int = 0,
    ) -> Any:
        membership_type, _ = await self.get_primary_membership()
        return await self.request(
            "POST",
            "/Destiny2/Actions/Items/InsertSocketPlugFree/",
            json_body={
                "itemId": str(item_instance_id),
                "plug": {
                    "socketIndex": int(socket_index),
                    "socketArrayType": int(socket_array_type),
                    "plugItemHash": int(plug_item_hash),
                },
                "characterId": str(character_id),
                "membershipType": membership_type,
            },
        )

    async def set_lock_state(
        self,
        *,
        item_instance_id: str,
        character_id: str,
        locked: bool,
    ) -> Any:
        """Lock or unlock an instanced item on the account."""
        membership_type, _ = await self.get_primary_membership()
        return await self.request(
            "POST",
            "/Destiny2/Actions/Items/SetLockState/",
            json_body={
                "state": bool(locked),
                "itemId": str(item_instance_id),
                "characterId": str(character_id),
                "membershipType": membership_type,
            },
        )

    async def get_vendors(
        self,
        *,
        character_id: str,
        components: list[int] | None = None,
    ) -> dict[str, Any]:
        """Fetch live vendor inventories and sales for a character (default components 400,402,300,304,305)."""
        membership_type, membership_id = await self.get_primary_membership()
        comps = components or [400, 402, 300, 304, 305]
        comp_str = ",".join(str(c) for c in comps)
        return await self.request(
            "GET",
            f"/Destiny2/{membership_type}/Profile/{membership_id}/Character/{character_id}/Vendors/",
            params={"components": comp_str},
        )

    async def locate_instance(
        self, item_instance_id: str, profile: dict[str, Any] | None = None
    ) -> dict[str, Any] | None:
        """Find where an instanced item currently lives (vault, character inventory, equipped, or postmaster)."""
        if profile is None:
            profile = await self.get_profile([102, 201, 205])

        target = str(item_instance_id)

        # Check Vault (profileInventory)
        for item in (profile.get("profileInventory") or {}).get("data", {}).get("items", []):
            if str(item.get("itemInstanceId")) == target:
                return {
                    "location": "vault",
                    "characterId": None,
                    "itemHash": int(item["itemHash"]),
                    "bucketHash": int(item.get("bucketHash", 0)),
                    "equipped": False,
                }

        # Check Character Equipment
        for char_id, char_data in (profile.get("characterEquipment") or {}).get("data", {}).items():
            for item in char_data.get("items", []):
                if str(item.get("itemInstanceId")) == target:
                    return {
                        "location": "equipped",
                        "characterId": str(char_id),
                        "itemHash": int(item["itemHash"]),
                        "bucketHash": int(item.get("bucketHash", 0)),
                        "equipped": True,
                    }

        # Check Character Inventories (including Postmaster)
        for char_id, char_data in (profile.get("characterInventories") or {}).get("data", {}).items():
            for item in char_data.get("items", []):
                if str(item.get("itemInstanceId")) == target:
                    is_postmaster = int(item.get("bucketHash", 0)) == BUCKET_HASHES["postmaster"]
                    return {
                        "location": "postmaster" if is_postmaster else "inventory",
                        "characterId": str(char_id),
                        "itemHash": int(item["itemHash"]),
                        "bucketHash": int(item.get("bucketHash", 0)),
                        "equipped": False,
                    }

        return None

    async def smart_move_to_character(
        self,
        *,
        item_instance_id: str,
        target_character_id: str,
        profile: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Move an instanced item from anywhere (vault, postmaster, or another character) to target_character_id."""
        loc = await self.locate_instance(item_instance_id, profile=profile)
        if not loc:
            raise RuntimeError(f"Item instance {item_instance_id} not found on your account.")

        item_hash = loc["itemHash"]
        src_location = loc["location"]
        src_char = loc["characterId"]
        target_char = str(target_character_id)

        if src_char == target_char and src_location in ("inventory", "equipped"):
            return {"moved": False, "note": f"Already on target character ({src_location}).", "itemHash": item_hash}

        if src_location == "postmaster":
            await self.pull_from_postmaster(
                item_hash=item_hash,
                item_instance_id=item_instance_id,
                character_id=src_char,
            )
            if src_char == target_char:
                return {"moved": True, "route": "postmaster -> target", "itemHash": item_hash}
            # Now move from src_char -> vault -> target_char
            await self.transfer_item_raw(
                item_hash=item_hash,
                item_instance_id=item_instance_id,
                character_id=src_char,
                transfer_to_vault=True,
            )
            await self.transfer_item_raw(
                item_hash=item_hash,
                item_instance_id=item_instance_id,
                character_id=target_char,
                transfer_to_vault=False,
            )
            return {"moved": True, "route": "postmaster -> vault -> target", "itemHash": item_hash}

        if src_location == "vault":
            await self.transfer_item_raw(
                item_hash=item_hash,
                item_instance_id=item_instance_id,
                character_id=target_char,
                transfer_to_vault=False,
            )
            return {"moved": True, "route": "vault -> target", "itemHash": item_hash}

        if src_location == "equipped" and src_char != target_char:
            raise RuntimeError(
                f"Item {item_instance_id} is currently EQUIPPED on another character ({src_char}). "
                "Unequip it on that character first before transferring."
            )

        # In another character's inventory -> vault -> target
        await self.transfer_item_raw(
            item_hash=item_hash,
            item_instance_id=item_instance_id,
            character_id=src_char,
            transfer_to_vault=True,
        )
        await self.transfer_item_raw(
            item_hash=item_hash,
            item_instance_id=item_instance_id,
            character_id=target_char,
            transfer_to_vault=False,
        )
        return {"moved": True, "route": f"character({src_char}) -> vault -> target", "itemHash": item_hash}

    async def smart_move_to_vault(
        self,
        *,
        item_instance_id: str,
        profile: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Move an instanced item from a character's inventory (or postmaster) into the vault."""
        loc = await self.locate_instance(item_instance_id, profile=profile)
        if not loc:
            raise RuntimeError(f"Item instance {item_instance_id} not found on your account.")

        if loc["location"] == "vault":
            return {"moved": False, "note": "Already in the Vault.", "itemHash": loc["itemHash"]}
        if loc["location"] == "equipped":
            raise RuntimeError(
                f"Item {item_instance_id} is currently equipped on character {loc['characterId']}. "
                "Equip another item in that slot first."
            )

        char_id = loc["characterId"]
        item_hash = loc["itemHash"]
        if loc["location"] == "postmaster":
            await self.pull_from_postmaster(
                item_hash=item_hash,
                item_instance_id=item_instance_id,
                character_id=char_id,
            )

        await self.transfer_item_raw(
            item_hash=item_hash,
            item_instance_id=item_instance_id,
            character_id=char_id,
            transfer_to_vault=True,
        )
        return {"moved": True, "route": f"character({char_id}) -> vault", "itemHash": item_hash}
