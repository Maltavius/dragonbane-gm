---
type: Module
title: Game core and World Kit
description: The system-agnostic engine and the per-campaign ruleset that configures it — and the two separate rule surfaces a world actually plays by.
sources:
  - { resource: /lib/game_core.py }
  - { resource: /lib/world_kit.py }
  - { resource: /lib/roll_under.py }
  - { resource: /lib/dragonbane_combat.py }
  - { resource: /lib/terms.py }
  - { resource: /lib/dragonbane_tables.py }
  - { resource: /lib/dragonbane_books.py }
  - { resource: /lib/dragonbane_chargen.py }
  - { resource: /lib/overview_seed.py }
generated: { by: claude-opus-4-8[1m], at: 2026-08-15T16:22:00Z }
---

# Game core and World Kit

`game_core.py` is the engine every world runs on; `ruleset.json` is the per-campaign
declaration of how *this* world plays; `WorldKit` binds them. The docstrings on both
modules state their own contracts. What follows is only what spans files.

## A world plays by TWO rule surfaces, not one

This is the fact that most often surprises someone editing rules, because the two live
in different files, are loaded by different code, and used to be surfaced to the GM
from the *wrong* one.

| Surface | Lives in | Read by | Holds |
|---|---|---|---|
| **Mechanics** | `ruleset.json` | `WorldKit` | kit identity, stat schema, progression, resolution, vitals, skills, **signature_systems** |
| **Legacy flavor** | `campaign-overview.json` → `campaign_rules` | `WorldKit.campaign_rules()` | loot boxes, viewer counts — used only when the kit has no signature_systems |
| **Rules prose** | the file named by `ruleset.rules_doc` | `WorldKit.rules_doc_path()` | long-form rules text, loaded on demand |

**Signature systems on the kit ARE rendered in scene context.** YOUR WORLD'S RULES
prints `WorldKit.signature_systems()` when the ruleset has any (list form, or the
Conan dict-of-name→summary migration case — both normalize to `{name, summary}`),
never truncated. `campaign_rules` is the **legacy fallback** for campaigns that
never got systems onto the kit (DCC's fixture is this case). Adding a system to
`ruleset.json` is no longer a silent no-op.

`overview_seed.py` still exists because imports used to leave `campaign_rules` empty
while the book's systems lived in prose inside a plot description — that path still
feeds the fallback. See [scene-context](scene-context.md).

## The resolution model is executed, not just declared

`resolution.model` picks the dice a check is actually rolled on — `resolve_check`
dispatches on it, so a 2d6 world rolls 2d6 rather than a d20 wearing a 2d6 label. Four
models ship:

| Model | Roll | Success | Crit / fumble |
|---|---|---|---|
| `d20-vs-dc` (default) | 1d20 + mod | total ≥ DC | natural 20 / natural 1 |
| `2d6-plus-mod` | 2d6 + mod | total ≥ DC | 12 / 2 |
| `dice-pool` | N d6, N = the modifier (min 1) | successes ≥ DC | all dice hit / none do |
| `d20-roll-under` | 1d20, extra dice per net boon/bane | die ≤ skill value, passed as the modifier; DC ignored | natural 1 / natural 20 |

All four return the same core keys (`die`, `modifier`, `total`, `dc`, `success`, `margin`,
`critical`), so callers do not branch. In the pool, `die` carries the success count and
`modifier` the pool size, and the DC is **successes required**, not a total to beat. The
face that counts as a success is `target` (default 5), and `advantage`/`disadvantage`
means an extra/fewer die rather than a second d20.

`opposed_check` takes the same optional `model` and rolls both sides on it, ranking them
on that model's own axis — totals for d20 and 2d6, success counts for a pool. A contest
has no DC, so each side is resolved at DC 0 and only its axis value is read. Roll-under is
the exception: `contest_winner` makes the active party (`a`) win only on a success, on a
lower or equal die. With `open_contest` there is no active party, and `tie` (both fail, or
equal successful dice) means roll again.

The `model` argument is optional on both and defaults to `d20-vs-dc`, which is why every
pre-existing caller — including the whole `dnd5e` path — is unaffected. `WorldKit.resolve()`
and `WorldKit.oppose()` are the doors that supply the campaign's model.

## `d20-roll-under`: Dragonbane

Code, commands and saved keys are English (`STR` ... `CHA`, condition ids such as `dazed`).
The words of the user's book, in any language, are the campaign's `ruleset.json` → `terms`,
read through `lib/terms.py` (`WorldKit.terms()`): they are accepted as input, written on
sheets as condition names, and used for every printed line, including the status line.
`game_core` only ever sees ids. See [the schema reference](../schema-reference.md).

The skill value is passed as `modifier` and `dc` is ignored. A 1 always succeeds
(dragon), a 20 always fails (demon). `advantage` may be a list: boons and banes
cancel one for one and each one left over adds a d20, keeping the lowest for a boon and the
highest for a bane. Six conditions (`ROLL_UNDER_CONDITIONS`) each add one bane on rolls
against one attribute, when the caller passes `attribute` and `conditions`. On top of the
common keys the result carries `rolls`, `advantage` (net count) and `attribute`.

## Pushing a roll

An optional rule, off unless `ruleset.json` has `"push_rolls": true` (the literal boolean).
`game_core.push_check` is the pure half: it rerolls every die with the original net
boons/banes and returns the chosen `condition` for the caller to persist. The new condition
does not affect the reroll. It raises before any die is rolled when:

- the roll succeeded (a die under the value that **lost an opposed roll** counts as failed)
- the die was a 20, the roll was already pushed, or it was marked unpushable
- the character already has all six conditions, or already has the chosen one

`lib/roll_under.py` is the stateful half: it checks the flag and that the name is the PC's or a
party companion's, judges the push against that character's last roll (`last-roll.json` for
the PC, `last-rolls-party.json` for companions; NPC rolls are never recorded, so they cannot
be pushed), and saves the condition on that sheet whether or not the reroll succeeded. In an
opposed roll only their die is rerolled and compared with the opponent's old one; only the active
party may push, or either side of an open contest. A tie cannot be pushed.

## Roll-under needs state, so it has its own door

`bash tools/gm-roll.sh` (`check`, `opposed`, `push`, `death`) is how a campaign rolls;
`dice.py` alone bypasses everything below.

- **Value:** the sheet's `stats`, `skills` or `secondary_skills`. A missing value is an
  error, never a guess. `--value` is required for NPCs and overrides the sheet for the PC.
- **Skill → attribute:** `ruleset.skills`, else the secondary skill's own entry on the sheet.
- **Automatic modifiers, each with its reason in the output:** conditions; `armor` /
  `helmet` `bane_on` (`ranged_attacks` covers skills marked `ranged`, or `--ranged`);
  `ruleset.ability_effects` matched against the sheet's `features`. Armour and abilities
  apply to skill rolls only.
- **Writes:** death-roll counts, D6 HP after three successes, and improvement marks
  (`improvement_marks`) for a dragon or demon on a skill. Three failed death rolls are
  reported, not persisted as death.

`PlayerManager.modify_hp` keeps the count honest under this model: damage at 0 HP is a
failed death roll, and any healing above 0 clears it.

Advancement is also there, under progression model `skill-marks` (no level or XP; XP awards
are refused): `session-end` (the questions and selectable skills), `mark`, `improve` (a d20
per mark, higher than the value raises it, cap 18, marks erased), `teacher`, and `weakness`.
`--member` runs these and skill checks on a companion's sheet. The player answers the
questions, as `gm-skills` describes. A hero ability at 18 is announced, not added.

`carry_load` computes encumbrance, shown in the scene brief as `Encumbrance: used/capacity`.

## Roll-under combat and book data

`combat_manager.py` hands over to `lib/dragonbane_combat.py` when the kit is `d20-roll-under`.
Initiative is cards 1-10 redrawn each round, one per point of ferocity for a monster, one
shared per `--group`. `wait` swaps the current turn with a later one, and `react` marks a
coming turn as used by a parry or dodge; `keep` pays 1 WP to hold a card into the next
round, declared before it is drawn. Monster attacks come from the D6 table, hit automatically and never
repeat the previous one. The PC's HP stays on the sheet. Damage dice, damage bonus, armour
and weapon breakage are not computed.

`lib/dragonbane_books.py` (`gm-extract.sh write-abilities` / `write-monsters`) reads the PDFs by
font and column, taking the heading words and typefaces from the campaign's
`ruleset.json` → `layout`, with no LLM or RAG, into the campaign's `abilities.json` /
`monsters.json`. Earlier files win on duplicate names, and editions can differ. It reports
unread **page numbers** only, never names or text, and some pages do not parse: check the
report. Book text stays in the campaign folder, never in the repo.

With the `player_rolls` preference on, a PC `check` / `opposed` / `push` / `death` without
`--die` only previews what to throw; `--die` takes 1-20, `dragon`, `demon` or the book's words.

`world-kits/dragonbane/ruleset.json` holds the structure only. Skills, `terms`, `creation`,
`layout` and the creation tables come from the user's book through
`lib/dragonbane_tables.py` (`gm-extract.sh tables-*`): the model reads the page text and
fills a draft, and the code validates it strictly before writing anything. The model does
the reading because editions and languages differ; the validator checks shape and
cross-references, **not** that a number matches the book. With `--pdf`, `tables-check` and
`tables-write` also read the book with the draft's `layout` and fail when an ability the
tables name is not found, because a wrong layout word otherwise only drops entries silently.
A too narrow font word instead shortens texts, so a text that stops mid-sentence before a line in
an unread face is reported as `TEXT CUT OFF`. That is a note, not a failure: the parser can lose
lines in boxed lists whatever the layout says.

## Roll-under character creation

`lib/dragonbane_chargen.py` (`gm-chargen.sh`) rolls and calculates; the player chooses, and a
random table is used only with `--roll`. Attributes are rolled once, in sheet order, with one
swap. Numbers come from `ruleset.creation`. The book's tables (kin, professions, gear,
names) are **not in the repo**: they are read from
`world-kits/dragonbane/private/chargen.json`, which git ignores, so a fresh clone
cannot create a character until the tables have been generated or copied over.

A magician's choices are checked against the campaign's `spells.json` (first-level spells
and tricks of the school or general magic); without that file they are free text. The sheet
keeps them in `magic: {known, prepared, tricks}`, apart from `features`
(`lib/dragonbane_magic.py`). `gm-chargen.sh migrate-magic` moves spells that older sheets
list among the abilities.

In play `gm-roll.sh cast|refund|prepare|learn|study` (`lib/dragonbane_casting.py`) checks
known, prepared, school, metal and WP and saves the cost; components, range and targets are
the GM's to judge. Whether gear is metal comes from the sheet's row, else from the private
gear tables (`gm-extract.sh tables-metal` marks them); pieces that neither marks are listed in `metal_unknown`. `"magic_mishaps": true` in `ruleset.json` rolls the
mishap table from `spells.json` on a demon.

## Travel and survival

`gm-time.sh travel|eat|cold|warm|expose|sickness|poison|light|douse|flicker` and
`hunt|catch|fish|gather|cook`
(`lib/dragonbane_survival.py`) keeps marching shifts and loads, food and raw food, cold,
disease, poison and light sources. The book's animal and encounter tables are not in the code:
only their die is rolled.
What stops healing sits on the sheet in `afflictions` and the rests respect it; a new day
asks who ate, and lit sources roll each stretch. Skill names are given on the command line.
`gm-roll.sh aid` is first aid: a bandage per try, a bane without.

## Treasure cards

`gm-extract.sh write-treasure <pdf>` reads a 4 x 4 card sheet into the campaign's
`treasures.json`; `gm-roll.sh treasure` (`lib/dragonbane_treasure.py`) draws from it. A card
worth coins (words in `ruleset.layout.treasure`) is rolled and saved on the sheet; other cards
are shown for the GM to resolve. Drawn cards go back into the deck.

## Ruleset syntax is normalized before the core sees it

A kit may write `"resolution": "dice-pool"` or `{"model": "dice-pool", "target": 4}`;
`WorldKit.resolution()` returns `{model, params}` either way, and `progression` accepts the
same string shorthand. `level` is an accepted alias for `xp-levels` in both
`make_progression` and `spectacle_award`.

Nothing outside `WorldKit` may re-parse `ruleset.json` for these fields. `player_manager`
asks the kit — vitals from `vitals()`, thresholds off the built `progression` object — so a
syntax the kit accepts can never crash a sheet operation, and there is exactly one place a
new shorthand has to be taught.

## Failure modes: two silent, one now audible

The engine prefers degrading to erroring — a half-authored kit should still be playable —
but it means kit bugs surface as *bland play*, not as a stack trace. Both fallbacks that
would silently swap out a world's math now say so.

1. **Unrecognized model name → a warning, then the default.** `make_progression` falls
   through to `MilestoneProgression` and `resolve_check` falls back to `d20-vs-dc`, but
   each prints a one-line `[WARNING]` naming the offending value. A typo in `ruleset.json`
   (`"xp-level"` for `"xp-levels"`) still costs the campaign its XP math, but it no longer
   does it invisibly. The warnings go to **stderr**, never stdout, so `--json` output on
   the tool wrappers stays parseable.
2. **Missing ruleset → generic kit.** `WorldKit.__init__` falls back to `DEFAULT_RULESET`
   — an unnamed world with no attributes, milestone progression, and `hp` as its one
   vital. `vitals()` returns `['hp']` for an under-declared kit too (no `stat_schema`, or
   an empty list), because every world has a body and a kit half-authored into silence
   should not refuse plain damage.
3. **Dangling `rules_doc` → `None`.** `rules_doc_path()` returns `None` when the declared
   file is absent, so a kit copied from a sibling campaign quietly loses its rules prose.
   `overview_seed.py` nulls the dangling pointer at import time rather than repairing it.

To check a live campaign rather than trusting any of this: `bash tools/gm-campaign.sh path`
then read its `ruleset.json`, or run `uv run python lib/world_kit.py info --json`.

## `spectacle_award` is a calculator, not a transaction

`spectacle_award` (`lib/game_core.py`) computes amounts and returns them. It reads no
files and writes none. Persistence, level-up detection, and the DCC follower co-award are
the caller's job — `gm-player.sh award` → `player_manager`. Calling the core function
directly awards nothing.

Its XP is scaled to the gap to the next level rather than being a flat table, so one tier
stays meaningful at level 1 and level 12. The `followers` amount is only applied when the
kit declares a secondary follower currency, which is why the same tier pays differently in
a Dungeon Crawler Carl campaign than in a swords-and-sorcery one.

## Signature-system primitives are calculators, too

`game_core` ships four more world-agnostic building blocks a world's signature
systems are assembled from — every name, threshold, and die comes in as an
argument, none of it is book-specific:

- **`named_track(current, delta, config)`** — a meter with threshold
  consequences (corruption, doom, heat); applies a clamped delta and reports
  which thresholds it newly crossed, up or down. The only one that never rolls.
- **`price_roll(severity, config, rng=None)`** — what a marked action costs the
  actor; rolls, subtracts severity, and reads the cost off a ladder.
- **`reaction_roll(track_value, config, rng=None)`** — an NPC's opening
  disposition, shifted by a track/reputation value onto a tier.
- **`guarded_payoff(config, rng=None)`** — rolled before a marked treasure is
  taken; returns `clean` / `guardian_wakes` / `curse_attaches`.

Like `spectacle_award`, all four **compute and return a plain dict — they read no
files and write none**; persistence is the caller's job. Rolls are seedable via
`rng` for deterministic tests, and reuse the module dice roller when it is
omitted. `uv run python lib/game_core.py` runs their edge-case self-check.

`classify_harm(current_hp, max_hp, amount, lethality)` is the same shape — a pure
classifier returning `{new_hp, outcome}` (`ok`/`dying`/`dead`) under the kit's
`WorldKit.lethality()` model. Default `death-saves` is 5e-faithful (0 HP → dying,
massive overkill → dead); `gritty` makes 0 HP death; `massive_damage_at` lowers the
instant-death bar. The death-save ceremony itself stays in `gm-combat` / the Death
Protocol — the core only says whether a hit is survivable, dying, or fatal.

**The World Kit binds them per world** (as of 2026-08-15). `ruleset.json` may carry
a `systems` list of `{primitive, name, config}` instantiations — a Conan **Menace**
named_track, a **Sorcery's Price** price_roll — read by `WorldKit.systems()`
(malformed entries dropped) and persisted at creation by `book_bible.write_systems`
(`gm-extract.sh write-systems`). `SessionManager.get_full_context` renders them as a
distinct **YOUR WORLD'S SIGNATURE SYSTEMS (executable — ROLL these)** block, separate
from the prose YOUR WORLD'S RULES, so the GM rolls the primitives instead of narrating
by vibes. `/import` and `/new-game` author 1–3 at world creation.

## The kit decides which mechanics Skills are legitimate

`gm-combat`, `gm-levelup`, and `gm-spellcasting` encode D&D 5e — hit dice, spell slots, a
level-20 XP table. None of that exists in `game_core`. Loading them for a non-5e kit
imports rules the world never declared. The routing rule — STEP-0 defers to the
scene-context KIT block — is in [lean core and skill routing](../conventions/lean-core-and-skill-routing.md).
`gm-combat` and `gm-spellcasting` also open with a Dragonbane section for `d20-roll-under`.

## Related

- [Player character](player-character.md) — where progression state is persisted
- [World bible](world-bible.md) — the prose spine a kit is drafted from
- [Authoring a world](../flows/author-a-world.md) — who writes `ruleset.json` for an original world
