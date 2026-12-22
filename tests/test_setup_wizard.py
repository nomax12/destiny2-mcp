import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import setup_wizard


class SetupWizardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def test_write_env_updates_keys_and_keeps_other_lines(self):
        path = self.dir / ".env"
        path.write_text("# note\nBUNGIE_API_KEY=old\nDIM_EXPORT_PATH=dim.json\n", encoding="utf-8")
        setup_wizard.write_env({"BUNGIE_API_KEY": "new", "BUNGIE_CLIENT_ID": "1"}, path)
        self.assertEqual(
            path.read_text(encoding="utf-8"),
            "# note\nBUNGIE_API_KEY=new\nDIM_EXPORT_PATH=dim.json\nBUNGIE_CLIENT_ID=1\n",
        )

    def test_placeholder_keys_do_not_count_as_saved(self):
        path = self.dir / ".env"
        path.write_text("BUNGIE_API_KEY=your_api_key_here\nBUNGIE_CLIENT_ID=5\n", encoding="utf-8")
        with mock.patch.object(setup_wizard, "ENV_PATH", path):
            self.assertEqual(setup_wizard.saved_keys(), {"BUNGIE_CLIENT_ID": "5"})

    def test_desktop_config_keeps_other_servers_and_backs_up(self):
        path = self.dir / "claude_desktop_config.json"
        original = {"theme": "dark", "mcpServers": {"other": {"command": "x"}}}
        path.write_text(json.dumps(original), encoding="utf-8-sig")
        setup_wizard.add_to_desktop_config(path)
        config = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(config["theme"], "dark")
        self.assertEqual(config["mcpServers"]["other"], {"command": "x"})
        self.assertEqual(config["mcpServers"]["destiny2"], setup_wizard.server_command())
        backup = path.with_name(path.name + ".bak")
        self.assertEqual(json.loads(backup.read_text(encoding="utf-8-sig")), original)

    def test_desktop_config_is_created_when_missing(self):
        path = self.dir / "claude_desktop_config.json"
        setup_wizard.add_to_desktop_config(path)
        self.assertIn("destiny2", json.loads(path.read_text(encoding="utf-8"))["mcpServers"])

    def test_broken_desktop_config_is_left_alone(self):
        path = self.dir / "claude_desktop_config.json"
        for text in ("{broken", "[]", '{"mcpServers": []}'):
            path.write_text(text, encoding="utf-8")
            with self.assertRaises(ValueError):
                setup_wizard.add_to_desktop_config(path)
            self.assertEqual(path.read_text(encoding="utf-8"), text)


if __name__ == "__main__":
    unittest.main()
