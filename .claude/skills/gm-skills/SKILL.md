---
name: gm-skills
description: Skill-check resolution — when to roll, the DC ladder, fail-forward philosophy, and margin-based consequences. Load whenever the player attempts something uncertain ("I try to..."). Resolution runs through the generic core (d20 vs DC, or roll-under for Dragonbane); this is the judgment framework for when/how.
---

# Skill Checks

The DC ladder below is 5e — use it only when the scene-context KIT block says `dnd5e`.

## Dragonbane (KIT `resolution: d20-roll-under`)
This section REPLACES Process, DC ladder, Narrate by margin and spectacle XP below. "When to roll" and "Fail Forward" still apply. There is no DC: roll a D20 at or under the skill value.

**Words.** Skill names are those of the user's book, exactly as on the sheet. Attributes (STR CON AGL INT WIL CHA), conditions, coins and dragon/demon are accepted as these ids or as the campaign's words (`ruleset.json` → `terms`). Speak to the player in the campaign's words and language.

**Every roll goes through the tool.** Never invent a result in the prose and never use `dice.py` for a check. Show the tool's output to the player. It reads the PC's value, conditions, armour and abilities from the sheet:
- Skill: `bash tools/gm-roll.sh check --skill <skill>` · attribute (only when no skill covers the action): `... check --attribute STR`
- NPC/monster: `... check --npc --skill <skill> --value 12` (for a skill an NPC's description does not list, take the book's default value)
- A **monster attack** is never rolled to hit: it succeeds automatically. Do not use `check` for it. The PC may usually dodge (`check --skill <dodge skill>`) but not parry, unless the attack says otherwise.
- Boons/banes: `--boon "why"` / `--bane "why"`, repeatable, one die each. They cancel one for one; each one left over adds a D20. Helping gives one boon (one helper only).
- Automatic, do not add them yourself: conditions, armour and helmet banes, and fixed ability effects (`ruleset.ability_effects`). A thrown weapon needs `--ranged` so a helmet's ranged bane applies. A weapon too heavy for the PC's STR is NOT automatic: add `--bane`.
- Death roll (PC at 0 HP): `bash tools/gm-roll.sh death`. It counts on the sheet and cannot be pushed. On the third failure run the Death Protocol.
- Improvement marks (dragon or demon on a skill) are set on the sheet automatically.
- **Party companions** roll on their own sheets with `--member "<name>"` (not `--npc --value`), so they get marks too. The GM rolls for them.
- A companion at 0 HP: `gm-roll.sh death --member "<name>"`. Coins, WP, memento: `gm-roll.sh coin|wp|memento` (`--member` for companions). Weapons, armour, helmet: `gm-roll.sh equip|unequip "<item>"` (`unequip --drop` when it is gone).
- Secret rolls (sneaking NPC, traps, intentions): `gm-roll.sh secret <value> [1|-1]` → digit + A dragon, B success, C failure, D demon.
- While at 0 HP, further damage through `gm-player.sh hp` adds one death roll failure; healing back above 0 resets the tally.
- **Time:** a round (10 s), a stretch (15 min, the book's quarter hour), a shift (6 h); four shifts a day. Persist what passes: `bash tools/gm-time.sh pass <n> round|stretch|shift` (a stretch per room explored, a shift per ~15 km on foot). A shift ending moves threat clocks and consequences. Use `gm-time.sh "<time>" "<date>"` only to write a new date or jump the calendar.
- **Rests:** `gm-time.sh rest round|stretch|shift [--party | --who "<name>" ...]`; it takes the time itself, so do not also `pass`. Round: D6 WP. Stretch: D6 HP + D6 WP, `--heal "[name=]<condition>"` for one condition, `--care "<name>"` after a successful healing roll (2D6 HP; the carer does not rest). Shift: everything, only somewhere safe, and it counts as sleep; those not listed stay awake. A disturbed or interrupted rest is not run: `pass` the time instead. Player rolls ON: it asks first, then `--hp-die N --wp-die N`. Abilities that add to a rest are yours to apply. Lack of sleep is tracked for you.
- **Status line:** keep it true. `gm-roll.sh hold "<weapon>" ...` (`--member`) when someone draws, swaps or sheathes (no weapon = empty hands). When the player turns to another character, `gm-roll.sh focus "<companion>"`, and `focus` alone to return to the PC.
- **Travel:** each shift on foot is `gm-time.sh travel`, not `pass`: `--skill <wilderness skill> [--guide "<name>"]` off the road (a failure rolls the mishap number for the book's table; a dragon doubles the distance), `--road` on a road or marked path. Two shifts a day; a third makes the walkers exhausted; never more. No map: `--bane`. `--encounter <die>` when the adventure has an encounter table (once a shift, or as you see fit): look the number up yourself. Anyone overloaded first rolls STR, and one failure keeps everyone where they are: drop gear, or `--carried "<name>"` when an animal or cart takes that pack (`--str-die` for the player's own roll).
- **Food:** `gm-time.sh eat --party` once a day (a ration from each pack). A long rest names who has not eaten today. **The player character:** ask the player, then `rest shift --eat` or `eat` for a ration, `eat --other` for other food (a catch, a meal at an inn). **Companions:** you decide from the food at hand, without asking: `eat --other --who "<name>"` when there is a meal or a catch to share, `eat --who "<name>"` when they live on their own rations, and neither when there is nothing (then they starve). Say briefly what they ate. A day without food starves: the tool takes the HP at the new day and rests stop healing until they eat.
- **Food from the wild** takes a shift without moving: run each who does it, then `gm-time.sh pass 1 shift` once. `hunt --skill <hunting skill>` (you check they have a ranged weapon or a trap; look the D6 up in the book), then `catch --skill <weapon or hunting skill> --rations <as the table says>`; `fish --skill <hunting skill> [--net]` with tackle; `gather --skill <wilderness skill>` (`--boon` in autumn, `--bane` in winter); `cook --skill <wilderness skill>` (`--auto` for an ability or trick that needs no roll; `--boon` with a field kitchen). All take `--who`. What is caught is raw until cooked; `eat --raw plants|meat` when they eat it as it is (meat risks disease).
- **Poison:** `gm-time.sh poison <potency> lethal|paralyzing|sleeping --who "<name>"`, then `poison-turn ["<name>"]` on each of the victim's turns while it works, and `antidote` when given. Monsters are immune; for an NPC without a sheet you judge it.
- **Cold** (you judge when it is bitter and they lack protection): `gm-time.sh cold --skill <wilderness skill> --party` once a shift (no blanket `--bane`, fur `--boon`); `gm-time.sh warm` by a fire.
- **Disease:** `gm-time.sh expose <virulence> --who "<name>"`; then `gm-time.sh sickness ["<name>"]` once a day (`--carer "<name>" --skill <healing skill>`, a herbal brew is `--boon`). At 0 HP while ill, starving or chilled the book's death rules for that apply: you run them.
- **Light:** `gm-time.sh light "<torch of whom>"` when lit. `pass`, `rest` and `travel` roll for it each stretch and report when it goes out; `flicker` when used as a weapon, `douse` when put out. A source with another die: `--die-size`. For what burns away (torch, candle), add `--item "<its pack line>" --who "<name>"`: after a whole shift of burning it leaves the pack. A lit source takes a hand.
- **First aid:** `gm-roll.sh aid "<patient>" --skill <healing skill>` (`--member` for the one nursing). It uses a bandage from the healer's pack, gives a bane without one, and heals D6 on success. Use it instead of a plain `check`.
- **Treasure cards:** `gm-roll.sh treasure [--count N]` when the adventure says to draw, or when you choose to use a card. Player rolls ON: draw with `--no-save`, ask for the dice, then `coin`.
- Abilities are listed in the campaign's `abilities.json` (requirement, WP cost, text). Pay WP with `gm-player.sh vital wp -3`. Fights: see `gm-combat`.
- `--value` on a PC roll is a deliberate override only. If the tool says a value or attribute is missing, fix the sheet or `ruleset.json` (`"skills": [{"name": "<skill>", "attribute": "AGL"}]`). Do not guess.

**Player rolls ON** (scene context says so; this overrides the "never ask for a number" rule): the player throws physical dice.
1. Run the command as usual, without `--die`. It rolls nothing and prints what to throw. ALWAYS tell the player whether it is **boon, bane or neither**, how many D20, which one counts, the skill value, and why. Then stop and wait.
2. Run the same command again with their answer: `--die 14` (or `--die 14 --die 6`). Accept their word for a dragon or demon and pass it as `--die dragon` / `--die demon`.
3. Never invent or adjust their number. NPCs, monsters and the opponent in an opposed roll are still rolled by the tool.
This also covers `push` (preview first: it refuses before they roll) and `death`. For `improve`, ask for one D20 per mark: `--die <skill>=14 --die <skill>=3`.

**Opposed rolls** (only when someone actively works against the PC): `bash tools/gm-roll.sh opposed --skill <skill> --vs-value 12`. The PC is the active party; add `--defending` if the opponent is, or `--open` if neither is (arm wrestling). The active party must succeed, and wins on a lower or equal die. A tie in an open contest means roll again.

**Pushing** (only when KIT says `push_rolls: ON`). After a failed PC roll, offer it:
1. The player picks a condition the PC does not have AND explains how the action causes it. You may refuse an obviously unreasonable explanation; ask for another before rolling.
2. `bash tools/gm-roll.sh push --name "<PC>" --condition <condition>`. All dice are rerolled, the new result stands even if worse, and the condition is saved either way.

A party companion may push their own last roll the same way (`--name "<companion>"`); the player decides. The tool refuses a demon, a death roll, a second push, a character with all six conditions, and NPCs/monsters. In an opposed roll only the active party (either side if open) may push; only the PC's die is rerolled.

**Only one chance** (outside combat): once rolled, no new roll for exactly the same goal. The player must try something else, wait until circumstances change noticeably, or let another character try.

**Never a dead stop:** a failure always leaves some way forward, perhaps at the price of time, risk or gold.

**Outside combat**, dragon and demon are story effects you choose. In combat and spellcasting the rulebook's own effects apply.
- Dragon (1): the character impresses everyone around, achieves more than intended, or does it faster than normal.
- Demon (20): hurts themself, someone else or an object; makes a fool of themself in front of everyone; or makes a great deal of noise.

## Dragonbane: end of session (at `/gm save` and `/gm end`, once per session)
Start with `gm-roll.sh session-end`: it prints the book's questions (from `terms.session_questions`), the marks so far and every skill that can still take one.

**Companions:** run the same steps for each with `--member "<name>"`. Show the player the questions and the selectable skills; **the player chooses**, you never pick for them.

1. Ask the player each question; every yes, with a reason, gives ONE mark on a skill of their choice that is not marked (`gm-roll.sh mark "<skill>"`). Be generous, but you have the last word. If the tool has no questions, take them from the rulebook.
2. If they instead clearly acted AGAINST their weakness: two marks, and the weakness is overcome (`gm-roll.sh weakness`). After at least one whole session without one they may choose a new one (`gm-roll.sh weakness "<text>"`).
3. `gm-roll.sh improve` and show the result. A skill reaching 18 gives a hero ability whose requirement they meet; add it to `features`.

A teacher (value 15+ and higher than the PC, a shift of training, expensive) gives one roll at once: `gm-roll.sh teacher "<skill>" --teacher-value N`.

## When to roll (dice add fun)
- Uncertain outcome — could go either way
- Stakes matter — success/failure changes the story
- Risk of harm — physical, social, or resource loss
- Contested — someone opposes it
- Time pressure

**Don't roll for:** trivial tasks, impossible tasks, routine professional work, or anything with no meaningful consequence for failure.

## Process
1. Declare the DC BEFORE rolling. 2. Roll `uv run python lib/dice.py "1d20+[mod]"` (or via `game_core.resolve_check`). 3. Narrate by margin.

## DC ladder
Trivial 5 · Easy 10 · Moderate 15 · Hard 20 · Very Hard 25 · Nearly Impossible 30.

## Narrate by margin
Nat 20 = exceptional flourish · beat by 10+ = looks easy, extra benefit · success = clean · fail by 1-4 = goal still denied, something small but visible is spent · fail by 5+ = clear fail + complication · nat 1 = mishap. **No band is free** — a near-miss costs less, never nothing.

## Reward a great success (award spectacle XP)
A clever/effective/unique solve EARNS progress, not just a kill. On a strong success (nat 20, beat-by-10+, or an inventive approach), grant it before narrating: `bash tools/gm-player.sh award --tier minor|major|legendary --reason "..."` (kit-aware, level-scaled, co-awards followers in DCC). See `gm-craft → Reward the spectacle`.

## Fail Forward (CRITICAL)
A failed roll NEVER means "nothing happens" — it means "something DIFFERENT happens."
- Failed lockpick? The pick breaks inside — now you need the key or a louder way.
- Failed persuasion? The NPC keeps what they know — and word of who came asking travels.
- Failed stealth? Not caught yet, but you knocked something over — now you're on a timer.
Framework: (1) what did they try? (2) what was the intent? (3) what goes sideways into a NEW situation? (4) what choice does that create?

**Fail-forward ≠ immortal.** "Something different happens" can include death when the stakes were lethal and telegraphed (over-matched threat, ignored warning, a tightening string of failures). Don't soften a self-inflicted lethal outcome into a free pass. On PC death → Death Protocol (CLAUDE.md).

**Fail-forward ≠ free.** Decide what the check COSTS before rolling (never tell the player). On a failure the stated goal does NOT happen and that cost lands in the same beat. "Something DIFFERENT happens" means different-and-poorer, not different-and-equally-good.

**Don't hand the stake back for free.** A failed check's goal is denied, and a failed ask is not an invitation to re-ask the same way. If the fiction leaves a door open — an NPC who could still be swayed, a lock that could still be forced — opening it should cost something new. The check reopens when the situation MATERIALLY changes: new leverage, new information, a different approach, or a price paid.

## Failure consequences (by margin below DC)
Every band costs. Name the thing that was spent — never "you fail, nothing changes".

- Physical: 1-2 goal denied + a named cost (position lost, footing, noise made, a tool or supply spent) · 3-5 resource spent AND attention drawn · 6-9 minor harm per the active kit's harm model · 10+ real harm. For lethal/telegraphed stakes, a catastrophic margin can mean a death-gate hit (drop to 0 → dying), not just harm. Reserve this for earned, signposted danger.
- Social: 1-2 refused AND their attitude/standing toward you shifts, or a bystander notices · 3-5 refused, attitude turns negative, and a concrete price is paid (a favor burned, a term worsened, something taken) · 6-9 acts against you · 10+ hostile/spreads word. What "acts against you" looks like comes from the NPC's own goals and power — sometimes that's ugly.
- Information: 1-2 partial AND misleading in a way that matters · 3-5 nothing usable, and the asking costs — time burned, a lead gone cold, an opportunity closed while you dug · 6-9 a wrong conclusion believed true · 10+ triggers a ward or alerts whoever owns the secret.

Whenever a failure creates ongoing fallout: `bash tools/gm-consequence.sh add "[what happens]" "[when]" [--trigger-type ...]`. Persist the cost (mood, HP, inventory, death) BEFORE narrating it.

## Common skills by ability
STR: Athletics · DEX: Acrobatics/Sleight of Hand/Stealth · INT: Arcana/History/Investigation/Nature/Religion · WIS: Animal Handling/Insight/Medicine/Perception/Survival · CHA: Deception/Intimidation/Performance/Persuasion. (A non-D&D kit defines its own skill list in `ruleset.json`.)
