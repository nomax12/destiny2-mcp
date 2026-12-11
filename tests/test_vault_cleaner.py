import unittest

from destiny2_mcp.config import BUCKET_HASHES
from destiny2_mcp.vault_cleaner import analyze_vault


class FakeManifest:
    STAT_NAMES = {
        2996146975: "Weapons",
        392767087: "Health",
        1943323491: "Class",
        1735777505: "Grenade",
        144602215: "Super",
        4244567218: "Melee",
    }

    ITEMS = {
        2001: {
            "name": "Apex Predator",
            "tierTypeName": "Legendary",
            "bucketTypeHash": BUCKET_HASHES["power"],
            "classType": 3,
            "defaultDamageType": 3,
        },
        2002: {
            "name": "Swordmaster's Plate",
            "tierTypeName": "Legendary",
            "bucketTypeHash": BUCKET_HASHES["chest"],
            "classType": 0,
        },
        9001: {"name": "Reconstruction", "itemTypeDisplayName": "Trait"},
        9002: {"name": "Bait and Switch", "itemTypeDisplayName": "Trait"},
        9003: {"name": "Cursed Azure", "itemTypeDisplayName": "Shader"},
    }

    def get_item(self, item_hash: int):
        return self.ITEMS.get(item_hash)

    def get_stat_name(self, stat_hash: int) -> str:
        return self.STAT_NAMES.get(stat_hash, str(stat_hash))


class VaultCleanerTests(unittest.TestCase):
    def test_detects_duplicate_weapons_and_low_stat_armor(self):
        manifest = FakeManifest()
        profile = {
            "characters": {"data": {"c_titan": {"classType": 0}}},
            "profileInventory": {
                "data": {
                    "items": [
                        {"itemHash": 2001, "itemInstanceId": "apex_1", "state": 1, "bucketHash": BUCKET_HASHES["vault"]},
                        {"itemHash": 2001, "itemInstanceId": "apex_2", "state": 0, "bucketHash": BUCKET_HASHES["vault"]},
                        {"itemHash": 2002, "itemInstanceId": "chest_low", "state": 0, "bucketHash": BUCKET_HASHES["vault"]},
                        {"itemHash": 2002, "itemInstanceId": "chest_high", "state": 1, "bucketHash": BUCKET_HASHES["vault"]},
                    ]
                }
            },
            "characterEquipment": {"data": {"c_titan": {"items": []}}},
            "characterInventories": {"data": {"c_titan": {"items": []}}},
            "itemComponents": {
                "instances": {
                    "data": {
                        "apex_1": {"primaryStat": {"value": 2010}},
                        "apex_2": {"primaryStat": {"value": 2000}},
                        "chest_low": {"primaryStat": {"value": 2000}},
                        "chest_high": {"primaryStat": {"value": 2010}},
                    }
                },
                "sockets": {
                    "data": {
                        "apex_1": {
                            "sockets": [
                                {"plugHash": 9001, "isVisible": True, "isEnabled": True},
                                {"plugHash": 9002, "isVisible": True, "isEnabled": True},
                                {"plugHash": 9003, "isVisible": True, "isEnabled": True},  # shader filtered out
                            ]
                        }
                    }
                },
                "stats": {
                    "data": {
                        "chest_low": {
                            "stats": {
                                "2996146975": {"statHash": 2996146975, "value": 15},
                                "4244567218": {"statHash": 4244567218, "value": 15},
                                "392767087": {"statHash": 392767087, "value": 22},
                            }
                        },
                        "chest_high": {
                            "stats": {
                                "2996146975": {"statHash": 2996146975, "value": 30},
                                "4244567218": {"statHash": 4244567218, "value": 20},
                                "392767087": {"statHash": 392767087, "value": 18},
                            }
                        },
                    }
                },
            },
        }

        report = analyze_vault(profile, manifest, low_stat_threshold=60)
        self.assertEqual(report["vaultUsage"]["used"], 4)
        self.assertEqual(report["vaultUsage"]["weaponsInVault"], 2)
        self.assertEqual(report["vaultUsage"]["armorInVault"], 2)
        self.assertEqual(report["duplicateGroupCount"], 2)

        apex_group = next(g for g in report["duplicateGroups"] if g["name"] == "Apex Predator")
        self.assertEqual(apex_group["count"], 2)
        self.assertEqual(apex_group["lockedCount"], 1)
        # Locked copy sorted first, shader excluded from perks
        self.assertEqual(apex_group["copies"][0]["itemInstanceId"], "apex_1")
        self.assertEqual(apex_group["copies"][0]["perks"], ["Reconstruction", "Bait and Switch"])

        # Only the unlocked 52-stat chest is flagged as low-stat
        self.assertEqual(report["lowStatArmorCount"], 1)
        self.assertEqual(report["lowStatArmor"][0]["itemInstanceId"], "chest_low")
        self.assertEqual(report["lowStatArmor"][0]["statTotal"], 52)


if __name__ == "__main__":
    unittest.main()
