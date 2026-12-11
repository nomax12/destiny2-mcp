---
type: build
class:
subclass: "[[]]"
exotic_armor: "[[]]"
exotic_weapon:
armor_set:
activity: []
tags: []
artifact:
status: draft
author:
created: {{date:YYYY-MM-DD}}
source:
---
# {{title}}

One or two sentences: what the build does and what it is built around.

```yaml d2-build
schema: 1
class:

subclass:
  name:
  hash:
  super:         {name: , core: false, role: ""}
  class_ability: {name: , core: false, role: ""}
  movement:      {name: , core: false, role: ""}
  melee:         {name: , core: false, role: ""}
  grenade:       {name: , core: false, role: ""}
  aspects:
    - {name: , core: true, role: ""}
    - {name: , core: false, role: ""}
  fragments:
    - {name: , core: false, role: ""}

weapons:
  kinetic: {name: , hash: , core: false, role: "", perks: [], alts: []}
  energy:  {name: , hash: , core: false, role: "", perks: [], alts: []}
  power:   {name: , hash: , core: false, role: "", perks: [], alts: []}

armor:
  exotic: {slot: , name: , hash: , core: true, role: "", alts: []}
  pieces:
    helmet:    {name: , hash: , mods: []}
    gauntlets: {name: , hash: , mods: []}
    chest:     {name: , hash: , mods: []}
    legs:      {name: , hash: , mods: []}
    class:     {name: , hash: , mods: []}

stats:
  confirmed: false
  priority:
    - {stat: Weapons}
  dump: []

artifact:
  name:
  perks: []
```

## How it plays

## Adapting it

## Open questions for the author
