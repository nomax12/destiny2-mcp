import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import httpx

from destiny2_mcp import manifest

TABLES = {
    "DestinyInventoryItemDefinition": {"1": {"displayProperties": {"name": "Helm"}}},
    "DestinyEquipableItemSetDefinition": {
        "900": {
            "displayProperties": {"name": "Guard"},
            "setItems": [1, 2],
            "setPerks": [
                {"requiredSetCount": 4, "sandboxPerkHash": 71},
                {"requiredSetCount": 2, "sandboxPerkHash": 70},
            ],
        }
    },
    "DestinySandboxPerkDefinition": {
        "70": {"displayProperties": {"name": "Small", "description": "Two."}},
        "71": {"displayProperties": {"name": "Big", "description": "Four."}},
    },
}


class ManifestTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.meta = Path(tmp.name) / "meta.json"
        self.version = "v1"
        self.downloads = []
        client = httpx.AsyncClient
        for target, value in (
            ("MANIFEST_DB_PATH", Path(tmp.name) / "m.sqlite3"),
            ("MANIFEST_META_PATH", self.meta),
        ):
            self.patch(manifest, target, value)
        self.patch(
            manifest.httpx, "AsyncClient",
            lambda **kw: client(transport=httpx.MockTransport(self.respond)),
        )
        self.store = manifest.ManifestStore("key")
        self.addCleanup(lambda: self.store._conn and self.store._conn.close())

    def patch(self, *args):
        patcher = mock.patch.object(*args)
        patcher.start()
        self.addCleanup(patcher.stop)

    def respond(self, request):
        name = request.url.path.rsplit("/", 1)[-1]
        if name in manifest.MANIFEST_TABLES:
            self.downloads.append(name)
            return httpx.Response(200, json=TABLES.get(name, {}))
        paths = {t: f"/{t}" for t in manifest.MANIFEST_TABLES}
        response = {"version": self.version, "jsonWorldComponentContentPaths": {"en": paths}}
        return httpx.Response(200, json={"ErrorCode": 1, "Response": response})

    def load(self, **kwargs):
        self.downloads.clear()
        return asyncio.run(self.store.ensure_loaded(**kwargs))

    def test_armor_sets_join_bonus_text(self):
        self.load()
        (armor_set,) = self.store.get_armor_sets()
        self.assertEqual((armor_set["name"], armor_set["items"]), ("Guard", {1, 2}))
        self.assertEqual(
            [(b["pieces"], b["name"], b["description"]) for b in armor_set["bonuses"]],
            [(2, "Small", "Two."), (4, "Big", "Four.")],
        )
        self.assertEqual(self.load()["status"], "cached")
        self.assertEqual(self.downloads, [])

    def simulate_older_install(self):
        """Older versions lacked the set tables and recorded only the version."""
        self.load()
        new = ("DestinyEquipableItemSetDefinition", "DestinySandboxPerkDefinition")
        conn = self.store._get_conn()
        conn.execute("DELETE FROM definitions WHERE table_name IN (?, ?)", new)
        conn.commit()
        self.meta.write_text(json.dumps({"version": "v1"}), encoding="utf-8")

    def test_older_install_does_not_download_items_again(self):
        self.simulate_older_install()
        self.load()
        self.assertIn("DestinyEquipableItemSetDefinition", self.downloads)
        self.assertNotIn("DestinyInventoryItemDefinition", self.downloads)
        self.assertEqual(len(self.store.get_armor_sets()), 1)
        self.assertEqual(self.load()["status"], "cached")

    def test_older_install_downloads_everything_after_a_game_update(self):
        self.simulate_older_install()
        self.version = "v2"
        self.load()
        self.assertEqual(self.downloads, manifest.MANIFEST_TABLES)


if __name__ == "__main__":
    unittest.main()
