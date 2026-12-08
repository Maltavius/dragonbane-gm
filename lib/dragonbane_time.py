#!/usr/bin/env python3
"""
Dragonbane time: rounds, stretches (quarter hours) and shifts, the three rests,
and lack of sleep. A day is four shifts.

The campaign's place in the day is `campaign-overview.json` -> `clock`. Rounds are
too short to move it. When a shift ends, everyone may take a round rest and a
stretch rest again, those who did not sleep have been awake one more shift, and
the world moves (threat clocks and consequences). The calendar date is free text,
so a new day is reported for the GM to write with `gm-time.sh`. A new day
asks who has eaten, and burning light sources may go out each stretch. Travel, cold and
disease are in dragonbane_survival.py; whether a place is safe is the GM's to judge.
"""

import argparse
import contextlib
import io
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

sys.path.insert(0, str(Path(__file__).parent))

from cli_output import emit, emit_error, strip_json_flag, wants_json
from consequence_manager import ConsequenceManager, _print_tick_report
from dice import DiceRoller
from game_core import ROLL_UNDER_MODEL
from player_manager import PlayerManager
from roll_under import RollUnder
from terms import REST_IDS, SHIFT_IDS
from threat_clocks import ThreatClockManager

OVERVIEW = "campaign-overview.json"
STRETCHES_PER_SHIFT = 24
AWAKE_LIMIT = 3          # shifts awake before VP and conditions stop healing


class Clock:
    def __init__(self, world_state_dir: str = None):
        self.world_state_dir = world_state_dir
        self.base = RollUnder(world_state_dir)
        self.terms = self.base.terms
        self.json_ops = self.base.players.json_ops

    # --- who ---
    def party(self) -> List[Optional[str]]:
        """None for the player character, then every living companion with a sheet."""
        npcs = self.json_ops.load_json("npcs.json") or {}
        return [None] + [n for n, npc in npcs.items()
                         if npc.get('is_party_member') and npc.get('character_sheet')
                         and npc.get('status') != 'dead']

    def _member(self, name: Optional[str]) -> Optional[str]:
        """The party's own spelling of `name`; None for the player character."""
        if name is None or name.casefold() == str(self.base._pc().get('name')).casefold():
            return None
        found = next((m for m in self.party() if m and m.casefold() == name.casefold()), None)
        if found is None:
            raise ValueError(f"{name} is neither the player character nor in the party")
        return found

    def _sheet(self, member: Optional[str]) -> RollUnder:
        return RollUnder(self.world_state_dir, member=member)

    # --- the clock ---
    def _overview(self) -> Dict[str, Any]:
        return self.json_ops.load_json(OVERVIEW) or {}

    def _shift_of(self, text: str) -> Optional[str]:
        return self.terms.shift_id(text)

    def now(self) -> Dict[str, Any]:
        overview = self._overview()
        clock = overview.get('clock') or {}
        shift = clock.get('shift') or self._shift_of(overview.get('time_of_day')) or SHIFT_IDS[0]
        return {'shift': shift, 'stretches': int(clock.get('stretches', 0)),
                'date': overview.get('current_date')}

    def _save_clock(self, shift: str, stretches: int, **overview_fields) -> None:
        overview = self._overview()
        overview['clock'] = {'shift': shift, 'stretches': stretches,
                             'date': overview_fields.get('current_date',
                                                         overview.get('current_date'))}
        overview.update(overview_fields)
        if not self.json_ops.save_json(OVERVIEW, overview):
            raise ValueError(f"could not save {OVERVIEW}")

    def advance(self, amount: int, unit: str, slept: Sequence[Optional[str]] = ()) -> Dict[str, Any]:
        """Let time pass. `slept` names those who spent it in a long rest."""
        kind = self._unit(unit)
        if amount < 1:
            raise ValueError("let at least one unit pass")
        now = self.now()
        total = now['stretches'] + {'round': 0, 'stretch': amount,
                                    'shift': amount * STRETCHES_PER_SHIFT}[kind]
        passed, stretches = divmod(total, STRETCHES_PER_SHIFT)
        if kind == 'shift':
            stretches = 0        # "a shift later" is the start of that shift
        index = SHIFT_IDS.index(now['shift']) + passed
        shift = SHIFT_IDS[index % len(SHIFT_IDS)]
        fields = {'time_of_day': self.terms.time(shift).capitalize()} if passed else {}
        self._save_clock(shift, stretches, **fields)

        report: Dict[str, Any] = {'passed': f"{amount} {self.terms.time(kind)}",
                                  'now': self.terms.time(shift),
                                  'shifts_ended': passed, 'notes': []}
        report['notes'] += self._burn({'round': 0, 'stretch': amount,
                                       'shift': amount * STRETCHES_PER_SHIFT}[kind])
        if kind != 'round':
            report['notes'] += self._poison_fades()
        if index >= len(SHIFT_IDS):
            for member in self.party():
                report['notes'] += self._day_end(member, index // len(SHIFT_IDS))
        if passed:
            for member in self.party():
                report['notes'] += self._shift_end(member, passed, member in slept)
            if index >= len(SHIFT_IDS):
                report['notes'].append(self.terms.ui('new_day', days=index // len(SHIFT_IDS)))
        return report

    def world(self, shifts: int) -> None:
        """Threat clocks and consequences, one tick per shift ended."""
        moved = ThreatClockManager(self.world_state_dir).tick_time_clocks(shifts)
        for name, clock in moved.items():
            if clock.get('current', 0) >= clock.get('max', 1):
                print(f"⚠ {name} is FULL — a dramatic beat is due"
                      + (f": {clock['consequence']}" if clock.get('consequence') else ""))
        _print_tick_report(ConsequenceManager(self.world_state_dir).tick_from_session())

    def _shift_end(self, member: Optional[str], passed: int, slept: bool) -> List[str]:
        sheet = self._sheet(member)
        char = sheet._pc()
        before = int(char.get('awake_shifts', 0))
        awake = 0 if slept else before + passed
        fields: Dict[str, Any] = {'rest': {'round': False, 'stretch': False},
                                  'awake_shifts': awake, 'march_held': False}
        notes = []
        if awake >= AWAKE_LIMIT:
            notes.append(f"{char.get('name')}: {self.terms.ui('deprived', n=awake)}")
        extra = max(0, awake - AWAKE_LIMIT) - max(0, before - AWAKE_LIMIT)
        wp = char.get('wp') or {}
        if extra > 0 and wp.get('current', 0) > 0:
            lost = min(wp['current'], sum(DiceRoller().roll('1d6')['total'] for _ in range(extra)))
            fields['wp'] = {**wp, 'current': wp['current'] - lost}
            notes.append(f"{char.get('name')}: -{lost} {self.terms.ui('wp')}")
            if fields['wp']['current'] == 0:
                notes.append(f"{char.get('name')}: {self.terms.ui('collapses')}")
        sheet._update_sheet(**fields)
        return notes

    def _save_lights(self, lights: List[Dict[str, Any]]) -> None:
        overview = self._overview()
        overview['lights'] = lights
        if not self.json_ops.save_json(OVERVIEW, overview):
            raise ValueError(f"could not save {OVERVIEW}")

    def _burn(self, stretches: int) -> List[str]:
        """Each stretch every lit source rolls its die; a one puts it out, and it
        is spent after a shift."""
        lights = self._overview().get('lights') or []
        if not lights or not stretches:
            return []
        kept, notes = [], []
        for light in lights:
            burnt = light.get('stretches', 0)
            for _ in range(stretches):
                burnt += 1
                if burnt >= STRETCHES_PER_SHIFT or DiceRoller().roll(f"1d{light['die']}")['total'] == 1:
                    notes.append(self.terms.ui('light_out', name=light['name']))
                    notes += self._put_out({**light, 'stretches': burnt})
                    break
            else:
                kept.append({**light, 'stretches': burnt})
        self._save_lights(kept)
        return notes

    def _put_out(self, light: Dict[str, Any]) -> List[str]:
        """A source that is itself used up (`item`) remembers how long it has burnt,
        and leaves its owner's pack after a whole shift."""
        item = light.get('item')
        if not item:
            return []
        overview = self._overview()
        burnt = dict(overview.get('burnt') or {})
        notes = []
        if light.get('stretches', 0) < STRETCHES_PER_SHIFT:
            burnt[light['name']] = light.get('stretches', 0)
        else:
            burnt.pop(light['name'], None)
            sheet = self._sheet(light.get('owner'))
            packed = list(sheet._pc().get('equipment') or [])
            found = next((i for i, line in enumerate(packed)
                          if str(line).casefold() == item.casefold()), None)
            if found is not None:
                del packed[found]
                sheet._update_sheet(equipment=packed)
                notes.append(self.terms.ui('burnt_up', name=item))
        overview['burnt'] = burnt
        if not self.json_ops.save_json(OVERVIEW, overview):
            raise ValueError(f"could not save {OVERVIEW}")
        return notes

    def _poison_fades(self) -> List[str]:
        """A paralysing poison wears off after a stretch."""
        notes = []
        for member in self.party():
            char = self._sheet(member)._pc()
            if ((char.get('afflictions') or {}).get('poison') or {}).get('type') == 'paralyzing':
                self._set(member, 'poison', None)
                notes.append(f"{char.get('name')}: {self.terms.ui('poison_gone')}")
        return notes

    def _day_end(self, member: Optional[str], days: int) -> List[str]:
        """Hunger and the day's marching. Who ate nothing for a day starves."""
        sheet = self._sheet(member)
        char = sheet._pc()
        notes, afflictions = [], dict(char.get('afflictions') or {})
        fed = char.get('fed', True)
        hp = char.get('hp') or {}
        hungry = days - 1 if fed else days
        if hungry:
            afflictions['starving'] = True
            current = max(0, hp.get('current', 0) - hungry)
            hp = {**hp, 'current': current}
            notes.append(f"{char.get('name')}: {self.terms.ui('starving')} → {current}/{hp.get('max')}")
        if afflictions.get('sick'):
            notes.append(f"{char.get('name')}: {self.terms.ui('sickness_due')}")
        fields = {'fed': False, 'march_shifts': 0, 'afflictions': afflictions}
        if hungry:
            fields['hp'] = hp
        sheet._update_sheet(**fields)
        return notes

    def _people(self, who: Sequence[str], party: bool) -> List[Optional[str]]:
        if party:
            return self.party()
        return list(dict.fromkeys(self._member(n) for n in who or [None]))

    def _set(self, member: Optional[str], key: str, value: Any) -> None:
        sheet = self._sheet(member)
        found = dict(sheet._pc().get("afflictions") or {})
        if value:
            found[key] = value
        else:
            found.pop(key, None)
        sheet._update_sheet(afflictions=found)

    # --- food ---
    def eat(self, who: Sequence[str] = (), party: bool = False,
            other: bool = False) -> Dict[str, Any]:
        """One ration each, from their own pack; it ends starvation. With `other`
        they ate something else (a catch, a meal at an inn): packs are untouched."""
        word = self.terms.item("ration").casefold()
        people = self._people(who, party)
        if other:
            for member in people:
                self._sheet(member)._update_sheet(fed=True)
                self._set(member, "starving", None)
            return {"fed": [self._sheet(m)._pc().get("name") for m in people]}
        meals = []
        for member in people:
            char = self._sheet(member)._pc()
            packed = list(char.get("equipment") or [])
            found = next((i for i, line in enumerate(packed)
                          if re.match(rf"\s*\d+\s+{re.escape(word)}", str(line).casefold())), None)
            if found is None:
                raise ValueError(f"{char.get('name')} has no {word}")
            meals.append((member, char, packed, found))
        eaten = []
        for member, char, packed, index in meals:
            count, rest = re.match(r"\s*(\d+)(.*)", packed[index]).groups()
            left = int(count) - 1
            if left:
                packed[index] = f"{left}{rest}"
            else:
                del packed[index]
            self._sheet(member)._update_sheet(equipment=packed, fed=True)
            self._set(member, "starving", None)
            eaten.append(f"{char.get('name')}: {left}")
        return {"eaten": eaten}

    def sync(self) -> None:
        """After the time was written by hand: a new shift or date gives the rests
        back. Nobody is counted as more or less awake."""
        overview = self._overview()
        old = overview.get('clock')
        shift = self._shift_of(overview.get('time_of_day')) or (old or {}).get('shift') or SHIFT_IDS[0]
        new_date = old and old.get('date') != overview.get('current_date')
        if old and old.get('shift') == shift and not new_date:
            return
        self._save_clock(shift, 0)
        for member in self.party():
            self._sheet(member)._update_sheet(rest={'round': False, 'stretch': False})

    # --- rests ---
    def _unit(self, text: str) -> str:
        kind = self.terms.rest_id(text)
        if kind is None:
            names = ', '.join(self.terms.time(i) for i in REST_IDS)
            raise ValueError(f"unknown unit '{text}' - choose one of: {names}")
        return kind

    def rest(self, unit: str, who: Sequence[Optional[str]] = (None,),
             care: Sequence[str] = (), heal: Sequence[str] = (),
             hp_dice: Sequence[int] = (), wp_die: int = None,
             eat: bool = False) -> Dict[str, Any]:
        """A round, stretch or shift rest for `who`, and the time it takes.

        Everything is checked before anyone is healed. With player rolls ON the
        player character's dice must be given, or only what to roll is returned.
        `care` lists those nursed successfully (the healing roll is made first).
        A long rest reminds who has not eaten today. With `eat` the player character
        eats a ration first; what the companions eat is the GM's to decide.
        """
        kind = self._unit(unit)
        members = list(dict.fromkeys(self._member(n) for n in who))
        nursed = {self._member(n) for n in care}
        healing = {}
        for entry in heal:
            name, _, condition = entry.rpartition('=')
            ident = self.terms.condition_id(condition)
            if ident is None:
                raise ValueError(f"unknown condition '{condition}' - choose one of: "
                                 f"{', '.join(self.terms.condition_names())}")
            healing[self._member(name or None)] = ident
        if (nursed or healing) and kind != 'stretch':
            raise ValueError(f"care and a healed condition belong to a {self.terms.time('stretch')} rest")
        if (nursed | set(healing)) - set(members):
            raise ValueError("care or a condition was given for someone who is not resting")

        hungry = [m for m in members if not self._sheet(m)._pc().get('fed')] \
            if kind == 'shift' else []
        if eat and kind != 'shift':
            raise ValueError(f"--eat belongs to a {self.terms.time('shift')} rest")
        plans = [self._plan(kind, m, m in nursed, healing.get(m)) for m in members]
        meals = []
        if eat and None in hungry:
            meals = self.eat()['eaten']
            hungry = [m for m in hungry if m is not None]
            plans = [self._plan(kind, m, m in nursed, healing.get(m)) for m in members]
        mine = next((p for p in plans if p['member'] is None), None)
        if mine and self.base.player_rolls() and kind != 'shift':
            wanted = {'hp': mine['hp_dice'], 'wp': mine['wp_dice']}
            if len(hp_dice) < wanted['hp'] or (wanted['wp'] and wp_die is None):
                return {'preview': True, 'roll': {f"{k.upper()}": f"{n}D6"
                                                  for k, n in wanted.items() if n}}
        for die in [*hp_dice, *([wp_die] if wp_die is not None else [])]:
            if not 1 <= die <= 6:
                raise ValueError(f"{die} is not a D6 result")

        rested = [self._apply(kind, p, hp_dice if p is mine else (),
                              wp_die if p is mine else None) for p in plans]
        reminders = [f"{self._sheet(m)._pc().get('name')}: "
                     f"{self.terms.ui('not_eaten_companion' if m else 'not_eaten')}"
                     for m in hungry]
        report = self.advance(1, kind, slept=members if kind == 'shift' else ())
        report['rested'] = rested
        report['notes'] = reminders + report['notes']
        if meals:
            report['notes'].insert(0, f"{self.terms.item('ration')}: {', '.join(meals)}")
        return report

    def _plan(self, kind: str, member: Optional[str], nursed: bool,
              condition: Optional[str]) -> Dict[str, Any]:
        char = self._sheet(member)._pc()
        name = char.get('name')
        hp, wp = char.get('hp') or {}, char.get('wp') or {}
        if char.get('status') == 'dead' or hp.get('current', 0) <= 0:
            raise ValueError(f"{name} cannot rest at 0 HP or dead")
        if kind != 'shift' and (char.get('rest') or {}).get(kind):
            raise ValueError(f"{name} has already taken a {self.terms.time(kind)} rest this "
                             f"{self.terms.time('shift')}")
        deprived = int(char.get('awake_shifts', 0)) >= AWAKE_LIMIT
        held = char.get('conditions') or []
        if condition and condition not in self.terms.condition_ids(held):
            raise ValueError(f"{name} is not {self.terms.condition(condition)}")
        if condition and deprived:
            raise ValueError(f"{name} lacks sleep and cannot heal a condition")
        # Starving, chilled or ill: nothing heals, whatever the rest.
        blocked = [k for k in ('starving', 'cold', 'sick') if (char.get('afflictions') or {}).get(k)]
        if condition and blocked:
            raise ValueError(f"{name}: {self.terms.ui(blocked[0])}")
        if blocked:
            return {'member': member, 'name': name, 'condition': None, 'deprived': False,
                    'blocked': blocked, 'hp_dice': 0, 'wp_dice': 0}
        return {'member': member, 'name': name, 'condition': condition, 'blocked': [],
                'deprived': deprived and kind != 'shift',
                'hp_dice': (2 if nursed else 1) if kind == 'stretch' and hp['current'] < hp['max'] else 0,
                'wp_dice': 1 if kind != 'shift' and not deprived and wp
                           and wp['current'] < wp['max'] else 0}

    def _apply(self, kind: str, plan: Dict[str, Any], hp_dice: Sequence[int],
               wp_die: Optional[int]) -> Dict[str, Any]:
        sheet = self._sheet(plan['member'])
        char = sheet._pc()
        hp, wp = char.get('hp') or {}, char.get('wp') or {}
        held = list(char.get('conditions') or [])
        d6 = lambda: DiceRoller().roll('1d6')['total']
        fields: Dict[str, Any] = {}
        result = {'name': plan['name']}
        if plan['blocked']:
            result['note'] = self.terms.ui(plan['blocked'][0])
            return result
        if kind == 'shift':
            gained_hp, gained_wp = hp['max'] - hp['current'], wp.get('max', 0) - wp.get('current', 0)
            healed = [c for c in held if self.terms.condition_id(c)]
        else:
            rolls = list(hp_dice[:plan['hp_dice']]) or [d6() for _ in range(plan['hp_dice'])]
            gained_hp = min(sum(rolls), hp['max'] - hp['current'])
            gained_wp = 0
            if plan['wp_dice']:
                gained_wp = min(wp_die or d6(), wp['max'] - wp['current'])
            healed = [c for c in held if plan['condition']
                      and self.terms.condition_id(c) == plan['condition']]
            fields['rest'] = {'round': False, 'stretch': False, **(char.get('rest') or {}),
                              kind: True}
        if gained_hp:
            fields['hp'] = {**hp, 'current': hp['current'] + gained_hp}
            result['hp'] = f"+{gained_hp} → {fields['hp']['current']}/{hp['max']}"
        if gained_wp:
            fields['wp'] = {**wp, 'current': wp['current'] + gained_wp}
            result['wp'] = f"+{gained_wp} → {fields['wp']['current']}/{wp['max']}"
        if healed:
            fields['conditions'] = [c for c in held if c not in healed]
            result['healed'] = ', '.join(healed)
        if plan['deprived']:
            result['note'] = self.terms.ui('deprived', n=char.get('awake_shifts'))
        if fields:
            sheet._update_sheet(**fields)
        return result


def describe(report: Dict[str, Any]) -> str:
    if report.get('preview'):
        wanted = ", ".join(f"{k} {v}" for k, v in report['roll'].items())
        return f"🎲 {wanted} → --hp-die N (twice when nursed) --wp-die N"
    lines = [f"{report['passed']} · {report['now']}"]
    for r in report.get('rested', []):
        lines.append("  " + " · ".join(f"{k}: {v}" for k, v in r.items()))
    lines += [f"⚠ {n}" for n in report['notes']]
    return "\n".join(lines)


def main():
    json_mode = wants_json()
    parser = argparse.ArgumentParser(description="Dragonbane time and rests")
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("pass", help="Let rounds, stretches or shifts pass")
    p.add_argument("amount", type=int)
    p.add_argument("unit")
    p = sub.add_parser("rest", help="A round, stretch or shift rest")
    p.add_argument("unit")
    p.add_argument("--who", action="append", default=[], help="Name; default the PC")
    p.add_argument("--party", action="store_true", help="Everyone")
    p.add_argument("--care", action="append", default=[], help="Nursed successfully")
    p.add_argument("--heal", action="append", default=[], metavar="[NAME=]CONDITION")
    p.add_argument("--hp-die", type=int, action="append", default=[])
    p.add_argument("--wp-die", type=int)
    p.add_argument("--eat", action="store_true", help="Long rest: the PC eats a ration first if hungry")
    sub.add_parser("sync", help="After the time was set by hand")
    args = parser.parse_args(strip_json_flag(sys.argv[1:]))

    try:
        if args.action == "sync":
            # Other kits have no shifts: nothing to do.
            with contextlib.redirect_stdout(io.StringIO()):
                kit = PlayerManager().world_kit()
            if kit.resolution_model() == ROLL_UNDER_MODEL:
                Clock().sync()
            return
        clock = Clock()
        if args.action == "pass":
            result = clock.advance(args.amount, args.unit)
        else:
            who = clock.party() if args.party else (args.who or [None])
            result = clock.rest(args.unit, who, args.care, args.heal,
                                args.hp_die, args.wp_die, args.eat)
        if json_mode:
            with contextlib.redirect_stdout(sys.stderr):
                if result.get('shifts_ended'):
                    clock.world(result['shifts_ended'])
            emit(result, json_mode=True)
            return
        print(describe(result))
        if result.get('shifts_ended'):
            clock.world(result['shifts_ended'])
    except ValueError as e:
        sys.exit(emit_error(e, json_mode))


if __name__ == "__main__":
    main()
