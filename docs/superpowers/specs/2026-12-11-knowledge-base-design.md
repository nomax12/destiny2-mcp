# Knowledge Base — Design

Date: 2026-12-11
Status: awaiting review
Related: [Build Note Format](2026-12-11-build-note-format-design.md)

## Purpose

The knowledge base gives an AI assistant the facts it needs to load, adapt and judge a build. It stores what Bungie's manifest does not: measured numbers, how things interact, what conflicts and what is bugged. Official text is copied in by a script so each note is readable on its own.

## Scope

In scope:

- Three note types, their fields and their rules.
- A script that creates item and mechanic notes and refreshes their official text.
- Validation, and Obsidian templates for mechanics and interactions. Item notes come from the script, so they need no template.
- Instructions that tell any AI assistant how to use the notes.
- A first set of notes written from two video clippings, and matching updates to the Titan example build.

Out of scope, each a separate design:

- The DIM-link import tool.
- The resolver that matches a build against a player's inventory.
- The stat optimizer.

## Decisions

| Question | Decision |
|---|---|
| Which things get a note? | Only those a build or a fact needs. See "When a note is created". |
| Where do multi-item facts live? | In their own interaction notes, once each. |
| How are untested claims treated? | They are used, labelled with their confidence, and named in the AI's answer. |
| Where does official text come from? | Bungie's public manifest files. No API key is needed. |

## Layout

```text
vault/Knowledge/
  Items/          one game item each
  Mechanics/      shared effects and keywords
  Interactions/   combos, conflicts and bugs involving two or more notes
```

- The file name is the link target, so it must be unique across `vault/Knowledge/`. If two things share a name, the later one adds its category: `Devour (Mechanic).md`.
- Characters that file names or wikilinks cannot hold (`\ / : * ? " < > | # ^ [ ]`) are replaced with `-`. The `name` field keeps the exact in-game name.

### When a note is created

A build needs notes for its frontmatter links (subclass, exotics, armor set) and for every piece marked `core: true`. Anything else gets a note only when there is a fact to record about it. Everything without a note can still be looked up in the manifest.

## Item notes

```markdown
---
type: item
name: Unbreakable
category: aspect
hashes: [1262901521, 1602994571]
class: Titan
aliases: []
provides: ["[[Devour]]", "[[Overshield]]"]
needs: []
---
# Unbreakable

<!-- official:start -->
...text written by the script...
<!-- official:end -->

## Facts

- [claimed] The Devour granted by the blast lasts 10 seconds. ([Llama, 6:41](https://www.youtube.com/watch?v=qnErjJHa63U&t=401s), Monument of Triumph)
```

| Field | Required | Meaning |
|---|---|---|
| `type` | yes | Always `item`. |
| `name` | yes | Exact in-game name. |
| `category` | yes | One of: `subclass`, `super`, `ability`, `aspect`, `fragment`, `exotic armor`, `exotic weapon`, `legendary weapon`, `weapon perk`, `armor mod`, `artifact perk`, `armor set`. |
| `hashes` | yes | Every manifest hash this note covers. Reissued items have several. |
| `class` | no | `Titan`, `Hunter` or `Warlock`, when the item is limited to one. |
| `aliases` | no | Other spellings, including misheard ones from transcripts. Obsidian uses these when linking. |
| `provides` | no | Mechanics this item gives the player or applies to enemies. |
| `needs` | no | Mechanics this item depends on to do its job. |

`provides` and `needs` are lists of quoted wikilinks to mechanic notes. Each entry must be backed by the official text or by a fact in the same note.

## Mechanic notes

```markdown
---
type: mechanic
name: Devour
hash: <manifest trait hash>
aliases: []
kind_of: ["[[Void Buff]]"]
---
```

- The fields are `type`, `name`, optional `hash`, optional `aliases` and optional `kind_of`.
- The body has the same two parts as an item note.
- `hash` is present when the manifest describes the keyword. It does for most of them, such as Devour, Amplified, Bolt Charge and Restoration. It does not for Resist, which is written by hand and has no official block.
- `kind_of` names a broader mechanic. Singularity Blade needs `[[Void Buff]]`, and Devour is a kind of Void Buff, so an item that provides Devour satisfies it. Matching looks up one level only.

## Interaction notes

```markdown
---
type: interaction
kind: conflict
status: active
involves: ["[[Resist]]", "[[Facet of Protection]]"]
confidence: claimed
source: https://www.youtube.com/watch?v=qnErjJHa63U&t=923s
as_of: Monument of Triumph
---
# Resist stacks cancel Facet of Protection

What happens, then what to do about it.
```

| Field | Required | Meaning |
|---|---|---|
| `type` | yes | Always `interaction`. |
| `kind` | yes | `combo`, `conflict` or `bug`. |
| `status` | yes | `active`, `fixed` or `disproved`. Old notes are kept so a disproved claim is not added again. |
| `involves` | yes | Two or more links to item or mechanic notes. |
| `confidence` | yes | `official`, `tested` or `claimed`. |
| `source` | yes | URL, or `tested by <name>, <date>`. |
| `as_of` | yes | Game update the claim was made in. |

The file name is a short statement of the fact. A quirk of one item alone is a fact in that item's note, not an interaction.

An interaction that involves a mechanic applies to every item that provides it. The conflict above therefore applies to any build that gains Resist, not only to one named item.

## Facts and confidence

A fact is one bullet under `## Facts`:

```text
- [<confidence>] <statement>. (<source>, <as_of>)
- [<confidence>, bug] <statement>. (<source>, <as_of>)
```

| Confidence | Meaning |
|---|---|
| `official` | Stated by Bungie outside the manifest, such as in patch notes. Text in the official block is official already and is not repeated here. |
| `tested` | Someone on this project checked it in game. The source names the tester and the date. |
| `claimed` | Stated by a creator or another player and not checked here. |

- [Clarity](https://d2clarity.com), the community research database that DIM shows, is read live with `kb_item.py --clarity` and never stored in notes. Its terms ask for credit, a link to its Discord for feedback, and only its latest data. It ranks below `official` and `tested` and above `claimed`. `kb_item.py --check-clarity` lists `claimed` facts whose percentages never appear in Clarity's text for the same note; facts that already mention Clarity are skipped.
- When facts disagree, `official` and `tested` outrank `claimed`. If `official` and `tested` disagree with each other, the AI reports both.
- Facts are written in the author's own words with a timestamped link. Transcript text is never pasted. Raw clippings stay local in `vault/Clippings/`, which is git-ignored.
- Names heard in a video are checked against the manifest before use. A name that cannot be matched is left out and reported.

## Script: `tools/kb_item.py`

| Command | Does |
|---|---|
| `python tools/kb_item.py "Unbreakable"` | Creates the note, or refreshes its official block if it exists. |
| `python tools/kb_item.py "Unbreakable" --hash 1262901521` | Same, for one specific manifest entry. |
| `python tools/kb_item.py --refresh` | Refreshes every existing note and lists the ones whose official text changed. |

Rules:

- It writes only between the `official` markers and never changes anything else in an existing note.
- If several entries share a name and have the same category and official text, one note covers them all. If they differ, the script lists them and exits without writing, asking for `--hash`.
- If nothing matches, it prints close names and exits with an error.
- It downloads the manifest files it needs to `data/manifest/`, which is git-ignored, and downloads again only when Bungie's version changes. The item file is about 200 MB.
- It does not use `ManifestStore`. That class needs an API key and drops the perk, stat and socket data this script depends on.
- It writes files and console output as UTF-8. Bungie's text contains symbols that crash the default Windows console encoding.

Where official text comes from:

| Category | Source in the manifest |
|---|---|
| Exotic armor and weapons | The item's intrinsic and trait plugs. Each has a description and sandbox perk text, and either can be a stub, so the longer one is used |
| Fragments | Sandbox perk text, plus stat bonuses such as Melee +10 |
| Aspects | Sandbox perk text, plus the number of fragment slots |
| Abilities and supers | Item description |
| Weapon perks | The longer of description and sandbox perk text |
| Armor mods, artifact perks | Sandbox perk text, falling back to the item description |
| Armor sets | Each bonus with the number of pieces it needs |
| Legendary weapons | Weapon type, element and ammo type only, because perks vary by roll |
| Mechanics | Trait definition text |

This was tried on Stronghold, Praxic Blade, Facet of Protection, Facet of Ruin and Unbreakable, on three armor sets, and on the keywords Devour, Amplified, Bolt Charge and Restoration. All returned the expected text.

## How the AI uses the knowledge base

These rules go in `AGENTS.md` at the repo root, which many assistants read on their own. `CLAUDE.md` contains one line that imports it, for Claude Code. `README.md` links to both.

When loading, adapting or reviewing a build:

1. Read the note of every piece in the build that has one.
2. Read every interaction with `status: active` whose `involves` links are all present in the build, either as a piece or as a mechanic that a piece provides.
3. Warn about each `conflict`.
4. To replace a missing piece, follow the substitution steps in the build format spec. For "fills the same role", prefer owned items whose `provides` covers what the missing piece provided and whose `needs` the build still meets.
5. After choosing substitutes, repeat steps 2 and 3 for the changed build.
6. Do not build around a `bug` unless the player asks. If the build already relies on one, say so.
7. List every `claimed` fact the answer relied on.

## Validation

`tools/validate_knowledge.py` checks every note in `vault/Knowledge/`:

- The frontmatter parses, and required fields are present with allowed values.
- File names are unique across the three folders.
- Item notes, and mechanic notes with a `hash`, contain exactly one official block.
- Every bullet under `## Facts` matches the fact format.
- Every link in `provides`, `needs`, `kind_of` and `involves` points to an existing knowledge note. `provides`, `needs` and `kind_of` must point to mechanics.
- `involves` has at least two entries.

It also checks that each build has the notes "When a note is created" calls for. A missing one is reported as a warning, not a failure, so people can share a build before its notes exist.

## First set of notes

Written from the two clippings, plus what the Titan example build needs:

- **Items:** the Titan build's subclass, exotics, armor set and core pieces, and the items the two videos make specific claims about.
- **Mechanics:** those named by the `provides`, `needs` and `involves` fields of these notes.
- **Interactions:**
  - Conflict: Resist stacks cancel Facet of Protection.
  - Combo: Unbreakable, Devour and Singularity Blade keep enemies weakened.
  - Combo: Hierarchy of Needs with Shadowshot: Moebius Quiver.
  - Combo: Winter's Guile with Celestial Fire and Song of Flame.
  - Bug: Turncoat's damage buff also applies to Hazardous Propulsion rockets.

The transcripts mishear several names. These were matched to the manifest, and the misheard form goes in `aliases`:

| Transcript | Manifest |
|---|---|
| Mobius Quiver | Shadowshot: Moebius Quiver |
| Ardent Quiver | Argent Quiver |
| Repulse | Riposte (matched by its description) |
| Volt Charge | Bolt Charge |
| Turn Coat | Turncoat |

### Titan example build

`vault/Builds/Titan/Stronghold Swordmaster.md` came from a different loadout than the one in the video, so its gear, mods and fragments stay as they are. These are added as `claimed` points:

- The Resist and Facet of Protection conflict. Stronghold is said to give Resist while blocking, and the Swordmaster 4-piece to hold it for a few seconds afterwards.
- Two-piece Sage Protector with two-piece Techsec as an alternative to four-piece Swordmaster.
- Weapons 200 as the video's target. The note's current minimum of 100 was a guess, so the author is asked to choose.
- Restoration after blocking, added to Stronghold's role. This one is official text.

The build stays `draft`, and its open questions stay open until the author answers them.

## Known limits

- `provides` and `needs` are only as good as the facts behind them. A missing entry makes the AI overlook a substitute; it does not break anything.
- Official text rarely contains numbers, and it can lag behind how the game actually behaves.
- Facts are not retested automatically. After a game update, `--refresh` shows which official text changed, and facts in those notes should be checked by hand.
