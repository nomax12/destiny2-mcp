"""Configuration and local storage paths for Destiny 2 MCP."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
CERTS_DIR = BASE_DIR / "certs"
TOKENS_PATH = DATA_DIR / "tokens.json"
MANIFEST_DB_PATH = DATA_DIR / "manifest.sqlite3"
MANIFEST_META_PATH = DATA_DIR / "manifest_meta.json"
DEFAULT_BUILDS_DIR = BASE_DIR / "vault" / "Builds"

BUNGIE_BASE_URL = "https://www.bungie.net/Platform"
BUNGIE_OAUTH_AUTHORIZE_URL = "https://www.bungie.net/en/OAuth/Authorize"
BUNGIE_OAUTH_TOKEN_URL = "https://www.bungie.net/Platform/App/OAuth/token/"

CLASS_NAMES = {
    0: "Titan",
    1: "Hunter",
    2: "Warlock",
    3: "Unknown",
}

DAMAGE_TYPE_NAMES = {
    0: "None",
    1: "Kinetic",
    2: "Arc",
    3: "Solar",
    4: "Void",
    5: "Raid",
    6: "Stasis",
    7: "Strand",
}

# Common DestinyInventoryBucketDefinition hashes
BUCKET_HASHES = {
    "subclass": 3284755031,
    "kinetic": 1498876634,
    "energy": 2465295065,
    "power": 953998645,
    "helmet": 3448274439,
    "gauntlets": 3551918588,
    "chest": 14239492,
    "legs": 20886954,
    "class": 1585787867,
    "ghost": 4023194814,
    "vehicle": 2025709351,
    "ship": 284967655,
    "postmaster": 215593132,
    "vault": 138197802,
    "engrams": 375726501,
}

BUCKET_NAMES = {v: k for k, v in BUCKET_HASHES.items()}

EQUIPPABLE_BUCKET_HASHES = {
    3284755031,  # subclass
    1498876634,  # kinetic
    2465295065,  # energy
    953998645,   # power
    3448274439,  # helmet
    3551918588,  # gauntlets
    14239492,    # chest
    20886954,    # legs
    1585787867,  # class
    4023194814,  # ghost
}

ARMOR_BUCKET_HASHES = {
    3448274439,  # helmet
    3551918588,  # gauntlets
    14239492,    # chest
    20886954,    # legs
    1585787867,  # class
}

WEAPON_BUCKET_HASHES = {
    1498876634,  # kinetic
    2465295065,  # energy
    953998645,   # power
}

# Common DestinyVendorDefinition hashes
VENDOR_HASHES = {
    "banshee": 672118013,   # Banshee-44 (Gunsmith)
    "ada": 350061650,       # Ada-1
    "xur": 2190858386,      # Xûr
    "rahool": 2255782930,   # Master Rahool
    "zavala": 69482069,     # Commander Zavala
    "shaxx": 3603221665,    # Lord Shaxx
    "drifter": 248695599,   # The Drifter
    "saint14": 765357505,   # Saint-14
}

VENDOR_DISPLAY_NAMES = {
    672118013: "Banshee-44",
    350061650: "Ada-1",
    2190858386: "Xûr",
    2255782930: "Master Rahool",
    69482069: "Commander Zavala",
    3603221665: "Lord Shaxx",
    248695599: "The Drifter",
    765357505: "Saint-14",
}


@dataclass
class Settings:
    api_key: str
    client_id: str
    client_secret: str
    redirect_uri: str
    dim_export_path: str | None


def load_settings() -> Settings:
    """Load settings from .env in the project root."""
    load_dotenv(BASE_DIR / ".env")
    api_key = os.getenv("BUNGIE_API_KEY", "").strip()
    client_id = os.getenv("BUNGIE_CLIENT_ID", "").strip()
    client_secret = os.getenv("BUNGIE_CLIENT_SECRET", "").strip()
    redirect_uri = os.getenv("BUNGIE_REDIRECT_URI", "https://localhost:8443/callback").strip()
    dim_export_path = os.getenv("DIM_EXPORT_PATH", "").strip() or None

    return Settings(
        api_key=api_key,
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=redirect_uri,
        dim_export_path=dim_export_path,
    )


def ensure_data_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CERTS_DIR.mkdir(parents=True, exist_ok=True)


def load_tokens() -> dict[str, Any] | None:
    if not TOKENS_PATH.exists():
        return None
    with TOKENS_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def save_tokens(tokens: dict[str, Any]) -> None:
    ensure_data_dirs()
    with TOKENS_PATH.open("w", encoding="utf-8") as f:
        json.dump(tokens, f, indent=2)
