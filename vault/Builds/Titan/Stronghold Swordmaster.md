---
type: build
class: Titan
subclass: "[[Prismatic Titan]]"
exotic_armor: "[[Stronghold]]"
exotic_weapon: "[[Praxic Blade]]"
armor_set: "[[Swordmaster]]"
activity: []
tags: [sword, melee, kinetic]
artifact: Encrypted Data Disk
status: draft
author:
created: 2026-12-10
source: https://dim.gg/ptiljwa/Equipped
---
# Stronghold Swordmaster

Prismatic Titan built around swords: an Exotic Kinetic sword plus a Solar heavy sword, with Stronghold and the full Swordmaster set rewarding guarding and sword hits.

> [!warning] Draft, imported from DIM
> Gear, subclass, mods and artifact come straight from the DIM link. Roles, core/flex flags, stat targets and the "How it plays" text are **inferred** and need the author to confirm. The DIM link holds no weapon perks or armor stat rolls.

```yaml d2-build
schema: 1
class: Titan

subclass:
  name: Prismatic Titan
  hash: 1616346845
  super:          {name: Thundercrash,    core: false, role: burst damage super, alts: [Twilight Arsenal]}
  class_ability:  {name: Thruster,        core: false, role: dodge, alts: [Rally Barricade]}
  movement:       {name: High Lift,       core: false, role: mobility}
  melee:          {name: Thunderclap,     core: false, role: charged melee burst}
  grenade:        {name: Glacier Grenade, core: true,  role: "Stasis crystals to shatter, fuels Facet of Ruin"}
  aspects:
    - {name: Unbreakable,   core: true,  role: grenade-hold Void shield for guarding and overshield}
    - {name: Drengr's Lash, core: false, role: "barricade sends a Suspend wave, class energy loop", alts: [Knockout]}
  fragments:
    - {name: Facet of Protection, core: true,  role: damage resistance when surrounded}
    - {name: Facet of Ruin,       core: true,  role: bigger Stasis shatters}
    - {name: Facet of Courage,    core: false, role: Light abilities hit harder on Darkness-debuffed targets}
    - {name: Facet of Purpose,    core: false, role: buff from Orbs based on Super}
    - {name: Facet of Blessing,   core: false, role: melee kills start health regen}
    - {name: Facet of Balance,    core: false, role: rapid kills refund melee or grenade energy}

weapons:
  kinetic:
    name: Praxic Blade
    hash: 3049715579
    core: true
    role: Exotic Kinetic special-ammo sword, main damage, triggers Kinetic Siphon and Surge
    perks: []
    alts: []
  energy:
    name: Convened Recurve
    hash: 3667861447
    core: false
    role: Void primary bow for range
    perks: []
    alts: [any Void primary]
  power:
    name: Throne-Cleaver
    hash: 3371413059
    core: false
    role: Solar heavy sword for boss damage
    perks: []
    alts: [any heavy sword]

armor:
  exotic:
    slot: gauntlets
    name: Stronghold
    hash: 512777670
    core: true
    role: "sword guarding defense, Restoration after blocking, pairs with Swordmaster 4pc"
    alts: []
  set:
    name: Swordmaster
    pieces_needed: 4
    core: true
    role: "2pc Balestra: sword and melee hits exhaust targets (less outgoing damage). 4pc Stesso Tempo: blocking with a sword grants damage resistance after dropping guard."
  pieces:
    helmet:    {name: Swordmaster's Helm,    hash: 1883377784, mods: [Weapons Mod, Special Ammo Finder, Kinetic Siphon, Kinetic Siphon], tuning: +Weapons / -Health}
    gauntlets: {name: Stronghold,            hash: 512777670,  mods: [Weapons Mod, Firepower, Heavy Handed, Fastball]}
    chest:     {name: Swordmaster's Plate,   hash: 262826703,  mods: [Weapons Mod, Melee Damage Resistance, Concussive Dampener, Lucent Blades], tuning: +Class / -Health}
    legs:      {name: Swordmaster's Greaves, hash: 2639123099, mods: [Minor Melee Mod, Kinetic Weapon Surge, Kinetic Weapon Surge, Stacks on Stacks], tuning: +Weapons / -Health}
    class:     {name: Swordmaster's Mark,    hash: 1934339678, mods: [Weapons Mod, Time Dilation, Time Dilation, Proximity Ward], tuning: +Grenade / -Health}

stats:
  confirmed: false
  priority:
    - {stat: Weapons, min: 100}
    - {stat: Melee}
    - {stat: Class}
    - {stat: Grenade}
  dump: [Health]

artifact:
  name: Encrypted Data Disk
  perks: [Power from Pain, Kinetic Synthesis, Armorsmith, Combination Argent Blade, Singularity Blade, Kinetic Rupture, Sword Storm Combo]

fashion:
  shader: Cursed Azure
  ornaments: [Kaer Morhen Helm, Virtuous Gauntlets, Outlaw Rider Plate, Outlaw Rider Helm, Outlaw Rider Mark]
```

## How it plays

*Inferred from the gear; author to rewrite.*

Close range with Praxic Blade out. Kinetic sword kills make Orbs (Kinetic Siphon), Orbs give Armor Charge (Kinetic Weapon Surge, extended by Time Dilation), and that charge boosts Kinetic damage. Glacier Grenade walls give crystals to shatter for Facet of Ruin. When things get rough, guard: Stronghold and the Swordmaster 4-piece turn blocking into damage resistance, and Unbreakable gives a held Void shield. Swap to Throne-Cleaver for boss damage. Artifact perks Combination Argent Blade and Sword Storm Combo reward sword combos, and Singularity Blade weakens targets while you have a Void buff.

## Adapting it

- **No Praxic Blade:** the build loses its core. Take a Kinetic special sword if one exists, and if not, switch the armor and Surge mods to match whichever sword you use.
- **Missing Swordmaster pieces:** fewer than 2 pieces loses both bonuses, 2 or 3 keeps Balestra only. Fill the gaps with high-Weapons pieces.
- **Possible conflict (claimed):** [[Resist stacks cancel Facet of Protection]]. Stronghold is said to give Resist while blocking, and Swordmaster 4-piece to hold it briefly afterwards, so the fragment may do little here beyond its +10 Melee.
- **Set alternative (claimed):** two-piece [[Sage Protector]] with two-piece [[Techsec]] trades the Swordmaster bonuses for faster abilities and more damage to shields and vehicles.
- **Stats:** reach the Weapons minimum first, then push Melee. Health is the dump stat; the tuning mods trade it away on purpose.

## Open questions for the author

- Weapon perks for all three weapons.
- Is Weapons 100 the real breakpoint? It was a guess. One Praxic Blade build aims for 200 (claimed, see [[Weapons Stat]]).
- Is Facet of Protection worth keeping, given the possible Resist conflict?
- Which activities is this for?
- Is Drengr's Lash core, or flex?
