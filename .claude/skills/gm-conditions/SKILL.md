---
name: gm-conditions
description: Status conditions and exhaustion reference (blinded, charmed, frightened, grappled, paralyzed, poisoned, prone, restrained, stunned, unconscious, etc.). Load when applying or resolving a condition. Persist via gm-condition.sh (PC) / gm-npc.sh condition (party) / gm-combat.sh condition (enemies).
---

# Conditions

## Dragonbane (KIT `resolution: d20-roll-under`)
Only this section applies; the 5e tables below do not. Six conditions, each a bane on rolls against one attribute and the skills based on it:

| Condition id | Attribute |
|---|---|
| exhausted | STR |
| sickly | CON |
| dazed | AGL |
| angry | INT |
| scared | WIL |
| disheartened | CHA |

The book's word for each is in `ruleset.json` → `terms.conditions`; use that word with the player and on the sheet.

`gm-roll.sh` applies the bane automatically. Persist with `bash tools/gm-condition.sh add|remove "<PC>" <condition>`; spell the condition as `terms.conditions` does (or the id when there is none). A push saves its condition itself.

- **Gaining:** usually by pushing a roll (see `gm-skills`): the player justifies it in the fiction and you may refuse an obviously unreasonable explanation. Monsters and spells can also give conditions.
- **Already held:** choose another. With all six, no more can be taken and rolls cannot be pushed; a condition from another cause costs D6 WP instead.
- **Roleplay:** conditions should colour how the character is played.
- **Healing is by resting** (no actions needing rolls or WP during a rest):
  - Round rest (snabb vila, one round): no conditions heal.
  - Stretch rest (kort vila, a quarter hour, once per shift): heal ONE condition of the player's choice. A dramatic interruption means nothing heals.
  - Shift rest (lång vila, one shift, safe place, no enemies near): heal ALL conditions. Interrupted by combat or hard work, it does not count.

The condition list below is 5e — apply it only when the scene-context KIT block says `dnd5e`.

| Condition | Effect |
|-----------|--------|
| Blinded | Can't see; auto-fail sight checks; disadvantage on attacks |
| Charmed | Can't attack charmer; charmer has advantage on social checks |
| Deafened | Can't hear; auto-fail hearing checks |
| Frightened | Disadvantage while source in sight; can't move closer |
| Grappled | Speed 0 |
| Incapacitated | No actions or reactions |
| Paralyzed | Incapacitated; can't move/speak; auto-fail Str/Dex saves; melee crits |
| Poisoned | Disadvantage on attacks and ability checks |
| Prone | Disadvantage on attacks; melee vs it has advantage |
| Restrained | Speed 0; disadvantage on attacks and Dex saves |
| Stunned | Incapacitated; can't move; barely speak |
| Unconscious | Incapacitated; can't move/speak; unaware; drops prone |

**Unconscious at 0 HP is the dying gate, not death.** It resolves to stable (healed/saves) or dead (kit's death rule). On PC death, persist it and run the Death Protocol (CLAUDE.md).

## Exhaustion
1: disadvantage on ability checks · 2: speed halved · 3: disadvantage on attacks & saves · 4: HP max halved · 5: speed 0 · 6: death.
