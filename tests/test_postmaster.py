import unittest

from destiny2_mcp.bungie_client import BungieAPIError
from destiny2_mcp.config import BUCKET_HASHES
from destiny2_mcp.postmaster import (
    CHARACTER_BUCKET_CAPACITY,
    POSTMASTER_CAPACITY,
    inspect_postmaster,
    rescue_postmaster,
)


class FakeManifest:
    ITEMS = {
        1001: {
            "name": "Gjallarhorn",
            "tierTypeName": "Exotic",
            "itemTypeDisplayName": "Rocket Launcher",
            "bucketTypeHash": BUCKET_HASHES["power"],
        },
        1002: {
            "name": "Ascendant Shard",
            "tierTypeName": "Exotic",
            "itemTypeDisplayName": "Material",
            "bucketTypeHash": 1469714392,  # Consumables
        },
        1003: {
            "name": "Prime Engram",
            "tierTypeName": "Legendary",
            "itemTypeDisplayName": "Prime Engram",
            "bucketTypeHash": BUCKET_HASHES["engrams"],
        },
        1004: {
            "name": "Edge Transit",
            "tierTypeName": "Legendary",
            "itemTypeDisplayName": "Grenade Launcher",
            "bucketTypeHash": BUCKET_HASHES["power"],
        },
    }

    def get_item(self, item_hash: int):
        return self.ITEMS.get(item_hash)

    def get_item_name(self, item_hash: int) -> str:
        return (self.ITEMS.get(item_hash) or {}).get("name", f"Unknown ({item_hash})")


class FakeClient:
    def __init__(self, *, fail_hashes: set[int] | None = None):
        self.pulls: list[dict] = []
        self.transfers: list[dict] = []
        self.fail_hashes = fail_hashes or set()

    async def pull_from_postmaster(self, *, item_hash, item_instance_id, character_id, stack_size=1):
        if item_hash in self.fail_hashes:
            raise BungieAPIError(1623, "DestinyItemNotFound", "Stack full")
        self.pulls.append(
            {
                "item_hash": item_hash,
                "item_instance_id": item_instance_id,
                "character_id": character_id,
                "stack_size": stack_size,
            }
        )

    async def transfer_item_raw(self, *, item_hash, item_instance_id, character_id, transfer_to_vault, stack_size=1):
        self.transfers.append(
            {
                "item_hash": item_hash,
                "item_instance_id": item_instance_id,
                "character_id": character_id,
                "transfer_to_vault": transfer_to_vault,
            }
        )


class PostmasterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.manifest = FakeManifest()

    def test_inspect_postmaster_flags_capacity_and_high_value(self):
        # 18 items -> critical status
        pm_items = [
            {"itemHash": 1001, "itemInstanceId": "ex_gally", "bucketHash": BUCKET_HASHES["postmaster"]},
            {"itemHash": 1002, "quantity": 3, "bucketHash": BUCKET_HASHES["postmaster"]},
            {"itemHash": 1003, "bucketHash": BUCKET_HASHES["postmaster"]},
        ] + [
            {"itemHash": 1004, "itemInstanceId": f"gl_{i}", "bucketHash": BUCKET_HASHES["postmaster"]}
            for i in range(15)
        ]

        profile = {
            "characters": {"data": {"c_titan": {"classType": 0}}},
            "characterInventories": {"data": {"c_titan": {"items": pm_items}}},
            "itemComponents": {"instances": {"data": {"ex_gally": {"primaryStat": {"value": 2010}}}}},
        }

        report = inspect_postmaster(profile, self.manifest)
        self.assertEqual(report["overallStatus"], "critical")
        char_rep = report["characters"][0]
        self.assertEqual(char_rep["count"], 18)
        self.assertEqual(char_rep["freeSlots"], POSTMASTER_CAPACITY - 18)
        self.assertEqual(char_rep["highValueCount"], 3)

        engram = next(it for it in char_rep["items"] if it["name"] == "Prime Engram")
        self.assertFalse(engram["pullable"])

    async def test_rescue_postmaster_clears_full_pocket_skips_engram_and_handles_errors(self):
        # Fill power pocket to 9/9 so pulling Gjallarhorn requires moving one pocket item to Vault first
        pocket_items = [
            {"itemHash": 1004, "itemInstanceId": f"pocket_{i}", "bucketHash": BUCKET_HASHES["power"]}
            for i in range(CHARACTER_BUCKET_CAPACITY)
        ]
        pm_items = [
            {"itemHash": 1004, "itemInstanceId": "pm_edge", "bucketHash": BUCKET_HASHES["postmaster"]},
            {"itemHash": 1001, "itemInstanceId": "pm_gally", "bucketHash": BUCKET_HASHES["postmaster"]},
            {"itemHash": 1002, "quantity": 2, "bucketHash": BUCKET_HASHES["postmaster"]},
            {"itemHash": 1003, "bucketHash": BUCKET_HASHES["postmaster"]},
        ]
        profile = {
            "characters": {"data": {"c_titan": {"classType": 0}}},
            "characterInventories": {"data": {"c_titan": {"items": pocket_items + pm_items}}},
            "itemComponents": {"instances": {"data": {}}},
        }

        # Dry run makes zero API calls
        dry_client = FakeClient()
        dry_res = await rescue_postmaster(
            dry_client,
            self.manifest,
            character_id="c_titan",
            profile=profile,
            dry_run=True,
        )
        self.assertEqual(len(dry_client.pulls), 0)
        self.assertEqual(dry_res["rescuedCount"], 3)
        self.assertEqual(dry_res["skippedCount"], 1)

        # Live run with Ascendant Shard stack capped (simulated error)
        client = FakeClient(fail_hashes={1002})
        res = await rescue_postmaster(
            client,
            self.manifest,
            character_id="c_titan",
            profile=profile,
            move_to_vault=True,
        )
        # Gjallarhorn & Edge Transit rescued to Vault; Prime Engram skipped; Ascendant Shard failed gracefully
        self.assertEqual(res["rescuedCount"], 2)
        self.assertEqual(res["skippedCount"], 1)
        self.assertEqual(res["failedCount"], 1)
        self.assertEqual(len(res["pocketClears"]), 1)
        # High-value Gjallarhorn was pulled before Legendary Edge Transit
        self.assertEqual([p["item_instance_id"] for p in client.pulls], ["pm_gally", "pm_edge"])


if __name__ == "__main__":
    unittest.main()
