---
name: gm-spellcasting
description: D&D-kit spellcasting mechanics — spell slots by level, casting resolution, and concentration. Load when a player casts a spell in a dnd5e-kit campaign. Spawn the spell-caster agent for spell details. Also holds Dragonbane magic for a campaign whose KIT resolution is d20-roll-under. Other kits use their own ruleset magic systems.
---

# Dragonbane (KIT `resolution: d20-roll-under`)
Use ONLY this section; ignore everything under "Spellcasting Mechanics (D&D kit)". Spell names and texts come from the campaign's `spells.json` (spawn `spell-caster` for one); never from memory.

## Casting
`bash tools/gm-roll.sh cast "<spell or trick>" [--grade 1-3] [--from-book] [--boon "why"] [--bane "why"]` (`--member "<name>"` for a companion). The tool checks known, prepared, school, metal marked on the sheet and WP, rolls, and saves the cost. WP are lost on a failure too. A trick needs no roll. Power from the body: `--body-die T6` at 0-1 WP, never for healing magic.

**Yours to judge before the command:**
- Components: word (loud voice), gesture, focus (held in the hand), ingredient (used up: remove it). One missing means no spell. Every trick needs a gesture.
- Metal: names in `metal_unknown` are not marked. Worn metal armour or helmet, or a weapon at hand that is partly metal (axes, spears, arrows, studded leather; not staves, clubs or slings) stops magic.
- Range, targets, duration. An area spell can be dodged, not parried; leaving someone out of it gives a bane.
- A reactive spell does not cost the turn, and cannot be cast unprepared from the book. From the book takes double time.
- Concentration ends on another action, on damage, or on a failed fear roll.

## Outcomes
- Dragon: it takes a dragon to resist or dodge it, and the player picks one: double damage or range, no WP cost (`gm-roll.sh refund`), or one more spell at once with a bane.
- Demon: may not be pushed. The tool rolls a mishap when `ruleset.json` has `"magic_mishaps": true`: apply it.
- A failed PC roll may be pushed as any roll (`gm-roll.sh push`); no new WP.

## Preparing and learning
- `gm-roll.sh prepare "<spell>" ...` replaces the list (limit: base chance for INT). It takes a shift with the spellbook, may be part of a long rest: pass the time yourself.
- `gm-roll.sh learn "<trick>"` at once (a quarter hour). `learn "<spell>" --from teacher|book` notes the lesson; after the session `study "<spell>" [--skill <language skill>]` spends the school's improvement mark. Do `study` BEFORE `improve`.

---

# Spellcasting Mechanics (D&D kit)

**STEP 0 — KIT GUARD.** If the scene-context KIT block is not `dnd5e`, close this skill and resolve magic through the world's own system.

When a player casts a spell: spawn the `spell-caster` agent for details, check slots, resolve.

- **Attack spells:** d20 + spell attack bonus vs AC.
- **Save spells:** target rolls save vs spell save DC.
- **Utility:** apply effect.

## Spell Slots by Character Level
| Lvl | 1st | 2nd | 3rd | 4th | 5th |
|-----|-----|-----|-----|-----|-----|
| 1 | 2 | - | - | - | - |
| 2 | 3 | - | - | - | - |
| 3 | 4 | 2 | - | - | - |
| 4 | 4 | 3 | - | - | - |
| 5 | 4 | 3 | 2 | - | - |
| 7 | 4 | 3 | 3 | 1 | - |
| 9 | 4 | 3 | 3 | 3 | 1 |

## Concentration
One concentration spell at a time. On damage: Con save DC 10 or half the damage (whichever higher) or lose it. A new concentration spell ends the previous.
