#!/usr/bin/env python3
"""
Roll-under checks and pushing for the active campaign (Dragonbane).

game_core does the rules; this module supplies what they need from disk: the
PC's skill values, conditions, armour and abilities, the push_rolls flag, and the
last PC roll (last-roll.json), so a push is judged against what was actually
rolled. A value that is not on the sheet is an error, never a guess. It also
records death rolls and improvement marks on the sheet. Keys and ids are English;
the book's own words come from the campaign's `terms` (terms.py).
"""

import argparse
import contextlib
import io
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

sys.path.insert(0, str(Path(__file__).parent))

from cli_output import emit, emit_error, strip_json_flag, wants_json
from dice import DiceRoller
from dragonbane_chargen import DATA_FILE
from game_core import (ROLL_UNDER_CONDITIONS, ROLL_UNDER_MODEL, carry_load,
                       condition_for, contest_winner, mark_boxes, marked_skills, push_check)
from player_manager import PlayerManager
from terms import ATTRIBUTE_IDS, COIN_IDS, Terms

LAST_ROLL = "last-roll.json"
PARTY_ROLLS = "last-rolls-party.json"   # companion name -> their last roll
MAX_SKILL = 18
MAX_WEAPONS = 3
# Gear table -> the sheet slot it fills; weapons are a list, the others one item.
GEAR_SLOTS = {'weapons': 'weapons', 'armor': 'armor', 'helmets': 'helmet'}


class RollUnder:
    def __init__(self, world_state_dir: str = None, member: str = None,
                 data_file: Path = None):
        """`member` names a party companion whose own sheet is used instead of
        the PC's. Companions get marks and may push like the PC."""
        self.member = member
        self.world_state_dir = world_state_dir
        self.data_file = Path(data_file or DATA_FILE)
        self.players = PlayerManager(world_state_dir)
        self.kit = self.players.world_kit()
        if self.kit.resolution_model() != ROLL_UNDER_MODEL:
            raise ValueError(f"this campaign does not use {ROLL_UNDER_MODEL}")
        self.terms = self.kit.terms()

    def player_rolls(self) -> bool:
        """The campaign's `gm-session.sh dice on` preference."""
        overview = self.players.json_ops.load_json("campaign-overview.json") or {}
        return bool((overview.get("preferences") or {}).get("player_rolls"))

    def _party(self):
        npcs = self.players.json_ops.load_json("npcs.json") or {}
        name = next((n for n in npcs if n.casefold() == self.member.casefold()), None)
        npc = npcs.get(name) or {}
        if not npc.get('is_party_member') or not npc.get('character_sheet'):
            raise ValueError(f"{self.member} is not a party member with a sheet")
        return npcs, name

    def _pc(self) -> Dict[str, Any]:
        if self.member:
            npcs, name = self._party()
            return {**npcs[name]['character_sheet'], 'name': name}
        char = self.players._load_character()
        if not char:
            raise ValueError("no player character in this campaign")
        return char

    def check(self, skill: str = None, attribute: str = None, value: int = None,
              boons: Sequence[str] = (), banes: Sequence[str] = (), npc: bool = False,
              no_push: bool = False, ranged: bool = False,
              faces: Sequence[int] = None, preview: bool = False) -> Dict[str, Any]:
        """Roll a skill check (`skill`) or attribute check (`attribute`).

        For the PC the value comes from the sheet; `value` overrides it. `boons` and
        `banes` are reasons, one die each; the sheet adds its own. `ranged` marks
        a ranged attack with a skill that is not ranged by itself (a thrown knife).
        NPC rolls need `value`, ignore the PC's sheet and are not recorded, so they
        can never be pushed.
        """
        char = None if npc else self._pc()
        if preview:
            return _preview(self._roll(char, skill, attribute, value, boons, banes, ranged, [1]))
        result = self._roll(char, skill, attribute, value, boons, banes, ranged, faces)
        if char:
            result.update(pushable=not no_push, pushed=False)
            self._mark_improvement(result)
            self._record(result)
        return result

    def opposed(self, opponent_value: int, skill: str = None, attribute: str = None,
                value: int = None, boons: Sequence[str] = (), banes: Sequence[str] = (),
                opponent_boons: Sequence[str] = (), opponent_banes: Sequence[str] = (),
                defending: bool = False, open_contest: bool = False,
                ranged: bool = False, faces: Sequence[int] = None,
                preview: bool = False) -> Dict[str, Any]:
        """The PC against an NPC or monster. The PC is the active party unless
        `defending`; an open contest has no active party.

        Only a PC who lost may push, and only as the active party or in an open
        contest.
        """
        if defending and open_contest:
            raise ValueError("an open contest has no defender")
        if preview:
            return _preview(self._roll(self._pc(), skill, attribute, value, boons, banes,
                                       ranged, [1]))
        result = self._roll(self._pc(), skill, attribute, value, boons, banes, ranged, faces)
        opponent = self.kit.resolve(
            opponent_value, advantage=_advantage(opponent_boons, opponent_banes))
        opponent.update(boons=list(opponent_boons), banes=list(opponent_banes))
        result.update(opponent=opponent, defending=defending,
                      open_contest=open_contest, pushed=False)
        self._judge(result)
        result['pushable'] = result['lost_contest'] and not defending
        self._mark_improvement(result)
        self._record(result)
        return result

    def push(self, name: str, condition: str, faces: Sequence[int] = None,
             preview: bool = False) -> Dict[str, Any]:
        """Push the last roll of the PC or a companion and persist the chosen
        condition. In an opposed roll only they reroll; the opponent's die stands.
        NPCs and monsters never push."""
        if not self.kit.push_rolls():
            raise ValueError('pushing is off - set "push_rolls": true in ruleset.json')
        companion = self.companion(name)
        if companion and not self.member:
            return RollUnder(self.world_state_dir, companion, self.data_file).push(
                name, condition, faces, preview)
        char = self._pc()
        pc_name = char.get('name') or ''
        if (name or '').casefold() != pc_name.casefold():
            raise ValueError(f"only the player character ({pc_name}) or a companion "
                             f"can push a roll")
        previous = self._last_roll()
        if not previous or previous.get('character') != char.get('name'):
            raise ValueError(f"no roll by {pc_name} to push")

        # A preview runs every refusal, so nobody rolls for a push that is denied.
        chosen = self.terms.condition_id(condition)
        if chosen is None:
            raise ValueError(f"unknown condition '{condition}' - choose one of: "
                             f"{', '.join(self.terms.condition_names())}")
        result = push_check(previous, chosen, self.terms.condition_ids(char.get('conditions')),
                            [1] if preview else faces)
        if not preview:
            result['condition'] = self.terms.condition(result['condition'])
        if preview:
            result.update(label=previous.get('label'), boons=previous.get('boons'),
                          banes=previous.get('banes'))
            return _preview(result)
        result.update(character=pc_name, pushable=False,
                      **{k: previous.get(k) for k in ('label', 'skill', 'boons', 'banes')})
        if 'opponent' in previous:
            result.update({k: previous[k] for k in ('opponent', 'defending', 'open_contest')})
            self._judge(result)

        # Same code path as gm-condition.sh; its chatter would corrupt --json.
        with contextlib.redirect_stdout(io.StringIO()):
            if self.member:
                from npc_manager import NPCManager
                saved = {'success': NPCManager(self.world_state_dir).update_npc_condition(
                    pc_name, 'add', result['condition'])}
            else:
                saved = self.players.modify_condition(pc_name, 'add', result['condition'])
        if not saved.get('success'):
            raise ValueError(f"could not save the condition {result['condition']}")
        self._mark_improvement(result)
        self._record(result)
        return result

    def companion(self, name: str) -> Optional[str]:
        """The party member of that name who has a sheet, if it is one."""
        npcs = self.players.json_ops.load_json("npcs.json") or {}
        return next((n for n, npc in npcs.items()
                     if n.casefold() == (name or '').casefold()
                     and npc.get('is_party_member') and npc.get('character_sheet')), None)

    def death_roll(self, faces: Sequence[int] = None,
                   preview: bool = False) -> Dict[str, Any]:
        """One death roll (CON) for a PC or companion at 0 HP, counted on the sheet.

        A dragon counts as two successes, a demon as two failures. Three successes
        restore D6 HP and clear the count. Three failures are reported as `dead`:
        a companion is then marked dead and leaves the party, while the PC's death
        is the Death Protocol's job to persist.
        """
        char = self._pc()
        if char.get('status') == 'dead' or (char.get('hp') or {}).get('current') != 0:
            raise ValueError("death rolls are only for a living character at 0 HP")
        tally = char.get('death_rolls') or {}
        successes = tally.get('successes', 0)
        failures = tally.get('failures', 0)
        if failures >= 3:
            raise ValueError("three death rolls have already failed")

        if preview:
            return _preview(self._roll(char, None, 'CON', None, (), (), False, [1]))
        result = self._roll(char, None, 'CON', None, (), (), False, faces)
        step = 2 if result['critical'] else 1
        if result['success']:
            successes += step
        else:
            failures += step
        result.update(pushable=False, pushed=False, death_roll=True,
                      dead=failures >= 3, recovered=0)
        result['tally'] = {'successes': min(successes, 3), 'failures': min(failures, 3)}

        survived = successes >= 3
        if survived:
            result['recovered'] = DiceRoller().roll('1d6')['total']
        self._update_sheet(
            death_rolls={'successes': 0, 'failures': 0} if survived else result['tally'])
        if self.member:
            if survived:
                hp = char['hp']
                self._update_sheet(hp={**hp, 'current': min(hp['max'], result['recovered'])})
            elif result['dead']:
                self.dead()
            return result
        if survived:
            with contextlib.redirect_stdout(io.StringIO()):
                healed = self.players.modify_hp(char.get('name'), result['recovered'])
            if not healed.get('success'):
                raise ValueError("could not restore HP")
        self._record(result)
        return result

    # --- the sheet between rolls ---
    def coin(self, kind: str, amount: int) -> Dict[str, Any]:
        """Add or spend gold, silver or copper. No exchange between them."""
        key = self.terms.coin_id(kind)
        if key is None:
            names = ', '.join(self.terms.coin(i) for i in COIN_IDS)
            raise ValueError(f"unknown coin '{kind}' - choose one of: {names}")
        total = (self._pc().get(key) or 0) + amount
        if total < 0:
            raise ValueError(f"not enough {kind}: only {total - amount}")
        self._update_sheet(**{key: total})
        return {'character': self._pc().get('name'), 'coin': self.terms.coin(key), 'now': total}

    def willpower(self, amount: int) -> Dict[str, Any]:
        """Spend (negative) or restore WP, within 0 and the maximum."""
        char = self._pc()
        wp = char.get('wp') or {}
        if 'current' not in wp or 'max' not in wp:
            raise ValueError("the sheet has no WP")
        if wp['current'] + amount < 0:
            raise ValueError(f"not enough WP: only {wp['current']}")
        current = min(wp['max'], wp['current'] + amount)
        self._update_sheet(wp={**wp, 'current': current})
        return {'character': char.get('name'), 'wp': current, 'max': wp['max']}

    def memento(self, text: str = None) -> Dict[str, Any]:
        """Set the memento, or remove it (no text)."""
        self._update_sheet(memento=text)
        return {'character': self._pc().get('name'), 'memento': text}

    # --- worn and wielded gear ---
    def equip(self, item: str) -> Dict[str, Any]:
        """Take a weapon in hand, or put on armour or a helmet.

        The stats come from the gear tables, or from `stowed` for a piece that
        differed from them when it was put away. A packed line of that name is
        used up; otherwise the item is new to the sheet. Armour and helmet being
        replaced go to the pack. A fourth weapon is refused.
        """
        char = self._pc()
        packed = list(char.get('equipment') or [])
        stowed = dict(char.get('stowed') or {})
        wanted = item.strip().casefold()
        # Stored stats count only while the piece is still in the pack.
        kept_name = next((k for k in stowed if k.casefold() == wanted and
                          wanted in (str(x).casefold() for x in packed)), None)
        if kept_name:
            kept = stowed.pop(kept_name)
            slot, name, row = kept['slot'], kept_name, kept['row']
        else:
            slot, name, row = self._gear(item)
        line = next((x for x in packed
                     if str(x).casefold() in (wanted, name.casefold())), None)
        if line is not None:
            packed.remove(line)
        replaced = None
        if slot == 'weapons':
            held = list(char.get('weapons') or [])
            if len(held) >= MAX_WEAPONS:
                raise ValueError(f"{self.terms.ui('too_many_weapons')}: unequip one of "
                                 f"{', '.join(w['name'] for w in held)} first")
            worn = held + [{**row, 'name': name}]
        else:
            worn = {**row, 'name': name}
            old = char.get(slot)
            if old:
                replaced = old.get('name') or self.terms.ui(slot)
                packed.append(replaced)
                self._stow(stowed, slot, replaced, old)
        self._update_sheet(**{slot: worn, 'equipment': packed, 'stowed': stowed})
        return self._gear_report(equipped=name, from_pack=line is not None,
                                 packed=replaced)

    def unequip(self, item: str, drop: bool = False) -> Dict[str, Any]:
        """Put a wielded or worn item in the pack, or with `drop` take it off the
        sheet (broken, lost, sold, given away)."""
        char = self._pc()
        wanted = item.strip().casefold()
        held = list(char.get('weapons') or [])
        index = next((i for i, w in enumerate(held)
                      if str(w.get('name')).casefold() == wanted), None)
        if index is not None:
            slot, old = 'weapons', held.pop(index)
            worn = held
        else:
            slot = next((s for s in ('armor', 'helmet') if char.get(s) and wanted in
                         (str(char[s].get('name')).casefold(), s,
                          self.terms.ui(s).casefold())), None)
            if slot is None:
                raise ValueError(f"'{item}' is neither wielded nor worn")
            old, worn = char[slot], None
        name = old.get('name') or self.terms.ui(slot)
        packed = list(char.get('equipment') or [])
        stowed = dict(char.get('stowed') or {})
        if not drop:
            packed.append(name)
            self._stow(stowed, slot, name, old)
        self._update_sheet(**{slot: worn, 'equipment': packed, 'stowed': stowed})
        return self._gear_report(**({'dropped': name} if drop else {'packed': name}))

    def _bandage(self, char: Dict[str, Any]):
        """(equipment, index, count) of the healer's bandage line, or None."""
        word = self.terms.item('bandage').casefold()
        packed = list(char.get('equipment') or [])
        for index, line in enumerate(packed):
            text = str(line).casefold()
            if word in text:
                count = re.search(r"\d+", text)
                return packed, index, int(count.group()) if count else 1
        return None

    def first_aid(self, patient: str, skill: str, boons: Sequence[str] = (),
                  banes: Sequence[str] = (), faces: Sequence[int] = None,
                  preview: bool = False) -> Dict[str, Any]:
        """Healing roll on someone at 0 HP. Each try uses a bandage; without one it
        has a bane. Success gives D6 HP and ends the death rolls."""
        healer = self._pc()
        companion = self.companion(patient)
        target = RollUnder(self.world_state_dir, companion, self.data_file) if companion \
            else RollUnder(self.world_state_dir, None, self.data_file)
        sheet = target._pc()
        if str(sheet.get('name')).casefold() != patient.casefold():
            raise ValueError(f"{patient} is neither the player character nor a companion")
        if sheet.get('status') == 'dead' or (sheet.get('hp') or {}).get('current') != 0:
            raise ValueError("first aid is for a living character at 0 HP")
        found = self._bandage(healer)
        banes = list(banes) + ([] if found else [self.terms.ui('no_bandage')])
        if preview:
            return self.check(skill, boons=boons, banes=banes, preview=True)
        result = self.check(skill, boons=boons, banes=banes, faces=faces)
        if found:
            packed, index, count = found
            line = str(packed[index])
            if count > 1:
                packed[index] = line.replace(str(count), str(count - 1), 1)
            else:
                del packed[index]
            self._update_sheet(equipment=packed)
        result['bandages_left'] = found[2] - 1 if found else 0
        result['patient'] = sheet.get('name')
        if result['success']:
            hp = sheet['hp']
            healed = min(hp['max'], DiceRoller().roll('1d6')['total'])
            target._update_sheet(hp={**hp, 'current': healed},
                                 death_rolls={'successes': 0, 'failures': 0},
                                 **({'status': 'alive'} if sheet.get('status') == 'dying' else {}))
            result['healed'] = healed
        return result

    def hold(self, items: List[str]) -> Dict[str, Any]:
        """Which wielded weapons are in the hands right now; none empties them.
        A two-handed weapon is held alone, otherwise at most two."""
        char = self._pc()
        wielded = char.get('weapons') or []
        held = []
        for item in items:
            weapon = next((w for w in wielded
                           if str(w.get('name')).casefold() == item.strip().casefold()), None)
            if weapon is None:
                raise ValueError(f"'{item}' is not among the weapons at hand - equip it first")
            held.append(weapon)
        two_handed = any(str(w.get('grip')).casefold() == '2h' for w in held)
        if len(held) > (1 if two_handed else 2):
            raise ValueError("two hands: one two-handed weapon, or at most two others")
        names = [w['name'] for w in held]
        self._update_sheet(holding=names)
        return {'character': char.get('name'), 'holding': ', '.join(names)}

    def focus(self, name: str = None) -> Dict[str, Any]:
        """Whose sheet the status line shows: a companion, or (no name) the PC."""
        who = None
        if name and name.casefold() != str(self._pc().get('name')).casefold():
            who = self.companion(name)
            if who is None:
                raise ValueError(f"{name} is neither the player character nor a companion")
        overview = self.players.json_ops.load_json("campaign-overview.json") or {}
        preferences = {**(overview.get("preferences") or {}), "status_focus": who}
        if not self.players.json_ops.save_json("campaign-overview.json",
                                               {**overview, "preferences": preferences}):
            raise ValueError("could not save campaign-overview.json")
        return {'status_line': who or self._pc().get('name')}

    def _tables(self) -> Dict[str, Any]:
        if not self.data_file.is_file():
            raise ValueError(f"the gear tables are missing: {self.data_file}")
        return json.loads(self.data_file.read_text(encoding="utf-8"))

    def _gear(self, item: str):
        """(sheet slot, name, stats) for an item by its own name or a listed alias."""
        data = self._tables()
        known = _lookup(data.get('aliases') or {}, item.strip()) or item.strip()
        for table, slot in GEAR_SLOTS.items():
            for name, row in (data.get(table) or {}).items():
                # The sheet writes the row's own name, which may be shorter than the key.
                if known.casefold() in (name.casefold(), str(row.get('name') or name).casefold()):
                    return slot, row.get('name') or name, row
        raise ValueError(f"'{item}' is not a weapon, armour or helmet in the gear tables")

    def _stow(self, stowed: Dict[str, Any], slot: str, name: str,
              row: Dict[str, Any]) -> None:
        """Remember the stats of a packed piece the tables cannot give back."""
        try:
            table_row = self._gear(name)[2]
        except ValueError:
            table_row = None
        bare = {k: v for k, v in row.items() if k != 'name'}
        if table_row is None or bare != {k: v for k, v in table_row.items() if k != 'name'}:
            stowed[name] = {'slot': slot, 'row': dict(row)}

    def _gear_report(self, **changes) -> Dict[str, Any]:
        char = self._pc()
        load = carry_load(char, self.terms.item('backpack'), self.terms.item('ration'))
        report = {'character': char.get('name'),
                  **{k: v for k, v in changes.items() if v is not None},
                  'weapons': ', '.join(w['name'] for w in char.get('weapons') or []) or None,
                  'armor': (char.get('armor') or {}).get('name'),
                  'helmet': (char.get('helmet') or {}).get('name'),
                  'load': f"{load['used']}/{load['capacity']}"}
        if load['overloaded']:
            report['warning'] = self.terms.ui('overloaded')
        return report

    def dead(self) -> Dict[str, Any]:
        """A companion dies and leaves the party. The sheet is kept."""
        if not self.member:
            raise ValueError("for the player character use gm-player.sh kill")
        npcs, name = self._party()
        npcs[name]['character_sheet']['status'] = 'dead'
        npcs[name].update(status='dead', is_party_member=False)
        if not self.players.json_ops.save_json("npcs.json", npcs):
            raise ValueError("could not save the character sheet")
        return {'character': name, 'status': 'dead'}

    def hidden(self, value: int, advantage: int = 0) -> str:
        """A secret roll for an NPC, trap or intention. The die is not shown: the
        code is a random digit and A dragon, B success, C failure, D demon."""
        boons = ['reason'] * max(advantage, 0)
        banes = ['reason'] * max(-advantage, 0)
        result = self.kit.resolve(value, advantage=_advantage(boons, banes))
        letter = {'hit': 'A', 'miss': 'D'}.get(result['critical']) or (
            'B' if result['success'] else 'C')
        return f"{DiceRoller().roll('1d10')['total'] - 1}{letter}"

    # --- advancement ---
    def mark(self, skill: str) -> Dict[str, Any]:
        """Put an improvement mark on an unmarked skill (end-of-session questions)."""
        char = self._pc()
        name, _, _ = _skill_entry(char, skill)
        marks = marked_skills(char)
        if name.casefold() in [m.casefold() for m in marks]:
            raise ValueError(f"{name} already has a mark")
        self._update_sheet(improvement_marks=mark_boxes(char, marks + [name]))
        return {'improvement_marks': marks + [name]}

    def session_end(self) -> Dict[str, Any]:
        """What the end-of-session questions need: the questions, the marks so
        far, and every skill that can still take one, with its value."""
        char = self._pc()
        marks = marked_skills(char)
        taken = {m.casefold() for m in marks}
        values = dict(char.get('skills') or {})
        values.update({n: e.get('value') for n, e in (char.get('secondary_skills') or {}).items()})
        return {'character': char.get('name'), 'questions': self.terms.session_questions(),
                'weakness': char.get('weakness'), 'marked': marks,
                'available': {n: v for n, v in values.items() if n.casefold() not in taken}}

    def improve(self, reported: Dict[str, int] = None) -> Dict[str, Any]:
        """End of session: a T20 per mark, higher than the value raises it one step
        (never past 18). All marks are then erased."""
        char = self._pc()
        marks = marked_skills(char)
        if not marks:
            raise ValueError("there are no improvement marks")
        reported = {k.casefold(): v for k, v in (reported or {}).items()}
        if reported and set(reported) != {m.casefold() for m in marks}:
            raise ValueError(f"give one result for each mark: {', '.join(marks)}")
        results = [self._improvement_roll(char, skill, reported.get(skill.casefold()))
                   for skill in marks]
        raised = {r['skill'].casefold() for r in results if r['raised']}
        # Experience has raised these, so a teacher may help with them again.
        taught = [t for t in char.get('taught') or [] if t.casefold() not in raised]
        self._update_sheet(skills=char.get('skills') or {},
                           secondary_skills=char.get('secondary_skills') or {},
                           improvement_marks=mark_boxes(char, []), taught=taught)
        return {'improvements': results}

    def teacher(self, skill: str, teacher_value: int) -> Dict[str, Any]:
        """A shift of training: one immediate improvement roll. The teacher needs
        a value of 15+ and more than the pupil. After a raise, experience must raise the
        skill before a teacher can again."""
        char = self._pc()
        name, entry, key = _skill_entry(char, skill)
        if teacher_value < 15 or teacher_value <= entry[key]:
            raise ValueError("a teacher needs a value of 15 or more, and more than the pupil")
        taught = char.get('taught') or []
        if name.casefold() in [t.casefold() for t in taught]:
            raise ValueError(f"{name} must be raised by experience before a teacher helps again")
        result = self._improvement_roll(char, name)
        self._update_sheet(skills=char.get('skills') or {},
                           secondary_skills=char.get('secondary_skills') or {},
                           taught=taught + [name] if result['raised'] else taught)
        return {'improvements': [result]}

    def weakness(self, text: str = None) -> Dict[str, Any]:
        """Set the weakness, or strike it (no text) once it is overcome."""
        self._update_sheet(weakness=text)
        return {'weakness': text}

    def _improvement_roll(self, char: Dict[str, Any], skill: str,
                          reported: int = None) -> Dict[str, Any]:
        """Roll for one skill and raise it in `char` (the caller saves)."""
        name, entry, key = _skill_entry(char, skill)
        before = entry[key]
        die = DiceRoller().roll('1d20')['total'] if reported is None else reported
        raised = die > before and before < MAX_SKILL
        if raised:
            entry[key] = before + 1
        return {'skill': name, 'die': die, 'from': before, 'to': entry[key],
                'raised': raised, 'heroic_ability': raised and entry[key] == MAX_SKILL}

    def _update_sheet(self, **fields) -> None:
        if self.member:
            npcs, name = self._party()
            npcs[name]['character_sheet'].update(fields)
            if not self.players.json_ops.save_json("npcs.json", npcs):
                raise ValueError("could not save the character sheet")
            return
        char = self._pc()
        char.update(fields)
        if not self.players._save_character(char.get('name'), char):
            raise ValueError("could not save the character sheet")

    def _mark_improvement(self, result: Dict[str, Any]) -> None:
        """A dragon or demon on a skill puts an improvement mark on it."""
        skill = result.get('skill')
        if not skill or not result['critical']:
            return
        char = self._pc()
        marks = marked_skills(char)
        if skill.casefold() not in [m.casefold() for m in marks]:
            name = _skill_entry(char, skill)[0]
            self._update_sheet(improvement_marks=mark_boxes(char, marks + [name]))
            result['improvement_mark'] = skill

    def _roll(self, char: Optional[Dict[str, Any]], skill: Optional[str],
              attribute: Optional[str], value: Optional[int], boons: Sequence[str],
              banes: Sequence[str], ranged: bool,
              faces: Sequence[int] = None) -> Dict[str, Any]:
        """One side's roll. `char` is the PC sheet, or None for an NPC."""
        if bool(skill) == bool(attribute):
            raise ValueError("name either a skill or an attribute")
        if attribute:
            found = self.terms.attribute_id(attribute)
            if found is None:
                names = ', '.join(self.terms.attribute(i) for i in ATTRIBUTE_IDS)
                raise ValueError(f"unknown attribute '{attribute}' - choose one of: {names}")
            attribute, label = found, self.terms.attribute(found)
        else:
            label = skill
        boons, banes = list(boons), list(banes)
        # The condition's bane is added by the core, so it is not passed along.
        advantage = _advantage(boons, banes)
        if char is None:
            if value is None:
                raise ValueError("an NPC or monster roll needs --value")
        else:
            if skill:
                attribute, section = self._skill_source(char, skill)
            if value is None:
                if not skill:
                    value = _sheet_value(char, 'stats', attribute)
                elif section == 'secondary_skills':
                    entry = _lookup(char['secondary_skills'], skill)
                    value = _sheet_value({**char, 'one': {skill: entry.get('value')}}, 'one', skill)
                else:
                    value = _sheet_value(char, 'skills', skill)
            extra_boons, extra_banes = self._sheet_modifiers(char, skill, ranged)
            advantage += _advantage(extra_boons, extra_banes)
            boons += extra_boons
            banes += extra_banes
        conditions = self.terms.condition_ids(char.get('conditions')) if char else None
        result = self.kit.resolve(value, advantage=advantage, attribute=attribute,
                                  conditions=conditions, faces=faces)
        held = condition_for(attribute, conditions)
        result.update(label=label, skill=skill, boons=boons,
                      banes=([self.terms.condition(held)] if held else []) + banes)
        if char:
            result['character'] = char.get('name')
        return result

    def _skill_source(self, char: Dict[str, Any], skill: str):
        """(attribute, sheet section): ruleset.json first, then the sheet's own
        secondary skills."""
        attribute = self.kit.skill_attribute(skill)
        section = 'skills'
        if attribute is None:
            entry = _lookup(char.get('secondary_skills') or {}, skill)
            if isinstance(entry, dict):
                attribute, section = entry.get('attribute'), 'secondary_skills'
        attribute = self.terms.attribute_id(attribute)
        if attribute is None:
            raise ValueError(f"neither ruleset.json nor the sheet says which attribute "
                             f"the skill '{skill}' is based on")
        return attribute, section

    def _sheet_modifiers(self, char: Dict[str, Any], skill: Optional[str], ranged: bool):
        """(boons, banes) with reasons from armour, helmet and abilities. They
        apply to skill rolls only, not to rolls straight against an attribute."""
        boons: List[str] = []
        banes: List[str] = []
        if not skill:
            return boons, banes
        wanted = skill.casefold()
        ranged = ranged or self.kit.is_ranged_skill(skill)
        for key in ('armor', 'helmet'):
            worn = char.get(key) or {}
            listed = [str(x).casefold() for x in worn.get('bane_on') or []]
            if wanted in listed or (ranged and 'ranged_attacks' in listed):
                banes.append(f"{self.terms.ui(key)} "
                             f"({worn.get('name') or self.terms.ui('unnamed')})")
        abilities = [str(a).casefold() for a in char.get('features') or []]
        for effect in self.kit.ability_effects():
            if effect['skill'].casefold() == wanted and effect['ability'].casefold() in abilities:
                (boons if effect['effect'] == 'boon' else banes).append(effect['ability'])
        return boons, banes

    @staticmethod
    def _judge(result: Dict[str, Any]) -> None:
        """Set `winner` ('pc' / 'opponent' / 'tie') and `lost_contest`."""
        opponent = result['opponent']
        if result['defending']:
            a, b, names = opponent, result, ('opponent', 'pc')
        else:
            a, b, names = result, opponent, ('pc', 'opponent')
        side = contest_winner(a, b, result['open_contest'])
        result['winner'] = 'tie' if side == 'tie' else names['ab'.index(side)]
        result['lost_contest'] = result['winner'] == 'opponent'

    def _last_roll(self) -> Optional[Dict[str, Any]]:
        if self.member:
            rolls = self.players.json_ops.load_json(PARTY_ROLLS) or {}
            return rolls.get(self._party()[1])
        return self.players.json_ops.load_json(LAST_ROLL)

    def _record(self, result: Dict[str, Any]) -> None:
        name, data = LAST_ROLL, result
        if self.member:
            name = PARTY_ROLLS
            data = {**(self.players.json_ops.load_json(PARTY_ROLLS) or {}),
                    self._party()[1]: result}
        if not self.players.json_ops.save_json(name, data):
            raise ValueError(f"could not save {name}")


def parse_die(text: str, terms: Terms = None) -> int:
    """A d20 result as the player says it: 1-20, or the word for a dragon or demon."""
    terms = terms or Terms()
    words = {'dragon': 1, 'demon': 20, terms.dice('dragon').casefold(): 1,
             terms.dice('demon').casefold(): 20}
    word = text.strip().casefold()
    if word in words:
        return words[word]
    if word.isdigit() and 1 <= int(word) <= 20:
        return int(word)
    raise ValueError(f"'{text}' is not a d20 result (1-20, {terms.dice('dragon')} "
                     f"or {terms.dice('demon')})")


def _preview(result: Dict[str, Any]) -> Dict[str, Any]:
    """What the player must roll, without any outcome."""
    net = result['advantage']
    return {'preview': True, 'label': result['label'], 'value': result['modifier'],
            'boons': result.get('boons') or [], 'banes': result.get('banes') or [],
            'advantage': net, 'dice': abs(net) + 1}


def describe_preview(preview: Dict[str, Any], terms: Terms) -> str:
    lines = ["🎲 " + terms.ui('roll_yourself', label=preview['label'], value=preview['value'])]
    for word, key in (('boon', 'boons'), ('bane', 'banes')):
        if preview[key]:
            lines.append(f"   {terms.ui(word)}: {'; '.join(preview[key])}")
    net, dice = preview['advantage'], preview['dice']
    if net:
        lines.append("   → " + terms.ui('preview_boon' if net > 0 else 'preview_bane', dice=dice))
    else:
        lines.append("   → " + terms.ui('preview_plain'))
    lines.append("   " + terms.ui('preview_reply'))
    return "\n".join(lines)


def _advantage(boons: Sequence[str], banes: Sequence[str]) -> list:
    return ['advantage'] * len(boons) + ['disadvantage'] * len(banes)


def _lookup(mapping: Dict[str, Any], name: str) -> Any:
    wanted = name.casefold()
    return next((v for k, v in mapping.items() if k.casefold() == wanted), None)


def _sheet_value(char: Dict[str, Any], section: str, name: str) -> int:
    """The value of `name` under one section of the sheet."""
    value = _lookup(char.get(section) or {}, name)
    if type(value) is not int:
        where = 'secondary_skills' if section == 'one' else section
        raise ValueError(f"'{name}' has no value under '{where}' on "
                         f"{char.get('name')}'s sheet")
    return value


def _skill_entry(char: Dict[str, Any], skill: str):
    """(name, dict, key) addressing a skill's value on the sheet."""
    wanted = skill.casefold()
    for name, value in (char.get('skills') or {}).items():
        if name.casefold() == wanted and type(value) is int:
            return name, char['skills'], name
    for name, value in (char.get('secondary_skills') or {}).items():
        if name.casefold() == wanted and type(value.get('value')) is int:
            return name, value, 'value'
    raise ValueError(f"'{skill}' has no value on {char.get('name')}'s sheet")


def describe_advancement(result: Dict[str, Any], terms: Terms = None) -> str:
    terms = terms or Terms()
    if 'weakness' in result:
        return f"{terms.ui('weakness')}: {result['weakness'] or terms.ui('struck')}"
    if 'improvement_marks' in result:
        return f"{terms.ui('marks')}: {', '.join(result['improvement_marks'])}"
    lines = []
    for r in result['improvements']:
        outcome = (f"▲ {r['from']} → {r['to']}" if r['raised']
                   else f"{terms.ui('unchanged')} {r['from']}")
        lines.append("🎲 " + terms.ui('improvement', skill=r['skill'], die=r['die'],
                                      value=r['from'], outcome=outcome))
        if r['heroic_ability']:
            lines.append("★ " + terms.ui('heroic', skill=r['skill']))
    return "\n".join(lines)


def _outcome(result: Dict[str, Any], terms: Terms) -> str:
    word = ('dragon' if result['critical'] == 'hit' else
            'demon' if result['critical'] == 'miss' else
            'success' if result['success'] else 'failure')
    return f"{'✓' if result['success'] else '✗'} {terms.ui(word)}"


def _block(title: str, result: Dict[str, Any], terms: Terms) -> List[str]:
    """Value, every boon and bane with its reason, the dice, and the outcome."""
    lines = [f"🎲 {title} · {terms.ui('value')} {result['modifier']}"]
    for word, key in (('boon', 'boons'), ('bane', 'banes')):
        if result.get(key):
            lines.append(f"   {terms.ui(word)}: {'; '.join(result[key])}")
    net = result['advantage']
    summary = (terms.ui('net_boon' if net > 0 else 'net_bane', n=abs(net)) if net else
               terms.ui('net_even') if result.get('boons') else "")
    d20 = f"{terms.dice('letter')}20"
    dice = (f"{d20}: {result['rolls']} → {result['die']}" if len(result['rolls']) > 1
            else f"{d20}: {result['die']}")
    lines.append("   " + " · ".join(x for x in (summary, dice) if x))
    lines.append(f"   {_outcome(result, terms)}")
    return lines


def describe(result: Dict[str, Any], terms: Terms = None) -> str:
    terms = terms or Terms()
    if result.get('preview'):
        return describe_preview(result, terms)
    label = result['label']
    shown = terms.attribute(result['attribute']) if result['attribute'] else None
    title = label if label == shown or not shown else f"{label} ({shown})"
    if result.get('death_roll'):
        title = f"{terms.ui('death_roll')} ({label})"
    lines = _block(title, result, terms)
    if 'opponent' in result:
        lines += _block(terms.ui('opponent'), result['opponent'], terms)
        lines.append("⚔ " + terms.ui({'pc': 'pc_wins', 'opponent': 'opponent_wins',
                                      'tie': 'tie'}[result['winner']]))
    if result.get('death_roll'):
        lines.append(terms.ui('tally', **result['tally']))
        if result['dead']:
            lines.append("💀 " + terms.ui('dies'))
        elif result['recovered']:
            lines.append(terms.ui('survives', n=result['recovered']))
    if result.get('condition'):
        lines.append(f"CONDITION_ADDED {result['character']}: {result['condition']}")
    if result.get('improvement_mark'):
        lines.append(f"{terms.ui('marks')}: {result['improvement_mark']}")
    return "\n".join(lines)


def _add_roll_args(parser: argparse.ArgumentParser) -> None:
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument('--skill', help='Skill name, looked up on the sheet')
    what.add_argument('--attribute', help=', '.join(ATTRIBUTE_IDS))
    parser.add_argument('--value', type=int,
                        help='NPC/monster value, or an explicit override for the PC')
    parser.add_argument('--boon', action='append', default=[], metavar='REASON',
                        help='One boon, with its reason (repeatable)')
    parser.add_argument('--bane', action='append', default=[], metavar='REASON',
                        help='One bane, with its reason (repeatable); the sheet adds its own')
    parser.add_argument('--ranged', action='store_true',
                        help='Ranged attack with a skill that is not ranged itself (thrown)')


def main():
    json_mode = wants_json()
    parser = argparse.ArgumentParser(description="Roll-under checks (Dragonbane)")
    sub = parser.add_subparsers(dest='action', required=True)

    check = sub.add_parser('check', help='Skill or attribute check')
    _add_roll_args(check)
    check.add_argument('--npc', action='store_true', help='NPC or monster roll')
    check.add_argument('--no-push', action='store_true', help='Roll that may not be pushed')

    opposed = sub.add_parser('opposed', help='PC against an NPC or monster')
    _add_roll_args(opposed)
    opposed.add_argument('--vs-value', type=int, required=True, help="Opponent's value")
    opposed.add_argument('--vs-boon', action='append', default=[], metavar='REASON')
    opposed.add_argument('--vs-bane', action='append', default=[], metavar='REASON')
    role = opposed.add_mutually_exclusive_group()
    role.add_argument('--defending', action='store_true',
                      help='The opponent is the active party')
    role.add_argument('--open', action='store_true', help='No active party')

    push = sub.add_parser('push', help='Push the last failed roll')
    push.add_argument('--name', required=True, help='The player character or a companion')
    push.add_argument('--condition', required=True, help=', '.join(ROLL_UNDER_CONDITIONS))

    sub.add_parser('death', help='Death roll for a character at 0 HP')
    sub.add_parser('mark', help='Add an improvement mark').add_argument('skill')
    sub.add_parser('improve', help='End of session: roll every mark')
    sub.add_parser('session-end', help='Questions and skills that can be marked')
    teacher = sub.add_parser('teacher', help='A shift of training')
    teacher.add_argument('skill')
    teacher.add_argument('--teacher-value', type=int, required=True)
    weakness = sub.add_parser('weakness', help='Set or strike the weakness')
    weakness.add_argument('text', nargs='?')
    coin = sub.add_parser('coin', help='Add or spend coins')
    coin.add_argument('kind', help="gold, silver, copper or the campaign's own word")
    coin.add_argument('amount', type=int)
    sub.add_parser('wp', help='Spend or restore WP').add_argument('amount', type=int)
    sub.add_parser('memento', help='Set or remove the memento').add_argument('text', nargs='?')
    sub.add_parser('dead', help='A companion dies')
    sub.add_parser('equip', help='Wield a weapon, wear armour or a helmet').add_argument('item')
    unequip = sub.add_parser('unequip', help='Put a wielded or worn item in the pack')
    unequip.add_argument('item')
    unequip.add_argument('--drop', action='store_true', help='Gone: broken, lost or sold')
    aid = sub.add_parser('aid', help='First aid on someone at 0 HP')
    aid.add_argument('patient')
    aid.add_argument('--skill', required=True, help="The book's healing skill")
    aid.add_argument('--boon', action='append', default=[], metavar='REASON')
    aid.add_argument('--bane', action='append', default=[], metavar='REASON')
    sub.add_parser('hold', help='Weapons in the hands now').add_argument('items', nargs='*')
    sub.add_parser('focus', help='Whose sheet the status line shows').add_argument('name', nargs='?')
    hidden = sub.add_parser('secret', help='Secret roll, coded output')
    hidden.add_argument('value', type=int)
    hidden.add_argument('advantage', type=int, nargs='?', default=0,
                        help='1 boon, -1 bane')

    for command in (check, opposed, push, aid, sub.choices['death']):
        command.add_argument('--die', action='append', default=[], metavar='RESULT',
                             help="A die the player rolled: 1-20, dragon, demon")
        command.add_argument('--preview', action='store_true',
                             help='Say what to roll, without rolling')
    sub.choices['improve'].add_argument('--die', action='append', default=[],
                                        metavar='SKILL=RESULT')

    for name in ('check', 'opposed', 'death', 'mark', 'improve', 'session-end', 'teacher',
                 'weakness', 'coin', 'wp', 'memento', 'dead', 'equip', 'unequip', 'hold', 'aid'):
        sub.choices[name].add_argument('--member', help='A party companion, not the PC')

    args = parser.parse_args(strip_json_flag(sys.argv[1:]))
    try:
        member = getattr(args, 'member', None)
        if member and getattr(args, 'npc', False):
            raise ValueError("use --member or --npc, not both")
        rolls = RollUnder(member=member)
        if args.action == 'push' and rolls.companion(args.name):
            member = rolls.companion(args.name)
            rolls = RollUnder(member=member)
        if args.action == 'secret':
            code = rolls.hidden(args.value, args.advantage)
            emit({'code': code}, code, json_mode)
            return
        if args.action in ('equip', 'unequip'):
            result = (rolls.equip(args.item) if args.action == 'equip' else
                      rolls.unequip(args.item, args.drop))
            emit(result, " · ".join(f"{k}: {v or '—'}" for k, v in result.items()), json_mode)
            return
        if args.action in ('hold', 'focus'):
            result = rolls.hold(args.items) if args.action == 'hold' else rolls.focus(args.name)
            emit(result, " · ".join(f"{k}: {v or '—'}" for k, v in result.items()), json_mode)
            return
        if args.action in ('coin', 'wp', 'memento', 'dead'):
            result = (rolls.coin(args.kind, args.amount) if args.action == 'coin' else
                      rolls.willpower(args.amount) if args.action == 'wp' else
                      rolls.memento(args.text) if args.action == 'memento' else rolls.dead())
            emit(result, " · ".join(f"{k}: {v}" for k, v in result.items()), json_mode)
            return
        faces, preview, reported = None, False, {}
        if args.action == 'improve':
            for entry in args.die:
                skill, _, die = entry.rpartition('=')
                if not skill:
                    raise ValueError(f"--die takes SKILL=RESULT here, not '{entry}'")
                reported[skill] = parse_die(die, rolls.terms)
        elif hasattr(args, 'die'):
            faces = [parse_die(v, rolls.terms) for v in args.die] or None
            preview = args.preview
            # With player rolls ON the PC's dice are the player's to throw.
            # Companions' dice are always the GM's to throw.
            if (not faces and not getattr(args, 'npc', False) and not member
                    and rolls.player_rolls()):
                preview = True
        if args.action == 'session-end':
            result = rolls.session_end()
            words = rolls.terms
            nothing = f"({words.ui('none')})"
            text = [f"{result['character']} · {words.ui('weakness')}: "
                    f"{result['weakness'] or nothing}"]
            text += ([f"{i}. {q}" for i, q in enumerate(result['questions'], 1)]
                     or [words.ui('no_questions')])
            text.append(f"{words.ui('marked')}: {', '.join(result['marked']) or nothing}")
            text.append(f"{words.ui('available')}: "
                        + ', '.join(f"{n} {v}" for n, v in result['available'].items()))
            emit(result, "\n".join(text), json_mode)
            return
        if args.action == 'check':
            result = rolls.check(args.skill, args.attribute, args.value, args.boon,
                                 args.bane, args.npc, args.no_push, args.ranged,
                                 faces, preview)
        elif args.action == 'opposed':
            result = rolls.opposed(args.vs_value, args.skill, args.attribute, args.value,
                                   args.boon, args.bane, args.vs_boon,
                                   args.vs_bane, args.defending, args.open,
                                   args.ranged, faces, preview)
        elif args.action in ('mark', 'improve', 'teacher', 'weakness'):
            if args.action == 'improve' and not reported and not member and rolls.player_rolls():
                raise ValueError("player rolls are ON: ask for a D20 per mark and pass "
                                 "--die SKILL=RESULT for each")
            result = (rolls.mark(args.skill) if args.action == 'mark' else
                      rolls.improve(reported) if args.action == 'improve' else
                      rolls.teacher(args.skill, args.teacher_value) if args.action == 'teacher' else
                      rolls.weakness(args.text))
            emit(result, describe_advancement(result, rolls.terms), json_mode)
            return
        elif args.action == 'death':
            result = rolls.death_roll(faces, preview)
        elif args.action == 'aid':
            result = rolls.first_aid(args.patient, args.skill, args.boon, args.bane,
                                     faces, preview)
            if not preview:
                extra = " · ".join(f"{k}: {result[k]}" for k in
                                   ('patient', 'healed', 'bandages_left') if k in result)
                emit(result, describe(result, rolls.terms) + "\n" + extra, json_mode)
                return
        else:
            result = rolls.push(args.name, args.condition, faces, preview)
    except ValueError as e:
        sys.exit(emit_error(e, json_mode))
    emit(result, describe(result, rolls.terms), json_mode)


if __name__ == "__main__":
    main()
