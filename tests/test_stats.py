import unittest

from destiny2_mcp.config import BUCKET_HASHES
from destiny2_mcp.stats import (
    armor_stat_total,
    collect_character_armor,
    extract_item_stats,
    sum_armor_stats,
)


class FakeManifest:
    STAT_NAMES = {
        2996146975: "Weapons",
        392767087: "Health",
        1943323491: "Class",
        1735777505: "Grenade",
        144602215: "Super",
        4244567218: "Melee",
        4043523819: "Impact",
    }

    ITEMS = {
        512777670: {
            "name": "Stronghold",
            "tierTypeName": "Exotic",
            "bucketTypeHash": BUCKET_HASHES["gauntlets"],
            "classType": 0,  # Titan
        },
        1883377784: {
            "name": "Swordmaster's Helm",
            "tierTypeName": "Legendary",
            "bucketTypeHash": BUCKET_HASHES["helmet"],
            "classType": 0,  # Titan
        },
        999999999: {
            "name": "Hunter Cloak",
            "tierTypeName": "Legendary",
            "bucketTypeHash": BUCKET_HASHES["class"],
            "classType": 1,  # Hunter
        },
    }

    def get_stat_name(self, stat_hash: int) -> str:
        return self.STAT_NAMES.get(stat_hash, str(stat_hash))

    def get_item(self, item_hash: int):
        return self.ITEMS.get(item_hash)


def _stat_block(values: dict[int, int]) -> dict:
    return {
        "stats": {
            str(h): {"statHash": h, "value": v}
            for h, v in values.items()
        }
    }


class StatsTests(unittest.TestCase):
    def setUp(self):
        self.manifest = FakeManifest()
        self.stats_map = {
            "inst_gauntlets": _stat_block(
                {
                    2996146975: 22,
                    392767087: 2,
                    1943323491: 12,
                    1735777505: 10,
                    144602215: 8,
                    4244567218: 14,
                    4043523819: 99,  # non-armor stat to test armor_only filtering
                }
            ),
            "inst_helm": _stat_block(
                {
                    2996146975: 30,
                    392767087: 2,
                    1943323491: 10,
                    1735777505: 8,
                    144602215: 6,
                    4244567218: 16,
                }
            ),
            "inst_hunter": _stat_block(
                {
                    2996146975: 25,
                    392767087: 25,
                    1943323491: 20,
                }
            ),
        }

    def test_extract_armor_only_orders_and_filters_stats(self):
        stats = extract_item_stats("inst_gauntlets", self.stats_map, self.manifest, armor_only=True)
        self.assertEqual(
            list(stats.keys()),
            ["Weapons", "Health", "Class", "Grenade", "Super", "Melee"],
        )
        self.assertNotIn("Impact", stats)
        self.assertEqual(armor_stat_total(stats), 68)

    def test_sum_armor_stats(self):
        s1 = extract_item_stats("inst_gauntlets", self.stats_map, self.manifest, armor_only=True)
        s2 = extract_item_stats("inst_helm", self.stats_map, self.manifest, armor_only=True)
        totals = sum_armor_stats([s1, s2])
        self.assertEqual(totals["Weapons"], 52)
        self.assertEqual(totals["Melee"], 30)
        self.assertEqual(totals["Health"], 4)

    def test_collect_character_armor_filters_class_and_sorts(self):
        profile = {
            "characters": {"data": {"c_titan": {"classType": 0}}},
            "profileInventory": {
                "data": {
                    "items": [
                        {"itemHash": 1883377784, "itemInstanceId": "inst_helm", "bucketHash": BUCKET_HASHES["vault"]},
                        {"itemHash": 999999999, "itemInstanceId": "inst_hunter", "bucketHash": BUCKET_HASHES["vault"]},
                    ]
                }
            },
            "characterEquipment": {
                "data": {
                    "c_titan": {
                        "items": [
                            {"itemHash": 512777670, "itemInstanceId": "inst_gauntlets", "bucketHash": BUCKET_HASHES["gauntlets"]},
                        ]
                    }
                }
            },
            "characterInventories": {"data": {"c_titan": {"items": []}}},
            "itemComponents": {
                "instances": {
                    "data": {
                        "inst_gauntlets": {"primaryStat": {"value": 2010}},
                        "inst_helm": {"primaryStat": {"value": 2005}},
                    }
                },
                "stats": {"data": self.stats_map},
            },
        }

        armor = collect_character_armor(
            profile,
            self.manifest,
            character_id="c_titan",
            class_type=0,
            sort_by="Weapons",
        )
        # Hunter cloak is excluded; Helm (30 Weapons) comes before Stronghold (22 Weapons)
        self.assertEqual([a["name"] for a in armor], ["Swordmaster's Helm", "Stronghold"])
        self.assertEqual(armor[0]["statTotal"], 72)
        self.assertEqual(armor[1]["statTotal"], 68)

        filtered = collect_character_armor(
            profile,
            self.manifest,
            character_id="c_titan",
            class_type=0,
            min_total=70,
        )
        self.assertEqual([a["name"] for a in filtered], ["Swordmaster's Helm"])


if __name__ == "__main__":
    unittest.main()
