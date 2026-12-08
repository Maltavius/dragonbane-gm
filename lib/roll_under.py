#!/usr/bin/env python3
"""
Roll-under checks and pushing for the active campaign (Drakar och Demoner).

game_core does the rules; this module supplies what they need from disk: the
PC's skill values, conditions, armour and abilities, the push_rolls flag, and the
last PC roll (last-roll.json), so a push is judged against what was actually
rolled. A value that is not on the sheet is an error, never a guess. It also
records death rolls and improvement marks on the sheet.
"""

import argparse
import contextlib
import io
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

sys.path.insert(0, str(Path(__file__).parent))

from cli_output import emit, emit_error, strip_json_flag, wants_json
from dice import DiceRoller
from game_core import (ROLL_UNDER_CONDITIONS, ROLL_UNDER_MODEL, condition_for,
                       contest_winner, mark_boxes, marked_skills, push_check)
from player_manager import PlayerManager

LAST_ROLL = "last-roll.json"
MAX_SKILL = 18
COINS = {'gm': 'gold', 'sm': 'silver', 'km': 'koppar'}
ATTRIBUTES = tuple(ROLL_UNDER_CONDITIONS.values())
# Rulebook p. 29, asked when the session ends; each justified yes is one mark.
SESSION_QUESTIONS = (
    "Var du med på spelmötet?",
    "Utforskade du en ny plats?",
    "Besegrade du en eller flera farliga fiender?",
    "Övervann du ett hinder utan att ta till våld?",
    "Gav du efter för din svaghet? (frivillig regel)",
)


class RollUnder:
    def __init__(self, world_state_dir: str = None, member: str = None):
        """`member` names a party companion whose own sheet is used instead of
        the PC's. Companions get marks, but cannot push or make death rolls here."""
        self.member = member
        self.players = PlayerManager(world_state_dir)
        self.kit = self.players.world_kit()
        if self.kit.resolution_model() != ROLL_UNDER_MODEL:
            raise ValueError(f"this campaign does not use {ROLL_UNDER_MODEL}")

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

    def check(self, skill: str = None, attribute: str = None, fv: int = None,
              boons: Sequence[str] = (), banes: Sequence[str] = (), npc: bool = False,
              no_push: bool = False, ranged: bool = False,
              faces: Sequence[int] = None, preview: bool = False) -> Dict[str, Any]:
        """Roll a skill check (`skill`) or attribute check (`attribute`).

        For the PC the value comes from the sheet; `fv` overrides it. `boons` and
        `banes` are reasons, one die each; the sheet adds its own. `ranged` marks
        a ranged attack with a skill that is not ranged by itself (a thrown knife).
        NPC rolls need `fv`, ignore the PC's sheet and are not recorded, so they
        can never be pushed.
        """
        char = None if npc else self._pc()
        if preview:
            return _preview(self._roll(char, skill, attribute, fv, boons, banes, ranged, [1]))
        result = self._roll(char, skill, attribute, fv, boons, banes, ranged, faces)
        if char:
            result.update(pushable=not (no_push or self.member), pushed=False)
            self._mark_improvement(result)
            if not self.member:
                self._record(result)
        return result

    def opposed(self, opponent_fv: int, skill: str = None, attribute: str = None,
                fv: int = None, boons: Sequence[str] = (), banes: Sequence[str] = (),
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
            return _preview(self._roll(self._pc(), skill, attribute, fv, boons, banes,
                                       ranged, [1]))
        result = self._roll(self._pc(), skill, attribute, fv, boons, banes, ranged, faces)
        opponent = self.kit.resolve(
            opponent_fv, advantage=_advantage(opponent_boons, opponent_banes))
        opponent.update(boons=list(opponent_boons), banes=list(opponent_banes))
        result.update(opponent=opponent, defending=defending,
                      open_contest=open_contest, pushed=False)
        self._judge(result)
        result['pushable'] = result['lost_contest'] and not (defending or self.member)
        self._mark_improvement(result)
        if not self.member:
            self._record(result)
        return result

    def push(self, name: str, condition: str, faces: Sequence[int] = None,
             preview: bool = False) -> Dict[str, Any]:
        """Push the PC's last roll and persist the chosen condition. In an opposed
        roll only the PC rerolls; the opponent's die stands."""
        if not self.kit.push_rolls():
            raise ValueError('pushing is off - set "push_rolls": true in ruleset.json')
        char = self._pc()
        pc_name = char.get('name') or ''
        if (name or '').casefold() != pc_name.casefold():
            raise ValueError(f"only the player character ({pc_name}) can push a roll")
        previous = self.players.json_ops.load_json(LAST_ROLL)
        if not previous or previous.get('character') != char.get('name'):
            raise ValueError(f"no roll by {pc_name} to push")

        # A preview runs every refusal, so nobody rolls for a push that is denied.
        result = push_check(previous, condition, char.get('conditions'),
                            [1] if preview else faces)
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
            saved = self.players.modify_condition(pc_name, 'add', result['condition'])
        if not saved.get('success'):
            raise ValueError(f"could not save the condition {result['condition']}")
        self._mark_improvement(result)
        self._record(result)
        return result

    def death_roll(self, faces: Sequence[int] = None,
                   preview: bool = False) -> Dict[str, Any]:
        """One death roll (FYS) for a PC or companion at 0 KP, counted on the sheet.

        A dragon counts as two successes, a demon as two failures. Three successes
        restore T6 KP and clear the count. Three failures are reported as `dead`:
        a companion is then marked dead and leaves the party, while the PC's death
        is the Death Protocol's job to persist.
        """
        char = self._pc()
        if char.get('status') == 'dead' or (char.get('hp') or {}).get('current') != 0:
            raise ValueError("death rolls are only for a living character at 0 KP")
        tally = char.get('dodsslag') or {}
        successes = tally.get('lyckade', 0)
        failures = tally.get('misslyckade', 0)
        if failures >= 3:
            raise ValueError("three death rolls have already failed")

        if preview:
            return _preview(self._roll(char, None, 'FYS', None, (), (), False, [1]))
        result = self._roll(char, None, 'FYS', None, (), (), False, faces)
        step = 2 if result['critical'] else 1
        if result['success']:
            successes += step
        else:
            failures += step
        result.update(pushable=False, pushed=False, death_roll=True,
                      dead=failures >= 3, recovered=0)
        result['tally'] = {'lyckade': min(successes, 3), 'misslyckade': min(failures, 3)}

        survived = successes >= 3
        if survived:
            result['recovered'] = DiceRoller().roll('1d6')['total']
        self._update_sheet(
            dodsslag={'lyckade': 0, 'misslyckade': 0} if survived else result['tally'])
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
                raise ValueError("could not restore KP")
        self._record(result)
        return result

    # --- the sheet between rolls ---
    def coin(self, kind: str, amount: int) -> Dict[str, Any]:
        """Add or spend gold, silver or copper. No exchange between them."""
        key = COINS[kind]
        total = (self._pc().get(key) or 0) + amount
        if total < 0:
            raise ValueError(f"not enough {kind}: only {total - amount}")
        self._update_sheet(**{key: total})
        return {'character': self._pc().get('name'), 'mynt': kind, 'nu': total}

    def willpower(self, amount: int) -> Dict[str, Any]:
        """Spend (negative) or restore VP, within 0 and the maximum."""
        char = self._pc()
        vp = char.get('vp') or {}
        if 'current' not in vp or 'max' not in vp:
            raise ValueError("the sheet has no VP")
        if vp['current'] + amount < 0:
            raise ValueError(f"not enough VP: only {vp['current']}")
        current = min(vp['max'], vp['current'] + amount)
        self._update_sheet(vp={**vp, 'current': current})
        return {'character': char.get('name'), 'vp': current, 'max': vp['max']}

    def memento(self, text: str = None) -> Dict[str, Any]:
        """Set the memento, or remove it (no text)."""
        self._update_sheet(minnessak=text)
        return {'character': self._pc().get('name'), 'minnessak': text}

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

    def hidden(self, fv: int, advantage: int = 0) -> str:
        """A secret roll for an NPC, trap or intention. The die is not shown: the
        code is a random digit and A dragon, B success, C failure, D demon."""
        boons = ['skäl'] * max(advantage, 0)
        banes = ['skäl'] * max(-advantage, 0)
        result = self.kit.resolve(fv, advantage=_advantage(boons, banes))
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
        self._update_sheet(forbattringskryss=mark_boxes(char, marks + [name]))
        return {'forbattringskryss': marks + [name]}

    def session_end(self) -> Dict[str, Any]:
        """What the end-of-session questions need: the questions, the marks so
        far, and every skill that can still take one, with its value."""
        char = self._pc()
        marks = marked_skills(char)
        taken = {m.casefold() for m in marks}
        values = dict(char.get('skills') or {})
        values.update({n: e.get('fv') for n, e in (char.get('secondary_skills') or {}).items()})
        return {'character': char.get('name'), 'fragor': list(SESSION_QUESTIONS),
                'svaghet': char.get('svaghet'), 'markerade': marks,
                'valbara': {n: v for n, v in values.items() if n.casefold() not in taken}}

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
        taught = [t for t in char.get('larare') or [] if t.casefold() not in raised]
        self._update_sheet(skills=char.get('skills') or {},
                           secondary_skills=char.get('secondary_skills') or {},
                           forbattringskryss=mark_boxes(char, []), larare=taught)
        return {'forbattring': results}

    def teacher(self, skill: str, teacher_fv: int) -> Dict[str, Any]:
        """A shift of training: one immediate improvement roll. The teacher needs
        FV 15+ and more than the pupil. After a raise, experience must raise the
        skill before a teacher can again."""
        char = self._pc()
        name, entry, key = _skill_entry(char, skill)
        if teacher_fv < 15 or teacher_fv <= entry[key]:
            raise ValueError("a teacher needs FV 15 or more, and more than the pupil")
        taught = char.get('larare') or []
        if name.casefold() in [t.casefold() for t in taught]:
            raise ValueError(f"{name} must be raised by experience before a teacher helps again")
        result = self._improvement_roll(char, name)
        self._update_sheet(skills=char.get('skills') or {},
                           secondary_skills=char.get('secondary_skills') or {},
                           larare=taught + [name] if result['raised'] else taught)
        return {'forbattring': [result]}

    def weakness(self, text: str = None) -> Dict[str, Any]:
        """Set the weakness, or strike it (no text) once it is overcome."""
        self._update_sheet(svaghet=text)
        return {'svaghet': text}

    def _improvement_roll(self, char: Dict[str, Any], skill: str,
                          reported: int = None) -> Dict[str, Any]:
        """Roll for one skill and raise it in `char` (the caller saves)."""
        name, entry, key = _skill_entry(char, skill)
        before = entry[key]
        die = DiceRoller().roll('1d20')['total'] if reported is None else reported
        raised = die > before and before < MAX_SKILL
        if raised:
            entry[key] = before + 1
        return {'skill': name, 'die': die, 'fran': before, 'till': entry[key],
                'raised': raised, 'hjalteformaga': raised and entry[key] == MAX_SKILL}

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
            self._update_sheet(forbattringskryss=mark_boxes(char, marks + [name]))
            result['improvement_mark'] = skill

    def _roll(self, char: Optional[Dict[str, Any]], skill: Optional[str],
              attribute: Optional[str], fv: Optional[int], boons: Sequence[str],
              banes: Sequence[str], ranged: bool,
              faces: Sequence[int] = None) -> Dict[str, Any]:
        """One side's roll. `char` is the PC sheet, or None for an NPC."""
        if bool(skill) == bool(attribute):
            raise ValueError("name either a skill or an attribute")
        if attribute:
            attribute = label = attribute.upper()
            if attribute not in ATTRIBUTES:
                raise ValueError(f"unknown attribute '{attribute}' - choose one of: "
                                 f"{', '.join(ATTRIBUTES)}")
        else:
            label = skill
        boons, banes = list(boons), list(banes)
        # The condition's bane is added by the core, so it is not passed along.
        advantage = _advantage(boons, banes)
        if char is None:
            if fv is None:
                raise ValueError("an NPC or monster roll needs --fv")
        else:
            if skill:
                attribute, section = self._skill_source(char, skill)
            if fv is None:
                if not skill:
                    fv = _sheet_value(char, 'stats', label)
                elif section == 'secondary_skills':
                    entry = _lookup(char['secondary_skills'], skill)
                    fv = _sheet_value({**char, 'one': {skill: entry.get('fv')}}, 'one', skill)
                else:
                    fv = _sheet_value(char, 'skills', skill)
            extra_boons, extra_banes = self._sheet_modifiers(char, skill, ranged)
            advantage += _advantage(extra_boons, extra_banes)
            boons += extra_boons
            banes += extra_banes
        conditions = char.get('conditions') if char else None
        result = self.kit.resolve(fv, advantage=advantage, attribute=attribute,
                                  conditions=conditions, faces=faces)
        held = condition_for(attribute, conditions)
        result.update(label=label, skill=skill, boons=boons,
                      banes=([held] if held else []) + banes)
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
        attribute = (attribute or '').upper()
        if attribute not in ATTRIBUTES:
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
        for key, word in (('rustning', 'Rustning'), ('hjalm', 'Hjälm')):
            worn = char.get(key) or {}
            listed = [str(x).casefold() for x in worn.get('nackdel_pa') or []]
            if wanted in listed or (ranged and 'avståndsattacker' in listed):
                banes.append(f"{word} ({worn.get('namn') or 'utan namn'})")
        abilities = [str(a).casefold() for a in char.get('features') or []]
        for effect in self.kit.ability_effects():
            if effect['skill'].casefold() == wanted and effect['ability'].casefold() in abilities:
                (boons if effect['effect'] == 'fördel' else banes).append(effect['ability'])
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

    def _record(self, result: Dict[str, Any]) -> None:
        if not self.players.json_ops.save_json(LAST_ROLL, result):
            raise ValueError(f"could not save {LAST_ROLL}")


WORDS = {'drake': 1, 'drakslag': 1, 'demon': 20, 'demonslag': 20}


def parse_die(text: str) -> int:
    """A d20 result as the player says it: 1-20, 'drakslag' or 'demonslag'."""
    word = text.strip().casefold()
    if word in WORDS:
        return WORDS[word]
    if word.isdigit() and 1 <= int(word) <= 20:
        return int(word)
    raise ValueError(f"'{text}' is not a d20 result (1-20, drakslag or demonslag)")


def _preview(result: Dict[str, Any]) -> Dict[str, Any]:
    """What the player must roll, without any outcome."""
    net = result['advantage']
    return {'preview': True, 'label': result['label'], 'fv': result['modifier'],
            'boons': result.get('boons') or [], 'banes': result.get('banes') or [],
            'advantage': net, 'dice': abs(net) + 1}


def describe_preview(preview: Dict[str, Any]) -> str:
    lines = [f"🎲 Slå själv: {preview['label']} · FV {preview['fv']} (lika med eller under)"]
    for word, key in (('Fördel', 'boons'), ('Nackdel', 'banes')):
        if preview[key]:
            lines.append(f"   {word}: {'; '.join(preview[key])}")
    net, dice = preview['advantage'], preview['dice']
    if net:
        lines.append(f"   → FÖRDEL: slå {dice}T20, den LÄGSTA gäller" if net > 0
                     else f"   → NACKDEL: slå {dice}T20, den HÖGSTA gäller")
    else:
        lines.append("   → Varken fördel eller nackdel: slå 1T20")
    lines.append("   Svara med resultatet: ett tal, 'drakslag' (1) eller 'demonslag' (20).")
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
        if name.casefold() == wanted and type(value.get('fv')) is int:
            return name, value, 'fv'
    raise ValueError(f"'{skill}' has no value on {char.get('name')}'s sheet")


def describe_advancement(result: Dict[str, Any]) -> str:
    if 'svaghet' in result:
        return f"Svaghet: {result['svaghet'] or 'struken'}"
    if 'forbattringskryss' in result:
        return f"Förbättringskryss: {', '.join(result['forbattringskryss'])}"
    lines = []
    for r in result['forbattring']:
        outcome = f"▲ {r['fran']} → {r['till']}" if r['raised'] else f"oförändrad {r['fran']}"
        lines.append(f"🎲 {r['skill']}: T20 {r['die']} mot FV {r['fran']} - {outcome}")
        if r['hjalteformaga']:
            lines.append(f"★ {r['skill']} är 18: välj en hjälteförmåga")
    return "\n".join(lines)


def _outcome(result: Dict[str, Any]) -> str:
    word = ("DRAKSLAG" if result['critical'] == 'hit' else
            "DEMONSLAG" if result['critical'] == 'miss' else
            "LYCKAT" if result['success'] else "MISSLYCKAT")
    return f"{'✓' if result['success'] else '✗'} {word}"


def _block(title: str, result: Dict[str, Any]) -> List[str]:
    """Value, every boon and bane with its reason, the dice, and the outcome."""
    lines = [f"🎲 {title} · FV {result['modifier']}"]
    for word, key in (('Fördel', 'boons'), ('Nackdel', 'banes')):
        if result.get(key):
            lines.append(f"   {word}: {'; '.join(result[key])}")
    net = result['advantage']
    summary = (f"Netto {abs(net)} {'fördel' if net > 0 else 'nackdel'}" if net else
               "Netto: tar ut varandra" if result.get('boons') else "")
    dice = (f"T20: {result['rolls']} → {result['die']}" if len(result['rolls']) > 1
            else f"T20: {result['die']}")
    lines.append("   " + " · ".join(x for x in (summary, dice) if x))
    lines.append(f"   {_outcome(result)}")
    return lines


def describe(result: Dict[str, Any]) -> str:
    if result.get('preview'):
        return describe_preview(result)
    label = result['label']
    title = label if label == result['attribute'] or not result['attribute'] \
        else f"{label} ({result['attribute']})"
    if result.get('death_roll'):
        title = f"Dödsslag ({label})"
    lines = _block(title, result)
    if 'opponent' in result:
        lines += _block("Motståndare", result['opponent'])
        lines.append({'pc': "⚔ rollpersonen vinner", 'opponent': "⚔ motståndaren vinner",
                      'tie': "⚔ oavgjort, slå om"}[result['winner']])
    if result.get('death_roll'):
        tally = result['tally']
        lines.append(f"Lyckade {tally['lyckade']}/3 · misslyckade {tally['misslyckade']}/3")
        if result['dead']:
            lines.append("💀 Tre misslyckade: rollpersonen dör. Kör Death Protocol.")
        elif result['recovered']:
            lines.append(f"▲{result['recovered']} KP: rollpersonen överlever.")
    if result.get('condition'):
        lines.append(f"CONDITION_ADDED {result['character']}: {result['condition']}")
    if result.get('improvement_mark'):
        lines.append(f"Förbättringskryss: {result['improvement_mark']}")
    return "\n".join(lines)


def _add_roll_args(parser: argparse.ArgumentParser) -> None:
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument('--skill', help='Skill name, looked up on the sheet')
    what.add_argument('--attribute', help=', '.join(ATTRIBUTES))
    parser.add_argument('--fv', type=int,
                        help='NPC/monster value, or an explicit override for the PC')
    parser.add_argument('--fordel', action='append', default=[], metavar='REASON',
                        help='One boon, with its reason (repeatable)')
    parser.add_argument('--nackdel', action='append', default=[], metavar='REASON',
                        help='One bane, with its reason (repeatable); the sheet adds its own')
    parser.add_argument('--avstand', action='store_true',
                        help='Ranged attack with a skill that is not ranged itself (thrown)')


def main():
    json_mode = wants_json()
    parser = argparse.ArgumentParser(description="Roll-under checks (Drakar och Demoner)")
    sub = parser.add_subparsers(dest='action', required=True)

    check = sub.add_parser('check', help='Skill or attribute check')
    _add_roll_args(check)
    check.add_argument('--npc', action='store_true', help='NPC or monster roll')
    check.add_argument('--no-push', action='store_true', help='Roll that may not be pushed')

    opposed = sub.add_parser('opposed', help='PC against an NPC or monster')
    _add_roll_args(opposed)
    opposed.add_argument('--vs-fv', type=int, required=True, help="Opponent's value")
    opposed.add_argument('--vs-fordel', action='append', default=[], metavar='REASON')
    opposed.add_argument('--vs-nackdel', action='append', default=[], metavar='REASON')
    role = opposed.add_mutually_exclusive_group()
    role.add_argument('--defending', action='store_true',
                      help='The opponent is the active party')
    role.add_argument('--open', action='store_true', help='No active party')

    push = sub.add_parser('push', help='Push the last failed roll')
    push.add_argument('--name', required=True, help='Player character name')
    push.add_argument('--condition', required=True, help=', '.join(ROLL_UNDER_CONDITIONS))

    sub.add_parser('death', help='Death roll for a character at 0 KP')
    sub.add_parser('mark', help='Add an improvement mark').add_argument('skill')
    sub.add_parser('improve', help='End of session: roll every mark')
    sub.add_parser('session-end', help='Questions and skills that can be marked')
    teacher = sub.add_parser('teacher', help='A shift of training')
    teacher.add_argument('skill')
    teacher.add_argument('--teacher-fv', type=int, required=True)
    weakness = sub.add_parser('weakness', help='Set or strike the weakness')
    weakness.add_argument('text', nargs='?')
    coin = sub.add_parser('coin', help='Add or spend coins')
    coin.add_argument('kind', choices=sorted(COINS))
    coin.add_argument('amount', type=int)
    sub.add_parser('vp', help='Spend or restore VP').add_argument('amount', type=int)
    sub.add_parser('memento', help='Set or remove the memento').add_argument('text', nargs='?')
    sub.add_parser('dead', help='A companion dies')
    hidden = sub.add_parser('dold', help='Secret roll, coded output')
    hidden.add_argument('fv', type=int)
    hidden.add_argument('advantage', type=int, nargs='?', default=0,
                        help='1 boon, -1 bane')

    for command in (check, opposed, push, sub.choices['death']):
        command.add_argument('--slag', action='append', default=[], metavar='RESULT',
                             help="A die the player rolled: 1-20, drakslag, demonslag")
        command.add_argument('--preview', action='store_true',
                             help='Say what to roll, without rolling')
    sub.choices['improve'].add_argument('--slag', action='append', default=[],
                                        metavar='SKILL=RESULT')

    for name in ('check', 'opposed', 'death', 'mark', 'improve', 'session-end', 'teacher',
                 'weakness', 'coin', 'vp', 'memento', 'dead'):
        sub.choices[name].add_argument('--member', help='A party companion, not the PC')

    args = parser.parse_args(strip_json_flag(sys.argv[1:]))
    try:
        member = getattr(args, 'member', None)
        if member and getattr(args, 'npc', False):
            raise ValueError("use --member or --npc, not both")
        rolls = RollUnder(member=member)
        if args.action == 'dold':
            code = rolls.hidden(args.fv, args.advantage)
            emit({'kod': code}, code, json_mode)
            return
        if args.action in ('coin', 'vp', 'memento', 'dead'):
            result = (rolls.coin(args.kind, args.amount) if args.action == 'coin' else
                      rolls.willpower(args.amount) if args.action == 'vp' else
                      rolls.memento(args.text) if args.action == 'memento' else rolls.dead())
            emit(result, " · ".join(f"{k}: {v}" for k, v in result.items()), json_mode)
            return
        faces, preview, reported = None, False, {}
        if args.action == 'improve':
            for value in args.slag:
                skill, _, die = value.rpartition('=')
                if not skill:
                    raise ValueError(f"--slag takes SKILL=RESULT here, not '{value}'")
                reported[skill] = parse_die(die)
        elif hasattr(args, 'slag'):
            faces = [parse_die(v) for v in args.slag] or None
            preview = args.preview
            # With player rolls ON the PC's dice are the player's to throw.
            # Companions' dice are always the GM's to throw.
            if (not faces and not getattr(args, 'npc', False) and not member
                    and rolls.player_rolls()):
                preview = True
        if args.action == 'session-end':
            result = rolls.session_end()
            text = [f"{result['character']} · svaghet: {result['svaghet'] or '(ingen)'}"]
            text += [f"{i}. {q}" for i, q in enumerate(result['fragor'], 1)]
            text.append(f"Redan kryssade: {', '.join(result['markerade']) or '(inga)'}")
            text.append("Valbara: " + ', '.join(f"{n} {v}" for n, v in result['valbara'].items()))
            emit(result, "\n".join(text), json_mode)
            return
        if args.action == 'check':
            result = rolls.check(args.skill, args.attribute, args.fv, args.fordel,
                                 args.nackdel, args.npc, args.no_push, args.avstand,
                                 faces, preview)
        elif args.action == 'opposed':
            result = rolls.opposed(args.vs_fv, args.skill, args.attribute, args.fv,
                                   args.fordel, args.nackdel, args.vs_fordel,
                                   args.vs_nackdel, args.defending, args.open,
                                   args.avstand, faces, preview)
        elif args.action in ('mark', 'improve', 'teacher', 'weakness'):
            if args.action == 'improve' and not reported and not member and rolls.player_rolls():
                raise ValueError("player rolls are ON: ask for a T20 per mark and pass "
                                 "--slag SKILL=RESULT for each")
            result = (rolls.mark(args.skill) if args.action == 'mark' else
                      rolls.improve(reported) if args.action == 'improve' else
                      rolls.teacher(args.skill, args.teacher_fv) if args.action == 'teacher' else
                      rolls.weakness(args.text))
            emit(result, describe_advancement(result), json_mode)
            return
        elif args.action == 'death':
            result = rolls.death_roll(faces, preview)
        else:
            result = rolls.push(args.name, args.condition, faces, preview)
    except ValueError as e:
        sys.exit(emit_error(e, json_mode))
    emit(result, describe(result), json_mode)


if __name__ == "__main__":
    main()
