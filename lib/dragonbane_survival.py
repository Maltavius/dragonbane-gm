#!/usr/bin/env python3
"""
Travel, food, cold, disease and light sources on a roll-under campaign.

The tool keeps count and rolls what the rules say; whether it is cold enough, off
the road, or a source of disease is the GM's to judge. Skill names are the book's,
so they are given on the command line. What stops healing is kept on the sheet in
`afflictions`: {starving, cold, sick: {value, onset}} (read by the rests).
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
from dragonbane_time import Clock, describe
from game_core import contest_winner
from roll_under import parse_die

MARCH_SHIFTS = 2          # per day without strain
MARCH_MAXIMUM = 3         # the third makes the walkers exhausted
LIGHT_DICE = (4, 6, 8, 10, 12)


def _die(sides: int) -> int:
    return DiceRoller().roll(f"1d{sides}")["total"]


class Survival(Clock):
    def _hurt(self, member: Optional[str], damage: int) -> str:
        sheet = self._sheet(member)
        char = sheet._pc()
        hp = char.get("hp") or {}
        current = max(0, hp.get("current", 0) - damage)
        sheet._update_sheet(hp={**hp, "current": current})
        text = f"-{damage} {self.terms.ui('hp')} → {current}/{hp.get('max')}"
        return text + (f" · {self.terms.ui('at_zero')}" if current == 0 else "")

    # --- travel ---
    def travel(self, skill: str = None, guide: str = None, road: bool = False,
               boons: Sequence[str] = (), banes: Sequence[str] = (),
               faces: Sequence[int] = None) -> Dict[str, Any]:
        """One shift of marching for the whole party. Off the road a guide rolls to
        find the way; a failure is a mishap, a dragon doubles the distance."""
        if not road and not skill:
            raise ValueError("off the road: name the guide's wilderness skill with --skill "
                             "(or --road when there is a road or marked path)")
        walkers = self.party()
        sheets = {m: self._sheet(m)._pc() for m in walkers}
        forced = []
        for member, char in sheets.items():
            done = int(char.get("march_shifts", 0))
            if done >= MARCH_MAXIMUM:
                raise ValueError(f"{char.get('name')} cannot march more than "
                                 f"{MARCH_MAXIMUM} shifts in a day")
            if done >= MARCH_SHIFTS:
                if "exhausted" in self.terms.condition_ids(char.get("conditions")):
                    raise ValueError(f"{char.get('name')} is already "
                                     f"{self.terms.condition('exhausted')} and cannot force a march")
                forced.append(member)

        report: Dict[str, Any] = {"travel": True, "notes": []}
        if not road:
            leader = self._member(guide)
            roll = self._sheet(leader).check(skill, boons=boons, banes=banes, faces=faces)
            report["guide"] = {"name": roll.get("character"), "die": roll["die"],
                               "value": roll.get("value"), "success": roll["success"]}
            if not roll["success"]:
                report["notes"].append(self.terms.ui("mishap", die=_die(12)))
            elif roll["critical"]:
                report["notes"].append(self.terms.ui("shortcut"))

        for member, char in sheets.items():
            fields: Dict[str, Any] = {"march_shifts": int(char.get("march_shifts", 0)) + 1}
            if member in forced:
                word = self.terms.condition("exhausted")
                fields["conditions"] = list(char.get("conditions") or []) + [word]
                report["notes"].append(f"{char.get('name')}: {word}")
            self._sheet(member)._update_sheet(**fields)
        passed = self.advance(1, "shift")
        report["notes"] += passed.pop("notes")
        return {**passed, **report}

    # --- cold ---
    def cold(self, skill: str, who: Sequence[str] = (), party: bool = False,
             boons: Sequence[str] = (), banes: Sequence[str] = (),
             faces: Sequence[int] = None) -> Dict[str, Any]:
        """The roll against bitter cold. A failure costs D6 HP and D6 WP and stops
        healing until warm. No blanket is a bane, a fur a boon."""
        results = []
        for member in self._people(who, party):
            sheet = self._sheet(member)
            char = sheet._pc()
            if char.get("hp", {}).get("current") == 0 and (char.get("afflictions") or {}).get("cold"):
                results.append(f"{char.get('name')}: {self.terms.ui('freezes_to_death')}")
                continue
            roll = sheet.check(skill, boons=boons, banes=banes,
                               faces=faces if member is None else None)
            line = f"{roll.get('character')}: {roll['die']} / {roll.get('value')}"
            if not roll["success"]:
                line += " · " + self._hurt(member, _die(6))
                wp = sheet._pc().get("wp") or {}
                if wp:
                    lost = min(wp.get("current", 0), _die(6))
                    sheet._update_sheet(wp={**wp, "current": wp["current"] - lost})
                    line += f" · -{lost} {self.terms.ui('wp')}"
                self._set(member, "cold", True)
            results.append(line)
        return {"cold": results}

    def warm(self, who: Sequence[str] = (), party: bool = False) -> Dict[str, Any]:
        people = self._people(who, party)
        for member in people:
            self._set(member, "cold", None)
        return {"warm": [self._sheet(m)._pc().get("name") for m in people]}

    # --- disease ---
    def _contest(self, roll: Dict[str, Any], value: int, again) -> bool:
        """Open opposed roll against the disease; True when the person wins."""
        for _ in range(20):
            winner = contest_winner(roll, self.base.kit.resolve(value), True)
            if winner != "tie":
                return winner == "a"
            roll = again()
        return False

    def expose(self, value: int, who: Sequence[str] = (), party: bool = False) -> Dict[str, Any]:
        """Exposure to a disease of `value`. Losing means falling ill after a day."""
        results = []
        for member in self._people(who, party):
            sheet = self._sheet(member)
            again = lambda: sheet.check(attribute="CON", no_push=True)
            first = again()
            resisted = self._contest(first, value, again)
            if not resisted:
                self._set(member, "sick", {"value": value, "onset": True})
            results.append(f"{first.get('character')}: "
                           f"{self.terms.ui('resists' if resisted else 'infected')}")
        return {"exposed": results}

    def sickness(self, who: str = None, carer: str = None, skill: str = None,
                 boons: Sequence[str] = ()) -> Dict[str, Any]:
        """The day's turn of a disease. The first day it breaks out; after that
        winning the roll cures. A carer rolls their healing skill instead."""
        member = self._member(who)
        sheet = self._sheet(member)
        char = sheet._pc()
        sick = (char.get("afflictions") or {}).get("sick")
        if not sick:
            raise ValueError(f"{char.get('name')} is not infected")
        if carer and not skill:
            raise ValueError("name the carer's healing skill with --skill")
        if sick.get("onset"):
            held = list(char.get("conditions") or [])
            if "sickly" not in self.terms.condition_ids(held):
                sheet._update_sheet(conditions=held + [self.terms.condition("sickly")])
            self._set(member, "sick", {**sick, "onset": False})
            return {"sick": f"{char.get('name')}: {self.terms.ui('breaks_out')} · "
                            f"{self._hurt(member, _die(6))}"}
        if carer:
            nurse = self._sheet(self._member(carer))
            again = lambda: nurse.check(skill, boons=boons, no_push=True)
        else:
            again = lambda: sheet.check(attribute="CON", boons=boons, no_push=True)
        if self._contest(again(), sick["value"], again):
            self._set(member, "sick", None)
            return {"sick": f"{char.get('name')}: {self.terms.ui('recovers')}"}
        return {"sick": f"{char.get('name')}: {self._hurt(member, _die(6))}"}

    # --- light ---
    def light(self, name: str, die: int = 6) -> Dict[str, Any]:
        """Light a source. Every stretch it may go out, and it lasts a shift at most."""
        if die not in LIGHT_DICE:
            raise ValueError(f"the source's die is one of {LIGHT_DICE}")
        overview = self._overview()
        lights = [l for l in overview.get("lights") or [] if l["name"] != name]
        lights.append({"name": name, "die": die, "stretches": 0})
        self._save_lights(lights)
        return {"lit": [l["name"] for l in lights]}

    def douse(self, name: str) -> Dict[str, Any]:
        lights = self._overview().get("lights") or []
        kept = [l for l in lights if l["name"].casefold() != name.casefold()]
        if len(kept) == len(lights):
            raise ValueError(f"{name} is not burning")
        self._save_lights(kept)
        return {"lit": [l["name"] for l in kept]}

    def flicker(self, name: str) -> Dict[str, Any]:
        """An extra roll: used as a weapon, or for drama."""
        lights = self._overview().get("lights") or []
        found = next((l for l in lights if l["name"].casefold() == name.casefold()), None)
        if found is None:
            raise ValueError(f"{name} is not burning")
        rolled = _die(found["die"])
        if rolled == 1:
            self.douse(name)
        return {"flicker": f"{found['name']}: D{found['die']} {rolled}",
                "out": rolled == 1}


def _text(report: Dict[str, Any]) -> str:
    if report.get("travel"):
        guide = report.get("guide")
        lines = [describe(report)]
        if guide:
            lines.insert(0, f"🎲 {guide['name']}: {guide['die']} / {guide['value']} "
                            f"{'✓' if guide['success'] else '✗'}")
        return "\n".join(lines)
    return "\n".join(f"{k}: " + (", ".join(map(str, v)) if isinstance(v, list) else str(v))
                     for k, v in report.items())


def main():
    json_mode = wants_json()
    parser = argparse.ArgumentParser(description="Dragonbane travel and survival")
    sub = parser.add_subparsers(dest="action", required=True)
    travel = sub.add_parser("travel")
    travel.add_argument("--skill")
    travel.add_argument("--guide")
    travel.add_argument("--road", action="store_true")
    travel.add_argument("--die", action="append", default=[])
    cold = sub.add_parser("cold")
    cold.add_argument("--skill", required=True)
    cold.add_argument("--die", action="append", default=[])
    expose = sub.add_parser("expose")
    expose.add_argument("value", type=int)
    sickness = sub.add_parser("sickness")
    sickness.add_argument("who", nargs="?")
    sickness.add_argument("--carer")
    sickness.add_argument("--skill")
    light = sub.add_parser("light")
    light.add_argument("name")
    light.add_argument("--die-size", type=int, default=6)
    for name in ("douse", "flicker"):
        sub.add_parser(name).add_argument("name")
    for name in ("eat", "warm", "cold", "expose"):
        p = sub.choices.get(name) or sub.add_parser(name)
        p.add_argument("--who", action="append", default=[])
        p.add_argument("--party", action="store_true")
    sub.choices["eat"].add_argument("--other", action="store_true",
                                    help="Other food than a ration: nothing leaves the pack")
    for p in (travel, cold, sickness):
        p.add_argument("--boon", action="append", default=[])
    for p in (travel, cold):
        p.add_argument("--bane", action="append", default=[])
    args = parser.parse_args(strip_json_flag(sys.argv[1:]))

    try:
        game = Survival()
        faces = [parse_die(v, game.terms) for v in getattr(args, "die", [])] or None
        if args.action == "travel":
            mine = not args.road and game._member(args.guide) is None
            if mine and not faces and game.base.player_rolls():
                raise ValueError("player rolls are ON: ask for the guide's D20 and pass --die")
            result = game.travel(args.skill, args.guide, args.road, args.boon, args.bane, faces)
        elif args.action == "eat":
            result = game.eat(args.who, args.party, args.other)
        elif args.action == "cold":
            result = game.cold(args.skill, args.who, args.party, args.boon, args.bane, faces)
        elif args.action == "warm":
            result = game.warm(args.who, args.party)
        elif args.action == "expose":
            result = game.expose(args.value, args.who, args.party)
        elif args.action == "sickness":
            result = game.sickness(args.who, args.carer, args.skill, args.boon)
        elif args.action == "light":
            result = game.light(args.name, args.die_size)
        elif args.action == "douse":
            result = game.douse(args.name)
        else:
            result = game.flicker(args.name)
    except ValueError as e:
        sys.exit(emit_error(e, json_mode))
    emit(result, _text(result), json_mode)
    if result.get("shifts_ended"):
        if json_mode:
            with contextlib.redirect_stdout(io.StringIO()):
                game.world(result["shifts_ended"])
        else:
            game.world(result["shifts_ended"])


if __name__ == "__main__":
    main()
