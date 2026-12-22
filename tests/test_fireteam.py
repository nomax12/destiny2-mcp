import asyncio
import json
import os
import unittest
from unittest import mock

from mcp.server.mcpserver.exceptions import ToolError

from destiny2_mcp import fireteam
from destiny2_mcp.config import BUCKET_HASHES

ITEMS = {
    1: {"name": "Arbalest", "tierTypeName": "Exotic", "breakerType": 1},
    2: {"name": "Void Titan", "defaultDamageType": 4},
    3: {"name": "Weakening Aspect", "description": ""},
    4: {"name": "Overload Rifle", "breakerType": 2},
    5: {"name": "Blade", "tierTypeName": "Exotic"},
    **{n: {"name": f"Guard piece {n}"} for n in (11, 12, 13, 14)},
}

NOTES = {
    "Weakening Aspect": {"type": "item", "hashes": [3], "provides": ["[[Weaken]]"], "body": ""},
    "Blade": {"type": "item", "name": "Blade", "hashes": [], "needs": ["[[Void Debuff]]"], "body": ""},
    "Weaken": {"type": "mechanic", "kind_of": ["[[Void Debuff]]"], "body": ""},
    "Blade hits weakened targets harder": {
        "type": "interaction", "kind": "combo", "status": "active", "confidence": "claimed",
        "involves": ["[[Blade]]", "[[Void Debuff]]"], "body": "Combo text.",
    },
    "Guard": {
        "type": "item", "category": "armor set", "hashes": [900], "provides": ["[[Resist]]"], "body": "",
    },
    "Guard helps Blade": {
        "type": "interaction", "kind": "combo", "status": "active", "confidence": "claimed",
        "involves": ["[[Blade]]", "[[Guard]]"], "body": "Set text.",
    },
    "Old combo": {
        "type": "interaction", "kind": "combo", "status": "disproved",
        "involves": ["[[Blade]]", "[[Weaken]]"], "body": "",
    },
}


class FakeManifest:
    def get_item(self, item_hash):
        return ITEMS.get(item_hash)

    def get_stat_name(self, stat_hash):
        return str(stat_hash)

    def get_armor_sets(self):
        return [
            {
                "hash": 900, "name": "Guard", "items": {11, 12, 13, 14},
                "bonuses": [
                    {"pieces": 2, "name": "Small", "description": ""},
                    {"pieces": 4, "name": "Big", "description": ""},
                ],
            }
        ]

    async def ensure_loaded(self, force=False):
        return {}


def make_profile(*items, private=False):
    """items: (hash, slot, plug hashes)"""
    equipment, sockets = [], {}
    for n, (item_hash, slot, plugs) in enumerate(items):
        equipment.append(
            {"itemHash": item_hash, "itemInstanceId": str(n), "bucketHash": BUCKET_HASHES[slot]}
        )
        sockets[str(n)] = {"sockets": [{"plugHash": p} for p in plugs]}
    hidden = {"privacy": 2} if private else {"data": {}}
    return {
        "characters": {
            "data": {
                "old": {"classType": 1, "dateLastPlayed": "2026-01-01T00:00:00Z"},
                "c": {"classType": 0, "light": 500, "dateLastPlayed": "2026-12-01T00:00:00Z"},
            }
        },
        "characterEquipment": {"data": {"c": {"items": equipment}}},
        "itemComponents": {"sockets": {"data": sockets}},
        "profileInventory": hidden,
        "characterInventories": hidden,
        "characterLoadouts": hidden,
    }


ME = make_profile((1, "kinetic", []), (2, "subclass", [3]))
ME["profileTransitoryData"] = {
    "data": {
        "partyMembers": [
            {"membershipId": "10", "displayName": "Me", "status": 9},
            {"membershipId": "20", "displayName": "Friend", "status": 1},
            {"membershipId": "30", "displayName": "Broken", "status": 1},
        ]
    }
}
FRIEND = make_profile((4, "energy", []), (5, "power", []), private=True)


class FakeClient:
    async def get_primary_membership(self):
        return 3, "10"

    async def get_profile(self, components):
        return ME

    async def get_player_profile(self, membership_type, membership_id, components):
        assert (membership_type, membership_id) == (2, "21")
        return FRIEND

    async def get_linked_profiles(self, membership_id):
        if membership_id == "30":
            raise RuntimeError("Bungie is down")
        return {
            "profiles": [
                {"membershipType": 1, "membershipId": "20", "crossSaveOverride": 2},
                {
                    "membershipType": 2, "membershipId": "21", "crossSaveOverride": 2,
                    "bungieGlobalDisplayName": "Friend", "bungieGlobalDisplayNameCode": 42,
                },
            ]
        }

    async def search_player(self, name, code):
        self.searched = (name, code)
        return (await self.get_linked_profiles("20"))["profiles"]


class FireteamTests(unittest.TestCase):
    def test_resolves_party_member_to_cross_save_account(self):
        target = asyncio.run(fireteam.resolve_player(FakeClient(), "frie"))
        self.assertEqual((target["membershipType"], target["membershipId"]), (2, "21"))
        self.assertEqual(target["bungieName"], "Friend#0042")

    def test_resolves_full_bungie_name(self):
        client = FakeClient()
        target = asyncio.run(fireteam.resolve_player(client, "Friend#0042"))
        self.assertEqual(client.searched, ("Friend", 42))
        self.assertEqual(target["membershipId"], "21")

    def test_unknown_or_ambiguous_player_lists_the_party(self):
        with self.assertRaisesRegex(RuntimeError, "not in your fireteam.*Me, Friend"):
            asyncio.run(fireteam.resolve_player(FakeClient(), "Stranger"))
        with self.assertRaisesRegex(RuntimeError, "several"):
            asyncio.run(fireteam.resolve_player(FakeClient(), "e"))

    def test_offline_profile_has_no_party(self):
        self.assertEqual(fireteam.party_members({"profileTransitoryData": {"privacy": 1}}), [])

    def test_team_analysis(self):
        report = fireteam.analyze_team(
            [
                {"player": "You", "characterId": "c", "profile": ME},
                {"player": "Friend", "characterId": "c", "profile": FRIEND},
            ],
            FakeManifest(),
            NOTES,
        )
        team = report["team"]
        self.assertEqual(
            team["championCoverage"], {"Barrier": ["You"], "Overload": ["Friend"], "Unstoppable": []}
        )
        self.assertEqual(team["missingChampions"], ["Unstoppable"])
        self.assertEqual(report["players"][1]["unmetNeeds"], {"Blade": ["Void Debuff"]})
        self.assertEqual(len(team["interactions"]), 1)
        combo = team["interactions"][0]
        self.assertEqual(combo["scope"], "split across players")
        self.assertEqual(combo["players"], {"Blade": ["Friend"], "Void Debuff": ["You"]})

    def analyze_with_set_pieces(self, count):
        armor = [(11, "helmet", []), (12, "gauntlets", []), (13, "chest", []), (14, "legs", [])]
        profile = make_profile((5, "power", []), *armor[:count])
        report = fireteam.analyze_team(
            [{"player": "You", "characterId": "c", "profile": profile}], FakeManifest(), NOTES
        )
        combos = [i for i in report["team"]["interactions"] if i["title"] == "Guard helps Blade"]
        return report["players"][0], combos

    def test_one_set_piece_activates_nothing(self):
        player, combos = self.analyze_with_set_pieces(1)
        self.assertEqual(player["armorSets"][0]["activeBonuses"], [])
        self.assertEqual(combos, [])

    def test_partial_set_flags_combos_and_is_not_credited_with_mechanics(self):
        player, combos = self.analyze_with_set_pieces(2)
        self.assertEqual([b["name"] for b in player["armorSets"][0]["activeBonuses"]], ["Small"])
        self.assertNotIn("Resist", player["provides"])
        self.assertIn("Only 2 Guard pieces", combos[0]["setPieceChecks"][0])

    def test_full_set_provides_its_mechanics(self):
        player, combos = self.analyze_with_set_pieces(4)
        self.assertEqual(player["armorSets"][0]["inactiveBonuses"], [])
        self.assertEqual(player["provides"], {"Resist": ["Guard"]})
        self.assertNotIn("setPieceChecks", combos[0])

    def test_real_knowledge_base_loads(self):
        notes = fireteam.load_knowledge()
        self.assertEqual(notes["Weaken"]["type"], "mechanic")


class ServerToolTests(unittest.TestCase):
    def setUp(self):
        with mock.patch.dict(os.environ):  # server.py loads .env on import
            import server
        self.server = server
        for attr, fake in (("_client", FakeClient()), ("_manifest", FakeManifest())):
            patcher = mock.patch.object(server, attr, fake)
            patcher.start()
            self.addCleanup(patcher.stop)

    def call(self, tool, **kwargs):
        return json.loads(asyncio.run(getattr(self.server, tool)(**kwargs)))

    def test_get_fireteam_reports_privacy_and_failures(self):
        out = self.call("get_fireteam")
        self.assertEqual([g["player"] for g in out["fireteam"]], ["You", "Friend#0042"])
        self.assertTrue(out["fireteam"][0]["isLeader"])
        self.assertEqual(out["fireteam"][0]["privacyNotes"], [])
        self.assertEqual(len(out["fireteam"][1]["privacyNotes"]), 3)
        self.assertEqual(out["unavailable"], [{"player": "Broken", "reason": "Bungie is down"}])

    def test_analyze_fireteam_for_named_player(self):
        out = self.call("analyze_fireteam", players=["Friend#0042"])
        self.assertEqual([p["player"] for p in out["players"]], ["You", "Friend#0042"])
        self.assertEqual(out["unavailable"], [])

    def test_named_teammates_reuse_the_loaded_party(self):
        client = self.server._client
        with mock.patch.object(client, "get_profile", wraps=client.get_profile) as get_profile:
            out = self.call("analyze_fireteam", players=["Friend"])
        self.assertEqual([p["player"] for p in out["players"]], ["You", "Friend#0042"])
        self.assertEqual(get_profile.call_count, 1)

    def test_error_messages_reach_the_assistant(self):
        with self.assertRaisesRegex(ToolError, "not in your fireteam"):
            asyncio.run(self.server.mcp.call_tool("get_equipped", {"player": "Stranger"}))

    def test_player_argument_reads_teammate(self):
        out = self.call("get_equipped", player="Friend")
        self.assertEqual([i["name"] for i in out["equipped"]], ["Overload Rifle", "Blade"])
        out = self.call("search_inventory", query="blade", player="Friend")
        self.assertEqual(out["count"], 1)
        self.assertEqual(len(out["privacyNotes"]), 2)
        self.assertNotIn("privacyNotes", self.call("search_inventory"))
        self.assertEqual(len(self.call("list_ingame_loadouts", player="Friend")["privacyNotes"]), 3)
        out = self.call("check_build_readiness", name="Stronghold Swordmaster", player="Friend")
        self.assertIn("hidden", out["privacyNotes"][-1])


if __name__ == "__main__":
    unittest.main()
