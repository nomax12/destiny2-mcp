import unittest

from destiny2_mcp.activity_prep import check_champion_and_dungeon_prep
from destiny2_mcp.config import BUCKET_HASHES


class FakeManifest:
    STAT_NAMES = {
        2996146975: "Weapons",
        392767087: "Health",
    }

    ITEMS = {
        3001: {
            "name": "Arbalest",
            "bucketTypeHash": BUCKET_HASHES["kinetic"],
            "defaultDamageType": 1,
            "breakerType": 1,  # Intrinsic Anti-Barrier
            "description": "Strong against Barrier Champions.",
        },
        3002: {
            "name": "Apex Predator",
            "bucketTypeHash": BUCKET_HASHES["power"],
            "defaultDamageType": 3,  # Solar
            "breakerType": 0,
            "description": "",
        },
        3003: {
            "name": "Prismatic Titan",
            "bucketTypeHash": BUCKET_HASHES["subclass"],
            "defaultDamageType": 0,
        },
        3004: {
            "name": "Swordmaster's Plate",
            "bucketTypeHash": BUCKET_HASHES["chest"],
        },
        3005: {
            "name": "Swordmaster's Helm",
            "bucketTypeHash": BUCKET_HASHES["helmet"],
        },
        # Plugs / aspects / mods
        8001: {
            "name": "Drengr's Lash",
            "description": "Barricade sends a wave that Suspends targets.",
        },
        8002: {
            "name": "Concussive Dampener",
            "description": "Reduces incoming area-of-effect damage from combatants.",
        },
        8003: {
            "name": "Solar Siphon",
            "description": "Rapid Solar weapon final blows create an Orb of Power.",
        },
    }

    def get_item(self, item_hash: int):
        return self.ITEMS.get(item_hash)

    def get_stat_name(self, stat_hash: int) -> str:
        return self.STAT_NAMES.get(stat_hash, str(stat_hash))


class ActivityPrepTests(unittest.TestCase):
    def test_detects_champions_surge_and_survivability(self):
        manifest = FakeManifest()
        profile = {
            "characters": {"data": {"c_titan": {"classType": 0, "light": 2010}}},
            "characterEquipment": {
                "data": {
                    "c_titan": {
                        "items": [
                            {"itemHash": 3001, "itemInstanceId": "w_arb", "bucketHash": BUCKET_HASHES["kinetic"]},
                            {"itemHash": 3002, "itemInstanceId": "w_apex", "bucketHash": BUCKET_HASHES["power"]},
                            {"itemHash": 3003, "itemInstanceId": "sub_pris", "bucketHash": BUCKET_HASHES["subclass"]},
                            {"itemHash": 3004, "itemInstanceId": "a_chest", "bucketHash": BUCKET_HASHES["chest"]},
                            {"itemHash": 3005, "itemInstanceId": "a_helm", "bucketHash": BUCKET_HASHES["helmet"]},
                        ]
                    }
                }
            },
            "itemComponents": {
                "instances": {
                    "data": {
                        "w_arb": {"primaryStat": {"value": 2010}, "damageType": 1},
                        "w_apex": {"primaryStat": {"value": 2010}, "damageType": 3},
                    }
                },
                "sockets": {
                    "data": {
                        "sub_pris": {"sockets": [{"plugHash": 8001, "isVisible": True, "isEnabled": True}]},
                        "a_chest": {"sockets": [{"plugHash": 8002, "isVisible": True, "isEnabled": True}]},
                        "a_helm": {"sockets": [{"plugHash": 8003, "isVisible": True, "isEnabled": True}]},
                    }
                },
                "stats": {
                    "data": {
                        "a_chest": {"stats": {"2996146975": {"statHash": 2996146975, "value": 25}}},
                        "a_helm": {"stats": {"2996146975": {"statHash": 2996146975, "value": 20}}},
                    }
                },
            },
        }

        report = check_champion_and_dungeon_prep(
            profile,
            manifest,
            character_id="c_titan",
            required_champions=["Barrier", "Overload", "Unstoppable"],
            activity_surge="Solar",
            activity_name="Warlord's Ruin",
        )

        # Barrier covered by Arbalest intrinsic, Unstoppable covered by Suspend (Drengr's Lash), Overload missing
        self.assertFalse(report["ready"])
        self.assertEqual(report["champions"]["covered"], ["Barrier", "Unstoppable"])
        self.assertEqual(report["champions"]["missing"], ["Overload"])
        self.assertTrue(report["surgeAlignment"]["aligned"])
        self.assertIn("Apex Predator", report["surgeAlignment"]["matchingWeapons"])
        self.assertEqual(report["survivability"]["chestResistMods"], ["Concussive Dampener"])
        self.assertEqual(report["survivability"]["sustainAndOrbMods"], ["Solar Siphon"])
        self.assertEqual(report["survivability"]["armorStatTotals"]["Weapons"], 45)

        # If activity only requires Barrier + Unstoppable, character is ready!
        ready_report = check_champion_and_dungeon_prep(
            profile,
            manifest,
            character_id="c_titan",
            required_champions=["Barrier", "Unstoppable"],
            activity_surge="Solar",
        )
        self.assertTrue(ready_report["ready"])
        self.assertEqual(ready_report["warnings"], [])


if __name__ == "__main__":
    unittest.main()
