"""Find the current fireteam, read teammates' public gear, and compare builds across players."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from .activity_prep import CHAMPION_TYPES, check_champion_and_dungeon_prep
from .config import (
    ARMOR_BUCKET_HASHES,
    BASE_DIR,
    BUCKET_HASHES,
    CLASS_NAMES,
    WEAPON_BUCKET_HASHES,
)

TRANSITORY_COMPONENT = 1000
KNOWLEDGE_DIR = BASE_DIR / "vault" / "Knowledge"

BUNGIE_NAME_RE = re.compile(r"^(.+)#(\d{1,4})$")
FM_RE = re.compile(r"\A---\n(.*?)\n---\n(.*)", re.S)
LINK_RE = re.compile(r"\[\[([^\]|#]+)")

PRIVATE_SECTIONS = {
    "profileInventory": "Vault",
    "characterInventories": "unequipped character inventory",
    "characterLoadouts": "saved in-game loadouts",
}

BUILD_BUCKETS = WEAPON_BUCKET_HASHES | ARMOR_BUCKET_HASHES | {BUCKET_HASHES["subclass"]}


def privacy_notes(profile: dict[str, Any], requested: tuple[str, ...]) -> list[str]:
    """Explain requested profile sections that Bungie withheld, so 'hidden' isn't read as 'not owned'."""
    return [
        f"This player's {PRIVATE_SECTIONS[section]} is hidden by their Bungie.net privacy settings."
        for section in requested
        if (profile.get(section) or {}).get("data") is None
    ]


def party_members(profile: dict[str, Any]) -> list[dict[str, Any]]:
    """Return the party from a profile's transitory data, or an empty list when offline."""
    data = (profile.get("profileTransitoryData") or {}).get("data") or {}
    return [
        {
            "membershipId": str(m["membershipId"]),
            "displayName": m.get("displayName") or "",
            "isLeader": bool(int(m.get("status") or 0) & 8),
        }
        for m in data.get("partyMembers") or []
        if m.get("membershipId")
    ]


def bungie_name(card: dict[str, Any]) -> str:
    name = card.get("bungieGlobalDisplayName") or card.get("displayName") or ""
    code = card.get("bungieGlobalDisplayNameCode")
    return f"{name}#{int(code):04d}" if name and code is not None else name


def choose_membership(cards: list[dict[str, Any]], membership_id: str = "") -> dict[str, Any] | None:
    """Pick the account that holds the characters: the Cross Save primary, else the requested one."""
    for card in cards:
        if card.get("crossSaveOverride") and card["crossSaveOverride"] == card.get("membershipType"):
            return card
    for card in cards:
        if str(card.get("membershipId")) == membership_id:
            return card
    return cards[0] if cards else None


async def resolve_member(client: Any, member: dict[str, Any]) -> dict[str, Any]:
    """Add membershipType and Bungie name to a party member, which Bungie lists by ID only."""
    linked = await client.get_linked_profiles(member["membershipId"])
    card = choose_membership(linked.get("profiles") or [], member["membershipId"])
    if not card:
        raise RuntimeError(f"Bungie returned no Destiny profile for '{member['displayName']}'.")
    return {
        **member,
        "membershipType": int(card["membershipType"]),
        "membershipId": str(card["membershipId"]),
        "bungieName": bungie_name(card) or member["displayName"],
    }


async def resolve_player(
    client: Any, player: str, party: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """Resolve a fireteam member's name, or any player's full Bungie name (Name#1234).

    Pass party when it's already loaded, to save fetching it again.
    """
    query = player.strip()
    full_name = BUNGIE_NAME_RE.match(query)
    if full_name:
        cards = await client.search_player(full_name.group(1), int(full_name.group(2)))
        card = choose_membership(cards or [])
        if not card:
            raise RuntimeError(f"No Destiny 2 player found with the Bungie name '{query}'.")
        return {
            "membershipType": int(card["membershipType"]),
            "membershipId": str(card["membershipId"]),
            "displayName": card.get("displayName") or query,
            "bungieName": bungie_name(card) or query,
        }

    if party is None:
        party = party_members(await client.get_profile([TRANSITORY_COMPONENT]))
    wanted = query.lower()
    matches = [m for m in party if m["displayName"].lower() == wanted]
    matches = matches or [m for m in party if wanted in m["displayName"].lower()]
    if len(matches) == 1:
        return await resolve_member(client, matches[0])
    names = ", ".join(m["displayName"] for m in party) or "nobody (are you online in Destiny 2?)"
    problem = "matches several players" if matches else "is not in your fireteam"
    raise RuntimeError(
        f"'{query}' {problem}. Bungie currently lists: {names}. "
        "You can also use a full Bungie name such as Guardian#1234."
    )


def load_knowledge(root: Path | None = None) -> dict[str, dict[str, Any]]:
    """Load knowledge notes as {note title: frontmatter + body}."""
    notes: dict[str, dict[str, Any]] = {}
    for path in sorted((root or KNOWLEDGE_DIR).rglob("*.md")):
        match = FM_RE.match(path.read_text(encoding="utf-8").replace("\r\n", "\n"))
        if not match:
            continue
        try:
            fm = yaml.safe_load(match.group(1))
        except yaml.YAMLError:
            continue
        if isinstance(fm, dict):
            notes[path.stem] = {**fm, "body": match.group(2).strip()}
    return notes


def _links(note: dict[str, Any], field: str) -> list[str]:
    return [m.group(1).strip() for v in note.get(field) or [] if (m := LINK_RE.match(str(v)))]


def summarize_loadout(profile: dict[str, Any], manifest: Any, character_id: str) -> list[dict[str, Any]]:
    """List a character's equipped weapons, armor, subclass and their active plugs, with hashes."""
    equipment = (profile.get("characterEquipment") or {}).get("data") or {}
    sockets = ((profile.get("itemComponents") or {}).get("sockets") or {}).get("data") or {}
    pieces: list[dict[str, Any]] = []
    for item in (equipment.get(character_id) or {}).get("items", []):
        if int(item.get("bucketHash", 0)) not in BUILD_BUCKETS:
            continue
        item_hash = int(item["itemHash"])
        defn = manifest.get_item(item_hash) or {}
        plugs = []
        for socket in (sockets.get(str(item.get("itemInstanceId"))) or {}).get("sockets") or []:
            plug_hash = socket.get("plugHash")
            if not plug_hash or not socket.get("isVisible", True) or not socket.get("isEnabled", True):
                continue
            plug = manifest.get_item(int(plug_hash)) or {}
            if plug.get("name"):
                plugs.append({"name": plug["name"], "hash": int(plug_hash)})
        pieces.append(
            {
                "name": defn.get("name") or f"Unknown ({item_hash})",
                "hash": item_hash,
                "tier": defn.get("tierTypeName", ""),
                "plugs": plugs,
            }
        )
    return pieces


def summarize_armor_sets(pieces: list[dict[str, Any]], manifest: Any) -> list[dict[str, Any]]:
    """Count equipped pieces of each armor set and split its bonuses into active and inactive."""
    result = []
    for armor_set in manifest.get_armor_sets():
        count = sum(piece["hash"] in armor_set["items"] for piece in pieces)
        if count:
            bonuses = armor_set["bonuses"]
            result.append(
                {
                    "name": armor_set["name"],
                    "hash": armor_set["hash"],
                    "piecesEquipped": count,
                    "activeBonuses": [b for b in bonuses if b["pieces"] <= count],
                    "inactiveBonuses": [b for b in bonuses if b["pieces"] > count],
                }
            )
    return result


def _match_notes(
    pieces: list[dict[str, Any]],
    armor_sets: list[dict[str, Any]],
    notes: dict[str, dict[str, Any]],
) -> tuple[set[str], dict[str, list[str]], dict[str, str]]:
    """Return (item notes present, {mechanic: [items that provide it]}, {partial set note: caveat}).

    Mechanics follow kind_of one level. Set notes don't say which bonus provides what, so a set
    with only some bonuses active counts as present but isn't credited with any mechanic.
    """
    hashes: set[int] = set()
    names: set[str] = set()
    for piece in pieces:
        for entry in (piece, *piece["plugs"]):
            hashes.add(entry["hash"])
            names.add(entry["name"].lower())

    active_sets = {s["hash"]: s for s in armor_sets if s["activeBonuses"]}
    present: set[str] = set()
    mechanics: dict[str, list[str]] = {}
    partial: dict[str, str] = {}
    for title, note in notes.items():
        if note.get("type") != "item":
            continue
        note_hashes = {int(h) for h in note.get("hashes") or []}
        if note.get("category") == "armor set":
            armor_set = next((active_sets[h] for h in note_hashes if h in active_sets), None)
            if not armor_set:
                continue
            if armor_set["inactiveBonuses"]:
                present.add(title)
                active = ", ".join(b["name"] for b in armor_set["activeBonuses"])
                partial[title] = (
                    f"Only {armor_set['piecesEquipped']} {title} pieces are equipped (active: {active}). "
                    "Check that this doesn't need a bonus with more pieces."
                )
                continue
        elif not (note_hashes & hashes or str(note.get("name", title)).lower() in names):
            continue
        present.add(title)
        for mechanic in _links(note, "provides"):
            for provided in (mechanic, *_links(notes.get(mechanic, {}), "kind_of")):
                if title not in mechanics.setdefault(provided, []):
                    mechanics[provided].append(title)
    return present, mechanics, partial


def analyze_team(
    guardians: list[dict[str, Any]],
    manifest: Any,
    notes: dict[str, dict[str, Any]],
    *,
    required_champions: list[str] | None = None,
    activity_surge: str = "",
    activity_name: str = "",
) -> dict[str, Any]:
    """Compare equipped builds. Each guardian needs player, characterId and profile."""
    players = []
    present: dict[str, set[str]] = {}
    mechanics: dict[str, dict[str, list[str]]] = {}
    partial_sets: dict[str, dict[str, str]] = {}
    champions: dict[str, list[str]] = {}

    for guardian in guardians:
        name, cid, profile = guardian["player"], guardian["characterId"], guardian["profile"]
        pieces = summarize_loadout(profile, manifest, cid)
        armor_sets = summarize_armor_sets(pieces, manifest)
        present[name], mechanics[name], partial_sets[name] = _match_notes(pieces, armor_sets, notes)
        prep = check_champion_and_dungeon_prep(
            profile,
            manifest,
            character_id=cid,
            required_champions=required_champions,
            activity_surge=activity_surge,
            activity_name=activity_name,
        )
        for champ in prep["champions"]["covered"]:
            champions.setdefault(champ, []).append(name)
        players.append(
            {
                "player": name,
                "characterId": cid,
                "class": prep["class"],
                "light": prep["light"],
                "subclass": prep["subclass"],
                "equipped": [
                    {"name": p["name"], "tier": p["tier"], "plugs": [x["name"] for x in p["plugs"]]}
                    for p in pieces
                ],
                "armorSets": armor_sets,
                "armorStatTotals": prep["survivability"]["armorStatTotals"],
                "championSources": prep["champions"]["sources"],
                "surgeAlignment": prep["surgeAlignment"],
                "provides": mechanics[name],
                "unmetNeeds": {
                    title: unmet
                    for title in sorted(present[name])
                    if (
                        unmet := [
                            n for n in _links(notes[title], "needs") if n not in mechanics[name]
                        ]
                    )
                },
                "knowledgeNotes": sorted(present[name]),
                "warnings": prep["warnings"],
            }
        )

    required = [
        c
        for c in CHAMPION_TYPES
        if not required_champions or c in {r.strip().capitalize() for r in required_champions}
    ]

    team_mechanics: dict[str, list[str]] = {}
    for name, provided in mechanics.items():
        for mechanic in provided:
            team_mechanics.setdefault(mechanic, []).append(name)

    interactions = []
    for title, note in notes.items():
        involved = _links(note, "involves")
        if note.get("type") != "interaction" or note.get("status") != "active" or not involved:
            continue
        holders = {
            part: [n for n in present if part in present[n] or part in mechanics[n]]
            for part in involved
        }
        if not all(holders.values()):
            continue
        complete = [n for n in present if all(n in who for who in holders.values())]
        checks = [
            f"{n}: {partial_sets[n][part]}"
            for part, who in holders.items()
            for n in who
            if part in partial_sets[n]
        ]
        interactions.append(
            {
                "title": title,
                "kind": note.get("kind"),
                "confidence": note.get("confidence"),
                "source": note.get("source"),
                "scope": "one player" if complete else "split across players",
                "players": complete or holders,
                "details": note["body"],
                **({"setPieceChecks": checks} if checks else {}),
            }
        )

    return {
        "activity": activity_name or "",
        "players": players,
        "team": {
            "championCoverage": {c: champions.get(c, []) for c in required},
            "missingChampions": [c for c in required if c not in champions],
            "mechanics": team_mechanics,
            "sharedMechanics": {m: who for m, who in team_mechanics.items() if len(who) > 1},
            "interactions": interactions,
        },
        "howToRead": [
            "Interactions marked 'split across players' are leads, not confirmed combos: check that the "
            "effect applies to teammates (debuffs on enemies usually do, self buffs usually don't).",
            "Only gear with a note in vault/Knowledge/ appears under provides, unmetNeeds and "
            "interactions. An absence there means no note, not no synergy.",
            "Armor sets with an inactive bonus are not counted under provides or mechanics, because notes "
            "don't say which bonus gives what. Read activeBonuses to see what the player really has.",
            "Before suggesting a swap, use search_inventory with the player argument to confirm they own the item. "
            "You can only move or equip gear on your own account.",
        ],
    }


def active_character(profile: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Return the most recently played character, the best signal Bungie gives for who is in game."""
    chars = (profile.get("characters") or {}).get("data") or {}
    if not chars:
        raise RuntimeError("Bungie returned no characters for this player.")
    cid = max(chars, key=lambda c: chars[c].get("dateLastPlayed", ""))
    return cid, chars[cid]


def class_name(character: dict[str, Any]) -> str:
    return CLASS_NAMES.get(int(character.get("classType", 3)), "Unknown")
