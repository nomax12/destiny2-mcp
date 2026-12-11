import unittest

from destiny2_mcp.config import BUCKET_HASHES, VENDOR_HASHES
from destiny2_mcp.vendors import inspect_vendors


class FakeManifest:
    STAT_NAMES = {
        2996146975: "Weapons",
        4244567218: "Melee",
    }

    ITEMS = {
        512777670: {
            "name": "Stronghold",
            "tierTypeName": "Exotic",
            "itemTypeDisplayName": "Gauntlets",
            "bucketTypeHash": BUCKET_HASHES["gauntlets"],
        },
        3371413059: {
            "name": "Throne-Cleaver",
            "tierTypeName": "Legendary",
            "itemTypeDisplayName": "Sword",
            "bucketTypeHash": BUCKET_HASHES["power"],
        },
        9901: {
            "name": "Incandescent",
            "itemTypeDisplayName": "Trait",
        },
        9902: {
            "name": "Enhancement Core",
            "tierTypeName": "Legendary",
            "itemTypeDisplayName": "Material",
            "bucketTypeHash": 1469714392,
        },
    }

    def get_item(self, item_hash: int):
        return self.ITEMS.get(item_hash)

    def get_stat_name(self, stat_hash: int) -> str:
        return self.STAT_NAMES.get(stat_hash, str(stat_hash))


class VendorsTests(unittest.TestCase):
    def test_inspect_vendors_cross_references_build_library(self):
        manifest = FakeManifest()
        xur = str(VENDOR_HASHES["xur"])
        banshee = str(VENDOR_HASHES["banshee"])

        vendors_resp = {
            "sales": {
                "data": {
                    xur: {
                        "saleItems": {
                            "0": {"itemHash": 512777670},
                            "1": {"itemHash": 9902},  # non-gear material filtered by gear_only
                        }
                    },
                    banshee: {
                        "saleItems": {
                            "0": {"itemHash": 3371413059},
                        }
                    },
                }
            },
            "itemComponents": {
                xur: {
                    "stats": {
                        "data": {
                            "0": {
                                "stats": {
                                    "2996146975": {"statHash": 2996146975, "value": 24},
                                    "4244567218": {"statHash": 4244567218, "value": 20},
                                }
                            }
                        }
                    }
                },
                banshee: {
                    "sockets": {
                        "data": {
                            "0": {
                                "sockets": [
                                    {"plugHash": 9901, "isVisible": True, "isEnabled": True},
                                ]
                            }
                        }
                    }
                },
            },
        }

        report = inspect_vendors(
            vendors_resp,
            manifest,
            vendor_filter="featured",
            owned_hashes={3371413059},
        )

        self.assertEqual(report["vendorCount"], 2)
        # Both Stronghold (Xûr) and Throne-Cleaver (Banshee) match Stronghold Swordmaster.md
        self.assertEqual(report["buildMatchCount"], 2)
        matched_items = {m["item"]: m for m in report["buildMatches"]}
        self.assertFalse(matched_items["Stronghold"]["owned"])
        self.assertTrue(matched_items["Throne-Cleaver"]["owned"])

        xur_report = next(v for v in report["vendors"] if v["vendor"] == "Xûr")
        self.assertEqual(xur_report["itemCount"], 1)  # Enhancement Core excluded by gear_only
        self.assertEqual(xur_report["items"][0]["statTotal"], 44)


if __name__ == "__main__":
    unittest.main()
