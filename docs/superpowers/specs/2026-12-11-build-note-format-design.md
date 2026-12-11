# Build Note Format — Design

Date: 2026-12-11
Status: approved for spec review
Example: [`vault/Builds/Titan/Stronghold Swordmaster.md`](../../../vault/Builds/Titan/Stronghold%20Swordmaster.md)

## Purpose

A build note is one shareable Destiny 2 loadout stored in the Obsidian vault. It must let an AI assistant, using this repo's MCP server, do three things for any player:

1. Load the build onto the player's character.
2. Substitute sensibly when the player lacks a piece.
3. Optimize armor toward the build's stat goals when the player's rolls differ from the author's.

The note records **what** the build uses and **why**. The "why" (roles, core flags, stat goals) is what makes substitution and optimization possible. DIM loadouts record only the "what".

## Scope

In scope: the file layout, the frontmatter fields, the `d2-build` block schema, and the rules for writing them.

Out of scope, each a separate design:

- The knowledge base notes that build notes link to (items, aspects, sets).
- The DIM-link import tool.
- The resolver that matches a build against a player's inventory.
- The stat optimizer. The MCP server does not fetch armor stats yet (the ItemStats component, 304), so the optimizer needs a server change first.

## Decisions

| Question | Decision |
|---|---|
| Who applies a build? | The AI, reading strict structured data plus prose. Code can parse the same data later. |
| How are substitutes expressed? | Each piece has a `role`, a `core` flag, and an optional ranked `alts` list. |
| How are stats expressed? | A priority list with optional minimums, plus stats to dump. |
| Where does the data live? | Flat frontmatter for search, one `d2-build` YAML block for the full loadout, prose after it. |
| Account-specific data? | Never stored. DIM item instance IDs are dropped. Hashes and names are global and are kept. |

## File layout

- Path: `vault/Builds/<Class>/<Build Name>.md`. `<Class>` is `Titan`, `Hunter` or `Warlock`.
- The file name is the build name. The H1 heading repeats it.
- Order inside the file:
  1. YAML frontmatter.
  2. H1 title and a one or two sentence summary.
  3. Optional callout, required when `status: draft` and any content is inferred.
  4. One fenced code block with the info string `yaml d2-build`.
  5. Prose sections: `## How it plays`, `## Adapting it`, and optionally `## Open questions for the author`.
- A note contains exactly one `d2-build` block.

## Frontmatter

All fields are flat so Obsidian Properties and Bases can query them.

| Field | Type | Required | Meaning |
|---|---|---|---|
| `type` | string | yes | Always `build`. |
| `class` | string | yes | `Titan`, `Hunter` or `Warlock`. |
| `subclass` | wikilink | yes | Subclass note, e.g. `"[[Prismatic Titan]]"`. |
| `exotic_armor` | wikilink | yes | Exotic armor note. |
| `exotic_weapon` | wikilink | no | Exotic weapon note, if the build has one. |
| `armor_set` | wikilink | no | Armor set note, if the build relies on a set bonus. |
| `activity` | list of strings | yes, may be empty | Where the build is meant for, e.g. `[GM, Raid, Crucible]`. |
| `tags` | list of strings | no | Free search tags. |
| `artifact` | string | yes | Artifact name. Identifies the season the build was made in. |
| `status` | string | yes | `draft` (contains inferred content), `tested` (author played it), or `outdated` (broken by a game change). |
| `author` | string | no | Who wrote it. Empty when unknown. |
| `created` | date | yes | `YYYY-MM-DD`. |
| `source` | URL | no | Original DIM share link, so anyone can open the exact loadout in DIM. |

Wikilink values are quoted strings. Links to notes that do not exist yet are allowed; the knowledge base fills them in later.

## The `d2-build` block

### Top level

| Key | Required | Meaning |
|---|---|---|
| `schema` | yes | Format version. Currently `1`. |
| `class` | yes | Same value as frontmatter `class`. |
| `subclass` | yes | See below. |
| `weapons` | yes | Keys `kinetic`, `energy`, `power`. |
| `armor` | yes | Keys `exotic`, optional `set`, and `pieces`. |
| `stats` | yes | Stat goals. |
| `artifact` | no | Artifact name and chosen perks. |
| `fashion` | no | Shader and ornaments. Never affects substitution. |

### The piece entry

Every subclass ability, aspect, fragment, weapon and exotic uses the same entry shape:

| Key | Required | Meaning |
|---|---|---|
| `name` | yes | Exact in-game name. |
| `hash` | weapons, armor and subclass only | Manifest item hash. Required on gear because names can repeat (reissued weapons, adept versions). Omitted on abilities, aspects, fragments and mods. Those are matched by name, and the `source` DIM link keeps their exact hashes. |
| `core` | yes | `true`: the build stops working without this piece. `false`: it is flex and can be swapped freely. |
| `role` | yes | The job the piece does in the build, in a short phrase. The AI uses it to pick a substitute when no listed alternative is owned. |
| `alts` | no | Ranked list of substitute names, best first. Free text is allowed for categories, e.g. `any heavy sword`. |
| `perks` | weapons only | Intended weapon perks. Empty list when unknown. |

Entries may use YAML flow style (`{name: X, core: true, role: ...}`) or block style. **Any value that contains a comma or colon must be quoted.** In flow style an unquoted comma silently splits the value into a new key.

### `subclass`

```yaml
subclass:
  name: Prismatic Titan
  hash: 1616346845
  super:         {name: ..., core: ..., role: ...}
  class_ability: {...}
  movement:      {...}
  melee:         {...}
  grenade:       {...}
  aspects:   [ {...}, {...} ]
  fragments: [ {...}, ... ]
```

### `weapons`

`kinetic`, `energy` and `power`, each a piece entry with `hash` and `perks`.

### `armor`

```yaml
armor:
  exotic:            # piece entry plus `slot`
    slot: gauntlets
    name: Stronghold
    hash: 512777670
    core: true
    role: ...
  set:               # only when a set bonus matters
    name: Swordmaster
    pieces_needed: 4
    core: true
    role: "2pc <name>: <effect>. 4pc <name>: <effect>."
  pieces:
    helmet:    {name: ..., hash: ..., mods: [...], tuning: ...}
    gauntlets: {...}
    chest:     {...}
    legs:      {...}
    class:     {...}
```

- `pieces` covers all five slots, the exotic included.
- `mods` lists the slot's armor mods by name, general mod first. Mods need no `core`, `role` or `alts`, because every player owns every mod.
- `tuning` is the piece's Armor 3.0 tuning mod (e.g. `+Weapons / -Health`), kept apart from `mods` because it changes stats rather than adding a perk. Omit it when the piece has none.
- Set bonus text in `role` is copied from the manifest, not paraphrased from memory.

### `stats`

```yaml
stats:
  confirmed: false
  priority:
    - {stat: Weapons, min: 100}
    - {stat: Melee}
  dump: [Health]
```

- Stat names are the six Armor 3.0 stats: Weapons, Health, Class, Grenade, Super, Melee.
- `priority` is ordered, most important first. `min` is a hard breakpoint the build depends on; omit it when there is none.
- `dump` lists stats the build gives up on purpose.
- `confirmed: false` means the targets were inferred (for example from mods) and the author has not checked them.
- Optimizer rule: meet every `min` first, then raise stats in `priority` order, and spend `dump` stats freely.

### `artifact`

`name` plus `perks`, a list of artifact perk names. Artifact perks are season-bound: when the artifact changes, the AI ignores this section and says so.

### `fashion`

`shader` and `ornaments`, names only.

## How the AI substitutes

When a player lacks a piece:

1. Use the first owned entry in `alts`.
2. If none is owned, pick an owned piece that fills the same `role`.
3. If the missing piece is `core` and nothing fills its role, tell the player the build will not work as designed, and say why.
4. For a missing set piece, keep as many set pieces as `pieces_needed` allows, and report which bonuses are lost.
5. Report every substitution made.

## Importing from a DIM share link

A `dim.gg` share page links to `app.destinyitemmanager.com/loadouts?loadout=<JSON>`. That JSON has the shape `dim_loadouts.py` already reads. The import maps it as follows:

| DIM JSON | Build note |
|---|---|
| `classType` (0 Titan, 1 Hunter, 2 Warlock) | `class` |
| `equipped[].hash` | gear `name` and `hash`, slot from the item's bucket |
| `equipped[].id` | dropped (belongs to the author's account) |
| subclass `socketOverrides` | subclass abilities, aspects, fragments |
| artifact `socketOverrides` | `artifact.perks` |
| `parameters.mods` | `armor.pieces.*.mods` and `tuning`, slot from each mod's category, in DIM's order (general, slot mods, tuning) |
| `parameters.modsByBucket` | `fashion` |
| `createdAt` (ms epoch) | `created` |
| share URL | `source` |

DIM data has no roles, core flags, alternatives, stat goals, weapon perks or armor rolls. An imported note therefore starts as `status: draft` with `stats.confirmed: false` and an open questions section. Names come from Bungie's public manifest content files, which need no API key.

## Validation

A note is valid when:

- The frontmatter and the `d2-build` block both parse as YAML.
- No key in the block has a null value. A null key is the signature of an unquoted comma.
- Every required field above is present.

## Known limits

- Armor 3.0 stat names were checked against mod names in the manifest (December 2026). Five of the six appeared there (Weapons, Health, Class, Grenade, Melee); Super is assumed. Check all six against the stat definitions once the MCP server runs, and again after major game updates.
- Season names are not stored; the artifact name identifies the season.
- Weapon perks and armor rolls must come from the author or, later, from the MCP server's inventory data.
