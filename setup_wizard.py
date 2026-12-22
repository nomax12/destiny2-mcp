"""Guided setup: Bungie API keys, Bungie login, and adding the server to Claude. Safe to run again."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from typing import Any

import httpx
from dotenv import dotenv_values

import auth
from destiny2_mcp.config import BASE_DIR, BUNGIE_BASE_URL, load_tokens
from destiny2_mcp.manifest import ManifestStore

ENV_PATH = BASE_DIR / ".env"
REDIRECT_URI = "https://example.com/d2-callback"
KEYS = {
    "BUNGIE_API_KEY": "API Key",
    "BUNGIE_CLIENT_ID": "OAuth client_id",
    "BUNGIE_CLIENT_SECRET": "OAuth client_secret",
}

APP_STEPS = f"""
You need your own free Bungie API key. This page is opening in your browser:
  https://www.bungie.net/en/Application

Sign in, choose "Create New App", and enter:
  Application Name      Destiny 2 MCP
  Website               https://example.com
  Application Status    Private
  OAuth Client Type     Confidential
  Redirect URL          {REDIRECT_URI}
  Scope                 tick "Move or equip Destiny gear and other items"
                        and both "Read your Destiny 2 information" options
  Origin Header         *

Save it, then copy the three values it shows into this window.
These are like passwords, so don't share them with anyone.
"""


def saved_keys() -> dict[str, str]:
    """Return keys from .env, ignoring the placeholders in .env.example."""
    values = dotenv_values(ENV_PATH) if ENV_PATH.exists() else {}
    return {k: v for k in KEYS if (v := values.get(k)) and not v.startswith("your_")}


def write_env(updates: dict[str, str], path: Path = ENV_PATH) -> None:
    """Set values in .env, keeping every other line."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    remaining = dict(updates)
    for i, line in enumerate(lines):
        key = line.split("=", 1)[0].strip()
        if key in remaining:
            lines[i] = f"{key}={remaining.pop(key)}"
    lines += [f"{k}={v}" for k, v in remaining.items()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    path.chmod(0o600)


def api_key_works(api_key: str) -> bool:
    resp = httpx.get(
        f"{BUNGIE_BASE_URL}/Destiny2/Manifest/", headers={"X-API-Key": api_key}, timeout=30.0
    )
    try:
        return resp.json().get("ErrorCode") == 1
    except ValueError:
        raise RuntimeError(f"Bungie.net isn't responding normally (HTTP {resp.status_code}).") from None


def ask(label: str) -> str:
    while True:
        if value := input(f"{label}: ").strip():
            return value


def ask_for_keys() -> None:
    print(APP_STEPS)
    webbrowser.open("https://www.bungie.net/en/Application")
    values = {"BUNGIE_API_KEY": ask(KEYS["BUNGIE_API_KEY"])}
    while not api_key_works(values["BUNGIE_API_KEY"]):
        print("Bungie didn't accept that API key. Check that you copied all of it.")
        values["BUNGIE_API_KEY"] = ask(KEYS["BUNGIE_API_KEY"])
    for key in ("BUNGIE_CLIENT_ID", "BUNGIE_CLIENT_SECRET"):
        values[key] = ask(KEYS[key])
    write_env({**values, "BUNGIE_REDIRECT_URI": REDIRECT_URI})
    os.environ.update(values, BUNGIE_REDIRECT_URI=REDIRECT_URI)


def logged_in() -> bool:
    tokens = load_tokens() or {}
    return bool(tokens.get("refresh_token")) and tokens.get("refresh_expires_at", 0) > time.time()


def log_in() -> None:
    """Run the Bungie login, offering to re-enter the keys when it fails."""
    while True:
        try:
            auth.run_local_oauth_flow()
            return
        except (RuntimeError, httpx.HTTPError, SystemExit) as exc:
            print(f"\nThe Bungie login didn't work: {exc}")
        answer = input("Press Enter to try again, or type K to re-enter your keys: ")
        if answer.strip().lower() == "k":
            ask_for_keys()


def server_command() -> dict[str, Any]:
    scripts = BASE_DIR / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    python = scripts if scripts.exists() else Path(sys.executable)
    return {"command": str(python), "args": [str(BASE_DIR / "server.py")]}


def desktop_config_paths() -> list[Path]:
    """Return config files for the Claude desktop apps installed on this computer."""
    if os.name == "nt":
        folders = [Path(os.environ["APPDATA"]) / "Claude"]
        packages = Path(os.environ["LOCALAPPDATA"]) / "Packages"
        folders += packages.glob("Claude_*/LocalCache/Roaming/Claude")
    elif sys.platform == "darwin":
        folders = [Path.home() / "Library/Application Support/Claude"]
    else:
        folders = [Path.home() / ".config/Claude"]
    return [f / "claude_desktop_config.json" for f in folders if f.is_dir()]


def add_to_desktop_config(path: Path) -> None:
    """Add or update only our entry, backing up the file first. Raises ValueError if unreadable."""
    config: Any = {}
    if path.exists() and (text := path.read_text(encoding="utf-8-sig")).strip():
        config = json.loads(text)
    if not isinstance(config, dict) or not isinstance(config.setdefault("mcpServers", {}), dict):
        raise ValueError("unexpected contents")
    if config["mcpServers"].get("destiny2") == server_command():
        return
    if path.exists():
        shutil.copy2(path, path.with_name(path.name + ".bak"))
    config["mcpServers"]["destiny2"] = server_command()
    path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")


def add_to_claude_code() -> bool:
    claude = shutil.which("claude")
    if not claude:
        return False
    server = server_command()
    # `mcp add` refuses to replace an entry, so drop any old one first.
    subprocess.run([claude, "mcp", "remove", "--scope", "user", "destiny2"], capture_output=True)
    result = subprocess.run(
        [claude, "mcp", "add", "--scope", "user", "destiny2", "--", server["command"], *server["args"]],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        print(f"Could not add it to Claude Code: {(result.stderr or result.stdout).strip()}")
    return result.returncode == 0


def connect_claude() -> None:
    added = []
    for path in desktop_config_paths():
        try:
            add_to_desktop_config(path)
            added.append("the Claude desktop app")
        except (OSError, ValueError) as exc:
            print(f"Left {path} alone because it couldn't be updated: {exc}")
    if add_to_claude_code():
        added.append("Claude Code")
    if added:
        print(f"Added to {' and '.join(dict.fromkeys(added))}.")
        print("\nDone! Fully quit and reopen Claude, then ask: \"What is my Guardian wearing?\"")
    else:
        print("\nNo Claude app was updated. Add this to your AI app's MCP settings:")
        print(json.dumps({"mcpServers": {"destiny2": server_command()}}, indent=2))


def main() -> None:
    print("\n[1/4] Bungie API key")
    if saved_keys().keys() == KEYS.keys():
        print("Already set up.")
    else:
        ask_for_keys()

    print("\n[2/4] Bungie login")
    if logged_in():
        print("Already logged in.")
    else:
        log_in()

    print("\n[3/4] Downloading Destiny 2 item data (this can take a few minutes)...")
    try:
        asyncio.run(ManifestStore(saved_keys()["BUNGIE_API_KEY"]).ensure_loaded())
        print("Ready.")
    except (RuntimeError, httpx.HTTPError) as exc:
        print(f"Skipped for now; it will download on first use. ({exc})")

    print("\n[4/4] Connecting to Claude")
    connect_claude()


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nSetup cancelled. Run it again any time to continue.")
    except (RuntimeError, httpx.HTTPError) as exc:
        sys.exit(f"\nSetup stopped: {exc}")
