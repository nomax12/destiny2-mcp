# Using the build vault

Rules for any AI assistant working with builds in `vault/`. The formats are defined in
`docs/superpowers/specs/2026-12-11-build-note-format-design.md` and
`docs/superpowers/specs/2026-12-11-knowledge-base-design.md`.

## Loading, adapting or reviewing a build

1. Read the note in `vault/Knowledge/` of every piece in the build that has one, and run `python tools/kb_item.py --clarity "<name>"` for each piece. Clarity is community research with tested numbers.
2. Read every interaction with `status: active` whose `involves` links are all present in the build, either as a piece or as a mechanic that a piece `provides`. A mechanic also counts as whatever its `kind_of` names.
3. Warn about each `conflict`.
4. To replace a missing piece, use the first owned entry in its `alts`. If none is owned, pick an owned item that fills the same `role`: prefer items whose `provides` covers what the missing piece provided and whose `needs` the build still meets. If a `core` piece has no replacement, say the build will not work as designed, and why.
5. After choosing substitutes, repeat steps 2 and 3 for the changed build.
6. Do not build around a `bug` unless the player asks. If the build already relies on one, say so.
7. Report every substitution, and list every `claimed` fact the answer relied on.

`official` and `tested` facts outrank Clarity, and Clarity outranks `claimed` facts. If `official` and `tested` disagree, report both. When an answer uses Clarity's data, say so and link https://d2clarity.com.

## Fireteam builds

1. Start with `analyze_fireteam`, then follow the steps above for each player's build.
2. Suggest changes for every player, not only the account owner. Confirm a teammate owns an item with `search_inventory(player=...)` before suggesting it. If their inventory is hidden, say the suggestion is unchecked.
3. An interaction marked `split across players` is a lead. Say whether the official text supports it applying to teammates; if that is unclear, tell the player it needs testing.

## Adding knowledge

- Create item and mechanic notes with `python tools/kb_item.py "<exact name>"`. Never edit text between the `official` markers.
- Write facts in your own words with a timestamped source link. Never paste transcript text, and never commit `vault/Clippings/`.
- Transcripts mishear names. Check each one against the manifest, put the misheard form in `aliases`, and leave out any name you cannot match.
- Never copy Clarity's text into notes: its terms require showing only its latest data. If a video claim disagrees with Clarity, say so in the fact. `python tools/kb_item.py --check-clarity` lists claimed percentages Clarity never mentions; review each hit and note the comparison in the fact.
- Run `python tools/validate_builds.py` and `python tools/validate_knowledge.py` before committing.
