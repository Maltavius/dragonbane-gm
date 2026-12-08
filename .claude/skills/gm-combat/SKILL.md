---
name: gm-combat
description: D&D-kit combat mechanics — initiative, attack/damage resolution, XP-by-CR awards, combat modifiers, and death saves. Load when a hostile action is declared or combat starts in a campaign whose World Kit is dnd5e. Also holds Dragonbane combat for a campaign whose KIT resolution is d20-roll-under. For other kits, use the generic core (game_core.py) and the active ruleset instead.
---

# Dragonbane (KIT `resolution: d20-roll-under`)
Use ONLY this section; ignore everything under "Combat Mechanics (D&D kit)". Roll with `gm-roll.sh` (see `gm-skills`). Companions roll with `--member "<name>"` so dragons and demons mark their skills.

## Running a fight
`bash tools/gm-combat.sh start`, then add EVERYONE involved: `add-pc`, `add-enemy "<NPC>" <HP> [--group g] [--ally]`, `add-monster <name>`. Then `initiative`: cards 1-10, lowest acts first, redrawn every round (`next-turn` does it). More than ten cards: identical NPCs share one with `--group`. Surprise attack: the attackers choose (`--card "Name=1"`, first round only). **Waiting:** at the start of their turn, before doing anything, a PC or NPC may swap cards with someone later in the order: `wait "<other>"`. The other cannot refuse; not someone whose turn is used, or who has waited. Offer it when the order matters; monsters never wait. **A parry or dodge** uses up that turn: `react "<who>"` right away (not for an ability that grants an extra one). A monster with several turns takes `--card N`. **Keeping the card** (the heroic ability that does it, 1 WP, no action): ask whoever has it BEFORE the `next-turn` that ends the round, then `keep "<who>"`; it takes the WP, and the next draw leaves them that card. Never offer it after the new cards are out. For an NPC without a sheet, count the WP yourself. PC HP: `gm-player.sh hp`; enemies: `gm-combat.sh hp`.

## Actions (one per turn)
Sprint (double movement) · melee attack (2 m, long weapons 4 m) · ranged attack · parry or dodge (reactive: replaces your own turn; parrying a ranged attack needs a shield) · pick up an item · don/doff armour or helmet · help (a boon) · first aid (healing skill on someone at 0 HP) · rally (persuade someone at 0 HP to fight on) · break down a door · pick a lock (sleight-of-hand skill; bane without picks) · use an item · activate an ability · cast a spell · round rest (D6 WP, once per shift).
**Free:** draw, swap or sheathe a weapon · drop prone or stand · drop an item · shout a few words.

## Movement and special cases
- A leap as long as half their movement takes a roll of the jumping skill but no action; hops of a quarter or shorter are automatic. Opening a door that is not locked uses up half the movement.
- You cannot pass a standing enemy who blocks you.
- **Free attack:** leaving an enemy within 2 m means a dodge roll; on a failure the enemy attacks at once, no parry or dodge. Involuntary movement never triggers it.
- **Sneak attack** (never during active combat): first a sneak roll (`--bane "within 2 metres"` for melee range). Success: choose your card, the attack has a boon and cannot be dodged or parried, and a weapon with the book's subtle feature rolls one more damage die. Failure: draw initiative.
- **Ambush:** victims roll the spot-danger skill (with a bane if the ambush is well prepared). Those who fail get the last cards (`--card "Name=10"`).
- **Overloaded** (scene context says so): STR roll to move in a round or travel a shift. Carrying a person means overloaded and unable to fight.

## Monsters are not NPCs
Animals and humanoids roll to hit like the PC. A **monster** does not:
- Some stat blocks give ferocity as a rule (shown as a note in the fight): work out the number and pass `add-monster <name> --ferocity N`.
- A boxed stat block without its own table says in its `description` whose attacks it uses: `add-monster <name> --attacks-from <monster>`; apply any extra damage the description gives.
- A stat block named after a box in an adventure (`local` and `chapter` in `monsters.json`) is for that place only; elsewhere use the general creature.
- `gm-combat.sh attack <name>` rolls its attack table, on the table's own die (or `--attack N` to choose). It hits automatically and never repeats the previous attack. Apply the text.
- As a rule a dodge works against it and a parry does not; the attack's own text overrides this.
- One turn per point of ferocity, each with an action and a movement (movement may be split around the attack). Monsters never wait.
- Size: small blocks nothing · normal 2×2 m · large 4×4 m · huge 8×8 m · swarm blocks nothing.
- Tougher or weaker: `add-monster ... --ferocity N --hp N` changes that encounter only.
- An attack that gives a condition the PC already has: the player picks another. With all six, lose D6 WP instead.

Damage dice, damage bonus, armour and weapon breakage are yours to apply; the tool does not roll them.

---

# Combat Mechanics (D&D kit)

**STEP 0 — KIT GUARD.** If the scene-context KIT block is not `dnd5e`, close this skill and resolve the fight through the generic core (`game_core`) and the active ruleset.

Persist combat with `bash tools/gm-combat.sh` (start/add-enemy/hp/condition/next-turn/end) so HP and initiative survive resumes.

## Flow
1. Get enemy stats (`features/dnd-api/monsters/dnd_monster.py "[creature]" --combat` or quick: AC 13, HP 15, +3, 1d6+1).
2. Initiative: `uv run python lib/dice.py "1d20+[dex]"` per combatant; order high→low.
3. Each turn: attack `1d20+bonus` vs AC; on hit roll damage; update HP via `gm-combat.sh hp`.
4. Resolution: award XP, handle loot (persist BEFORE narrating), advance time.

## XP by Challenge Rating
| CR | XP | CR | XP | CR | XP |
|----|-----|----|----|----|----|
| 0 | 10 | 4 | 1,100 | 10 | 5,900 |
| 1/8 | 25 | 5 | 1,800 | 11 | 7,200 |
| 1/4 | 50 | 6 | 2,300 | 13 | 10,000 |
| 1/2 | 100 | 7 | 2,900 | 15 | 13,000 |
| 1 | 200 | 8 | 3,900 | 17 | 18,000 |
| 2 | 450 | 9 | 5,000 | 20 | 25,000 |
| 3 | 700 | | | | |

Bonus: clever tactics +25%, creative environment +10-25%, social victory +50%.

**Non-kill wins still earn XP.** When a fight is won WITHOUT a kill — driving the enemy off a ledge, baiting two enemies into each other, an environmental kill, a daring escape from a lethal foe, surviving telegraphed over-CR odds — award it like a kill: `bash tools/gm-player.sh award --tier minor|major|legendary --reason "..."` (kit-aware, level-scaled; co-awards followers in DCC). See `gm-craft → Reward the spectacle`. Combat's CR→XP is just one source of XP among many.

## Modifiers
Advantage = 2d20 keep high; Disadvantage = keep low. Half cover +2 AC; 3/4 cover +5. Flanking = advantage (melee). Prone: advantage melee / disadvantage ranged. Crit (nat 20) = double damage dice then add mods. Nat 1 = auto-miss.

## Death & Dying
0 HP → unconscious + death saves (DC 10 Con each turn): 3 successes = stable, 3 failures = death. Nat 20 = 1 HP + conscious. Nat 1 = 2 failures. Damage ≥ max HP = instant death.
Death is real and reachable — don't fudge saves to keep a doomed PC alive. Telegraph lethal fights first (an over-CR enemy should *read* as deadly), but once the player commits against the odds, let the dice fall. On PC death, run the **Death Protocol** (CLAUDE.md): persist → narrate → offer the character hand-off. The session does not end.
