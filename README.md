# Destiny 2 MCP Server

A local [Model Context Protocol (MCP)](https://modelcontextprotocol.io/) server that connects directly to the **Bungie.net Destiny 2 API** (with optional DIM Export JSON loadout support) so your AI assistant (Antigravity, Claude Desktop, Cursor, etc.) can search your vault, move gear across characters, swap mods/subclasses, and equip builds on the fly.

## What It Can Do

- **Inspect characters, equipped gear & armor stats** (`get_characters`, `get_equipped`, `get_armor_stats`) — fetches live `ItemStats` (component `304`) rolls and totals across equipped armor and Vault
- **Search your entire account** (`search_inventory`) — filter by weapon/armor name, slot, rarity, damage type, location (Vault, Postmaster, any character), perk, or minimum armor stat total
- **Browse & check Obsidian Build Library** (`list_builds`, `get_build`, `check_build_readiness`) — reads `vault/Builds/` notes and diffs them against your inventory (matched pieces, `alts` substitutions, missing `core`/flex gear, and armor set coverage)
- **Postmaster Watch & Auto-Rescue** (`check_postmaster`, `rescue_postmaster`) — monitors Postmaster capacity (out of 21), flags at-risk Exotics & endgame materials, and safely pulls items to your character or Vault (auto-clearing full pockets, skipping Engrams, with `dry_run` preview)
- **Vault Cleaner & Lock Management** (`analyze_vault_cleaner`, `set_item_lock`) — reports Vault capacity, groups duplicate weapons/armor side by side with perks & stats, flags unlocked low-stat legendary armor, and lets you lock keepers or unlock shard candidates
- **Vendor Roll & Build Library Checker** (`check_vendors`) — inspects Banshee-44, Ada-1, Xûr, and other vendors with rolled perks/stats and highlights items wanted by saved builds in `vault/Builds/`
- **Champion & Dungeon Prep Checker** (`check_dungeon_prep`) — audits your equipped loadout for Anti-Barrier/Overload/Unstoppable coverage (intrinsic breakers, perks/artifact mods, subclass verbs), elemental surge alignment, chest resist mods, and orb/sustain mods
- **Fireteam builds & synergy** (`get_fireteam`, `analyze_fireteam`) — sees who is in your fireteam (even mid-activity), compares everyone's equipped builds, and reports team Champion coverage, armor set bonuses, overlaps, and combos or conflicts from the knowledge base. `get_equipped`, `search_inventory`, `list_ingame_loadouts` and `check_build_readiness` also take a `player` to look at a teammate
- **Transfer gear anywhere** (`transfer_item`) — automatically handles Postmaster pulls and multi-hop transfers (Character A → Vault → Character B). **Works even mid-raid / mid-activity!**
- **Equip items & in-game loadouts** (`equip_items`, `list_ingame_loadouts`, `equip_ingame_loadout`)
- **Swap mods, shaders, ornaments & subclass aspects/fragments** (`get_item_sockets`, `search_mods_and_plugs`, `swap_socket_plug`)
- **Equip DIM-saved or custom JSON loadouts** (`list_dim_loadouts`, `equip_dim_loadout`) — handles cross-slot Exotic swaps automatically by equipping Legendaries first
- **Local Manifest cache** (`refresh_manifest`) — caches item, mod, stat, and loadout names locally in SQLite for fast lookups

> **Bungie API Game-State Rule:** Just like DIM, Bungie only allows *equipping* gear and *swapping mods* when your character is **in Orbit, in a Social Space (Tower/HELM), or offline**. **Item transfers still work mid-activity** — so mid-encounter you can still tell your assistant *"pull my Lament from the vault"* and click it in-game.

---

## Quick Install

You don't need Python or git installed.

**Windows** — open PowerShell and run:

```powershell
irm https://raw.githubusercontent.com/nomax12/destiny2-mcp/main/install.ps1 | iex
```

**macOS / Linux** — open a terminal and run:

```bash
curl -fsSL https://raw.githubusercontent.com/nomax12/destiny2-mcp/main/install.sh | bash
```

It installs to `destiny2-mcp` in your home folder, then walks you through:

1. **Creating your own free Bungie API key.** It opens the page and tells you what to enter.
2. **Logging in to Bungie.** After you approve, your browser lands on an `example.com` page. Copy that page's full address and paste it into the window.
3. **Connecting Claude.** It adds the server to the Claude desktop app and Claude Code if you have them. Your other MCP servers are kept.

Then fully quit and reopen Claude. Run the same command again to update, or to pick up where you left off. To install somewhere else, set `DESTINY2_MCP_DIR` first.

---

## Manual Setup

Use this if you'd rather do each step yourself, or you use another AI app.

### 1. Clone & install dependencies

Requires **Python 3.11+**.

```bash
git clone https://github.com/nomax12/destiny2-mcp.git
cd destiny2-mcp
python -m venv .venv
```

Activate and install:

- **Windows (PowerShell):**
  ```powershell
  .\.venv\Scripts\python.exe -m pip install -r requirements.txt
  ```
- **macOS / Linux:**
  ```bash
  .venv/bin/python -m pip install -r requirements.txt
  ```

### 2. Register a free personal app on Bungie.net

Go to **https://www.bungie.net/en/Application** and click **Create New App**:

- **Application Name:** `Destiny 2 MCP` (anything you like)
- **Website:** Any valid `https://` domain with a TLD (Bungie's form rejects `localhost` here — e.g. `https://example.com` or your own domain)
- **Application Status:** `Private`
- **OAuth Client Type:** **`Confidential`**
- **Redirect URL:** `https://example.com/d2-callback` *(or your own domain — it does **not** need to host a real page; a 404 is completely fine!)*
- **Scope:** Check:
  - **Move or equip Destiny gear and other items** (`MoveEquipDestinyItems`)
  - **Read your Destiny 2 information...** (`ReadBasicUserProfile`, `ReadDestinyInventoryAndVault`)
- **Origin Header:** `*` (or leave blank)

Save the app and copy your **API Key**, **OAuth client_id**, and **OAuth client_secret**.

### 3. Configure `.env`

Copy `.env.example` to `.env` and fill in your credentials:

```env
BUNGIE_API_KEY=your_api_key_here
BUNGIE_CLIENT_ID=your_oauth_client_id_here
BUNGIE_CLIENT_SECRET=your_oauth_client_secret_here
BUNGIE_REDIRECT_URI=https://example.com/d2-callback

# Optional: path to a DIM Export Data JSON file (DIM -> Settings -> Export Data)
DIM_EXPORT_PATH=
```

### 4. Run the one-time Bungie OAuth login

- **Windows:**
  ```powershell
  .\.venv\Scripts\python.exe auth.py
  ```
- **macOS / Linux:**
  ```bash
  .venv/bin/python auth.py
  ```

Your browser will open Bungie.net. Click **Approve** — Bungie will redirect you to `https://example.com/d2-callback?code=...`. Even if that page shows a 404, copy the **entire URL from your browser's address bar** and paste it into the terminal prompt.

Your tokens are saved locally to `data/tokens.json` and auto-refresh automatically after that.

*(Alternative: pass the URL directly via `python auth.py --code "<paste full URL>"`.)*

### 5. Connect to your MCP client

Add this to your MCP config file (for **Antigravity**: `~/.gemini/config/mcp_config.json`; for **Claude Desktop**: `claude_desktop_config.json`):

**Windows:**
```json
{
  "mcpServers": {
    "destiny2": {
      "command": "C:\\path\\to\\destiny2-mcp\\.venv\\Scripts\\python.exe",
      "args": ["C:\\path\\to\\destiny2-mcp\\server.py"]
    }
  }
}
```

**macOS / Linux:**
```json
{
  "mcpServers": {
    "destiny2": {
      "command": "/path/to/destiny2-mcp/.venv/bin/python",
      "args": ["/path/to/destiny2-mcp/server.py"]
    }
  }
}
```

Restart or refresh your MCP servers, and you're live!

---

#### Claude Code, in every project

Claude Code keeps its own MCP list. `--scope user` makes the server available in all your projects on that computer:

```powershell
claude mcp add --scope user destiny2 -- "C:\path\to\destiny2-mcp\.venv\Scripts\python.exe" "C:\path\to\destiny2-mcp\server.py"
```

Run `claude mcp list` to check that it connects. This covers the CLI and the Code tab in the Claude desktop app. Regular chats in the desktop app use `claude_desktop_config.json` above instead (**Settings → Developer → Edit Config**).

This is a local server, so claude.ai on the web and cloud sessions cannot reach it.

---

## Fireteam Builds

Ask *"Look at my fireteam and suggest changes so our builds work together"* while you are in game.

- **Equipped gear is always visible.** You can see a teammate's weapons, armor, perks, mods and subclass without any setup on their side.
- **Vault, unequipped items and saved loadouts depend on their privacy settings.** For suggestions from gear they own but aren't wearing, they need to allow others to see their non-equipped inventory in their Bungie.net privacy settings. The tools say when something is hidden.
- **Only your fireteam is listed.** Bungie doesn't expose matchmade players during an activity. For anyone else, use their full Bungie name, such as `Guardian#1234`.
- **You can only change your own gear.** Suggestions for teammates are for them to apply.

---

## Optional: Using DIM Loadouts or Custom Build Files

- In **Destiny Item Manager**, go to **Settings → Export Data** to download your `dim-data.json`.
- Point `DIM_EXPORT_PATH` in `.env` to that JSON file.
- You can also ask your AI assistant to inspect your vault & inventory and generate a custom loadouts JSON file in the same format!

## Example Prompts

- *"Show me my Destiny 2 characters and what my Warlock has equipped."*
- *"Search my vault for Solar energy weapons with Incandescent."*
- *"Pull my Gjallarhorn and Cartesian Coordinate from the vault to my Warlock."*
- *"Equip my in-game Solar loadout."*
- *"Build me 5 Warlock loadouts from my vault and save them so I can swap on the fly."*

## Build Library (Obsidian vault)

`vault/` is an Obsidian vault of shareable builds. Open the folder in Obsidian with "Open folder as vault".

- Builds live in `vault/Builds/<Class>/<Build Name>.md`. Start a new one from the **Build** template (command palette → "Templates: Insert template").
- The format is defined in [`docs/superpowers/specs/2026-12-11-build-note-format-design.md`](docs/superpowers/specs/2026-12-11-build-note-format-design.md). Each note records what the build uses and why: every piece has a role, a core/flex flag and optional alternatives, so an assistant can substitute when a player is missing something.
- Example: [`vault/Builds/Titan/Stronghold Swordmaster.md`](vault/Builds/Titan/Stronghold%20Swordmaster.md).
- Check your notes before opening a pull request:

  ```bash
  python tools/validate_builds.py
  python tools/validate_knowledge.py
  ```

### Knowledge base

`vault/Knowledge/` holds facts the builds rely on: what each item does, shared mechanics, and combos, conflicts and bugs. Every fact is marked `official`, `tested` or `claimed`, with its source.

- Add an item or mechanic with `python tools/kb_item.py "Facet of Hope"`. It copies the official text from Bungie's public manifest. No API key is needed; the first run downloads about 200 MB.
- After a game update, run `python tools/kb_item.py --refresh` to see which official text changed.
- See tested numbers for an item with `python tools/kb_item.py --clarity "Verity's Brow"`. The data comes from [Clarity](https://d2clarity.com), a community research project, and is fetched live rather than copied into notes. Report errors in their data on the [Clarity Discord](https://d2clarity.com/discord).
- Run `python tools/kb_item.py --check-clarity` to list `claimed` facts whose percentages don't appear in Clarity's text for the same item. A hit means "check this", not "wrong".
- The format is defined in [`docs/superpowers/specs/2026-12-11-knowledge-base-design.md`](docs/superpowers/specs/2026-12-11-knowledge-base-design.md), and [`AGENTS.md`](AGENTS.md) tells AI assistants how to use it.

## Security Note

Never commit `.env`, `data/`, or `certs/` — they are already in `.gitignore` and contain your Bungie API secret and OAuth tokens.
