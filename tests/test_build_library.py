import json
import unittest

from destiny2_mcp.build_library import (
    check_build_against_inventory,
    find_build,
    list_builds,
)
from destiny2_mcp.config import BUCKET_HASHES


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
        1616346845: {
            "name": "Prismatic Titan",
            "tierTypeName": "Common",
            "bucketTypeHash": BUCKET_HASHES["subclass"],
            "classType": 0,
        },
        3049715579: {
            "name": "Praxic Blade",
            "tierTypeName": "Exotic",
            "bucketTypeHash": BUCKET_HASHES["kinetic"],
            "classType": 3,
        },
        3371413059: {
            "name": "Throne-Cleaver",
            "tierTypeName": "Legendary",
            "bucketTypeHash": BUCKET_HASHES["power"],
            "classType": 3,
        },
        512777670: {
            "name": "Stronghold",
            "tierTypeName": "Exotic",
            "bucketTypeHash": BUCKET_HASHES["gauntlets"],
            "classType": 0,
        },
        1883377784: {
            "name": "Swordmaster's Helm",
            "tierTypeName": "Legendary",
            "bucketTypeHash": BUCKET_HASHES["helmet"],
            "classType": 0,
        },
        262826703: {
            "name": "Swordmaster's Plate",
            "tierTypeName": "Legendary",
            "bucketTypeHash": BUCKET_HASHES["chest"],
            "classType": 0,
        },
    }

    def get_item(self, item_hash: int):
        return self.ITEMS.get(item_hash)

    def get_stat_name(self, stat_hash: int) -> str:
        return self.STAT_NAMES.get(stat_hash, str(stat_hash))


class BuildLibraryTests(unittest.TestCase):
    def test_list_and_find_example_build(self):
        builds = list_builds(class_filter="Titan", tag="sword")
        self.assertEqual(len(builds), 1)
        self.assertEqual(builds[0]["name"], "Stronghold Swordmaster")
        self.assertEqual(builds[0]["exoticArmor"], "Stronghold")
        self.assertEqual(builds[0]["armorSet"], "Swordmaster")

        # Partial match lookup + JSON serializability (dates converted)
        parsed = find_build("stronghold")
        self.assertIsNotNone(parsed)
        serialized = json.dumps(parsed)
        self.assertIn("Stronghold Swordmaster", serialized)
        self.assertIn("How it plays", parsed["sections"])

    def test_check_build_readiness_detects_owned_missing_and_set_status(self):
        parsed = find_build("Stronghold Swordmaster")
        manifest = FakeManifest()
        profile = {
            "characters": {"data": {"c_titan": {"classType": 0}}},
            "profileInventory": {
                "data": {
                    "items": [
                        {"itemHash": 3049715579, "itemInstanceId": "w_praxic", "bucketHash": BUCKET_HASHES["vault"]},
                        {"itemHash": 3371413059, "itemInstanceId": "w_cleaver", "bucketHash": BUCKET_HASHES["vault"]},
                        {"itemHash": 1883377784, "itemInstanceId": "a_helm", "bucketHash": BUCKET_HASHES["vault"]},
                        {"itemHash": 262826703, "itemInstanceId": "a_chest", "bucketHash": BUCKET_HASHES["vault"]},
                    ]
                }
            },
            "characterEquipment": {
                "data": {
                    "c_titan": {
                        "items": [
                            {"itemHash": 1616346845, "itemInstanceId": "sub_pris", "bucketHash": BUCKET_HASHES["subclass"]},
                            {"itemHash": 512777670, "itemInstanceId": "a_stronghold", "bucketHash": BUCKET_HASHES["gauntlets"]},
                        ]
                    }
                }
            },
            "characterInventories": {"data": {"c_titan": {"items": []}}},
            "itemComponents": {
                "instances": {
                    "data": {
                        "a_stronghold": {"primaryStat": {"value": 2010}},
                        "a_helm": {"primaryStat": {"value": 2005}},
                    }
                },
                "stats": {
                    "data": {
                        "a_stronghold": {
                            "stats": {
                                "2996146975": {"statHash": 2996146975, "value": 24},
                                "4244567218": {"statHash": 4244567218, "value": 20},
                            }
                        }
                    }
                },
            },
        }

        report = check_build_against_inventory(
            parsed,
            profile,
            manifest,
            character_id="c_titan",
            class_type=0,
        )

        # Core armor set needs 4 pieces, player only owns 2 -> not ready
        self.assertFalse(report["classMismatch"])
        self.assertFalse(report["ready"])
        self.assertEqual(report["armorSetStatus"]["ownedSlotsCount"], 2)
        self.assertFalse(report["armorSetStatus"]["meetsRequirement"])
        self.assertEqual(set(report["armorSetStatus"]["missingSlots"]), {"legs", "class"})

        # Convened Recurve (flex energy weapon) is missing
        missing_names = [m["requested"] for m in report["missing"]]
        self.assertEqual(missing_names, ["Convened Recurve"])
        self.assertFalse(report["missing"][0]["core"])

        # Stronghold match carries its component 304 stats
        exotic_match = next(m for m in report["matched"] if m["requested"] == "Stronghold")
        self.assertEqual(exotic_match["bestMatch"]["stats"]["Weapons"], 24)
        self.assertEqual(exotic_match["bestMatch"]["statTotal"], 44)


if __name__ == "__main__":
    unittest.main()
