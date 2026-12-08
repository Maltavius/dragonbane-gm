#!/usr/bin/env python3
"""
Travel, food, food from the wild, cold, disease, poison and light sources on a
roll-under campaign.

The tool keeps count and rolls what the rules say; whether it is cold enough, off
the road, or a source of disease is the GM's to judge, as are the book's tables for
animals and encounters, of which only the die is rolled. Hunting, fishing, gathering
and cooking take a shift that the GM passes once for everyone. Skill names are the book's,
so they are given on the command line. What stops healing is kept on the sheet in
`afflictions`: {starving, cold, sick: {value, onset}} (read by the rests).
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
from dice import DiceRoller
from dragonbane_time import Clock, describe
from game_core import carry_load, contest_winner
from roll_under import parse_die

MARCH_SHIFTS = 2          # per day without strain
MARCH_MAXIMUM = 3         # the third makes the walkers exhausted
LIGHT_DICE = (4, 6, 8, 10, 12)
RAW = ("meat", "plants")
RAW_PLANTS_PER_DAY = 2
RAW_MEAT_VIRULENCE = 10
COOKED_AT_ONCE = 10
POISONS = {"lethal": None, "paralyzing": "exhausted", "sleeping": "dazed"}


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
    def _overloaded(self, char: Dict[str, Any]) -> bool:
        if "STR" not in (char.get("stats") or {}):
            return False        # nothing to measure the load against
        return carry_load(char, self.terms.item("backpack"),
                          self.terms.item("ration"))["overloaded"]

    def travel(self, skill: str = None, guide: str = None, road: bool = False,
               boons: Sequence[str] = (), banes: Sequence[str] = (),
               faces: Sequence[int] = None, carried: Sequence[str] = (),
               str_faces: Sequence[int] = None, encounter: int = None) -> Dict[str, Any]:
        """One shift of marching for the whole party. Whoever is overloaded first
        rolls STR (not those in `carried`, whose pack an animal or cart takes); one
        failure and nobody moves. Off the road a guide rolls to find the way; a
        failure is a mishap, a dragon doubles the distance. `encounter` is the die of
        the adventure's encounter table."""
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

        spared = {self._member(n) for n in carried}
        heavy = [m for m, char in sheets.items() if m not in spared and self._overloaded(char)]
        for member in heavy:
            if sheets[member].get("march_held"):
                raise ValueError(f"{sheets[member].get('name')} failed to lift the load this "
                                 f"shift: drop gear, or let the shift pass")
        report: Dict[str, Any] = {"travel": True, "notes": [], "lifted": []}
        held = []
        for member in heavy:
            sheet = self._sheet(member)
            roll = sheet.check(attribute="STR", faces=str_faces if member is None else None)
            report["lifted"].append({"name": roll.get("character"), "die": roll["die"],
                                     "value": roll.get("value"), "success": roll["success"]})
            if not roll["success"]:
                sheet._update_sheet(march_held=True)
                held.append(f"{roll.get('character')}: {self.terms.ui('held_back')}")
        if held:
            report["notes"] = held
            return report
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
        if encounter:
            report["notes"].append(self.terms.ui("encounter", sides=encounter,
                                                 die=_die(encounter)))
        passed = self.advance(1, "shift")
        report["notes"] += passed.pop("notes")
        return {**passed, **report}

    # --- food from the wild ---
    def _roll(self, who: Optional[str], skill: str, boons: Sequence[str],
              banes: Sequence[str], faces: Sequence[int]):
        member = self._member(who)
        roll = self._sheet(member).check(skill, boons=boons, banes=banes, faces=faces)
        return member, roll, f"{roll.get('character')}: {roll['die']} / {roll.get('value')}"

    def _raw_line(self, member: Optional[str], kind: str):
        """(equipment, index or None, count) of raw `kind` in the pack."""
        packed = list(self._sheet(member)._pc().get("equipment") or [])
        word = self.terms.ui(f"raw_{kind}").casefold()
        for index, line in enumerate(packed):
            found = re.fullmatch(rf"(\d+) {re.escape(word)}", str(line).casefold())
            if found:
                return packed, index, int(found.group(1))
        return packed, None, 0

    def _set_raw(self, member: Optional[str], kind: str, count: int) -> None:
        """Raw food weighs like rations: four to an item."""
        packed, index, _ = self._raw_line(member, kind)
        weights = dict(self._sheet(member)._pc().get("weights") or {})
        if index is not None:
            weights.pop(str(packed[index]).casefold(), None)
            del packed[index]
        if count:
            line = f"{count} {self.terms.ui(f'raw_{kind}')}"
            packed.append(line)
            weights[line.casefold()] = (count + 3) // 4
        self._sheet(member)._update_sheet(equipment=packed, weights=weights)

    def _add_rations(self, member: Optional[str], count: int) -> None:
        sheet = self._sheet(member)
        packed = list(sheet._pc().get("equipment") or [])
        word = self.terms.item("ration").casefold()
        for index, line in enumerate(packed):
            found = re.match(r"\s*(\d+)(\s+(.*))", str(line))
            if found and found.group(3).casefold().startswith(word):
                packed[index] = f"{int(found.group(1)) + count}{found.group(2)}"
                break
        else:
            packed.append(f"{count} {self.terms.item('ration')}")
        sheet._update_sheet(equipment=packed)

    def _found(self, member: Optional[str], line: str, kind: str, count: int) -> str:
        self._set_raw(member, kind, self._raw_line(member, kind)[2] + count)
        return f"{line} · +{count} {self.terms.ui(f'raw_{kind}')}"

    def hunt(self, skill: str, who: str = None, boons: Sequence[str] = (),
             banes: Sequence[str] = (), faces: Sequence[int] = None) -> Dict[str, Any]:
        """Tracking game: success rolls which animal, for the book's table."""
        _, roll, line = self._roll(who, skill, boons, banes, faces)
        found = (self.terms.ui("hunt_table", die=_die(6)) if roll["success"]
                 else self.terms.ui("nothing_found"))
        return {"hunt": f"{line} · {found}"}

    def catch(self, skill: str, rations: str, who: str = None, boons: Sequence[str] = (),
              banes: Sequence[str] = (), faces: Sequence[int] = None) -> Dict[str, Any]:
        """Bringing the animal down; `rations` is what the table says it gives."""
        letters = "d" + re.escape(self.terms.dice("letter"))
        amount = re.fullmatch(rf"(\d*)(?:[{letters}](\d+))?", rations.strip(), re.IGNORECASE)
        if not amount or not rations.strip():
            raise ValueError(f"'{rations}' is not an amount such as 1 or 2d6")
        member, roll, line = self._roll(who, skill, boons, banes, faces)
        if not roll["success"]:
            return {"catch": f"{line} · {self.terms.ui('nothing_found')}"}
        number, sides = amount.groups()
        count = (sum(_die(int(sides)) for _ in range(int(number or 1))) if sides
                 else int(number))
        return {"catch": self._found(member, line, "meat", count)}

    def fish(self, skill: str, who: str = None, net: bool = False, boons: Sequence[str] = (),
             banes: Sequence[str] = (), faces: Sequence[int] = None) -> Dict[str, Any]:
        member, roll, line = self._roll(who, skill, boons, banes, faces)
        if not roll["success"]:
            return {"fish": f"{line} · {self.terms.ui('nothing_found')}"}
        return {"fish": self._found(member, line, "meat", _die(6 if net else 4))}

    def gather(self, skill: str, who: str = None, boons: Sequence[str] = (),
               banes: Sequence[str] = (), faces: Sequence[int] = None) -> Dict[str, Any]:
        member, roll, line = self._roll(who, skill, boons, banes, faces)
        if not roll["success"]:
            return {"gather": f"{line} · {self.terms.ui('nothing_found')}"}
        return {"gather": self._found(member, line, "plants", _die(3))}

    def cook(self, skill: str = None, who: str = None, auto: bool = False,
             boons: Sequence[str] = (), banes: Sequence[str] = (),
             faces: Sequence[int] = None) -> Dict[str, Any]:
        """Up to ten raw portions in the cook's pack become rations. `auto` for an
        ability or spell that needs no roll."""
        member = self._member(who)
        held = {kind: self._raw_line(member, kind)[2] for kind in RAW}
        if not any(held.values()):
            raise ValueError("there is no raw food in that pack")
        if auto:
            line = str(self._sheet(member)._pc().get("name"))
        else:
            if not skill:
                raise ValueError("name the cook's wilderness skill with --skill")
            member, roll, line = self._roll(who, skill, boons, banes, faces)
            if not roll["success"]:
                return {"cook": f"{line} · {self.terms.ui('still_raw')}"}
        left = COOKED_AT_ONCE
        for kind in RAW:
            used = min(left, held[kind])
            self._set_raw(member, kind, held[kind] - used)
            left -= used
        cooked = COOKED_AT_ONCE - left
        self._add_rations(member, cooked)
        return {"cook": f"{line} · +{cooked} {self.terms.item('ration')}"}

    def eat_raw(self, kind: str, who: Sequence[str] = (),
                party: bool = False) -> Dict[str, Any]:
        """A day's food uncooked: two portions of plants, or one of meat or fish with
        the risk of falling ill."""
        need = RAW_PLANTS_PER_DAY if kind == "plants" else 1
        people = self._people(who, party)
        for member in people:
            if self._raw_line(member, kind)[2] < need:
                raise ValueError(f"{self._sheet(member)._pc().get('name')} does not have "
                                 f"{need} {self.terms.ui(f'raw_{kind}')}")
        eaten = []
        for member in people:
            left = self._raw_line(member, kind)[2] - need
            self._set_raw(member, kind, left)
            self._sheet(member)._update_sheet(fed=True)
            self._set(member, "starving", None)
            line = f"{self._sheet(member)._pc().get('name')}: {left}"
            if kind == "meat":
                names = [] if member is None else [member]
                line += " · " + self.expose(RAW_MEAT_VIRULENCE, names)["exposed"][0]
            eaten.append(line)
        return {"eaten": eaten}

    # --- poison ---
    def poison(self, potency: int, kind: str, who: Sequence[str] = (),
               party: bool = False) -> Dict[str, Any]:
        """An open opposed roll of the potency against CON: losing gives the full
        effect, winning the limited one."""
        if kind not in POISONS:
            raise ValueError(f"the poison is one of {', '.join(POISONS)}")
        results = []
        for member in self._people(who, party):
            sheet = self._sheet(member)
            again = lambda: sheet.check(attribute="CON", no_push=True)
            first = again()
            full = not self._contest(first, potency, again)
            word = POISONS[kind]
            if word:
                held = list(sheet._pc().get("conditions") or [])
                if word not in self.terms.condition_ids(held):
                    sheet._update_sheet(conditions=held + [self.terms.condition(word)])
            # The lethal one also hurts once when limited; the others only linger in full.
            if full or kind == "lethal":
                self._set(member, "poison", {"type": kind, "full": full})
            results.append(f"{first.get('character')}: "
                           f"{self.terms.ui('poison_full' if full else 'poison_limited')}")
        return {"poison": results}

    def poison_turn(self, who: str = None, faces: Sequence[int] = None) -> Dict[str, Any]:
        """What the poison does on the victim's turn."""
        member = self._member(who)
        sheet = self._sheet(member)
        char = sheet._pc()
        poison = (char.get("afflictions") or {}).get("poison")
        if not poison:
            raise ValueError(f"{char.get('name')} has no poison at work")
        if poison["type"] == "lethal":
            line = f"{char.get('name')}: {self._hurt(member, _die(6))}"
            if not poison["full"] or sheet._pc()["hp"]["current"] == 0:
                self._set(member, "poison", None)
                line += f" · {self.terms.ui('poison_gone')}"
            return {"poison": line}
        roll = sheet.check(attribute="CON", faces=faces, no_push=True)
        if roll["success"]:
            effect = "shakes_off"
        elif poison["type"] == "sleeping":
            self._set(member, "poison", None)
            effect = "asleep"
        else:
            effect = "cannot_act"
        return {"poison": f"{char.get('name')}: {roll['die']} / {roll.get('value')} · "
                          f"{self.terms.ui(effect)}"}

    def antidote(self, who: Sequence[str] = (), party: bool = False) -> Dict[str, Any]:
        people = self._people(who, party)
        for member in people:
            self._set(member, "poison", None)
        return {"antidote": [self._sheet(m)._pc().get("name") for m in people]}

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
    def light(self, name: str, die: int = 6, item: str = None,
              who: str = None) -> Dict[str, Any]:
        """Light a source. Every stretch it may go out, and it lasts a shift at most.
        `item` is the line in `who`'s pack that burns away, such as a torch."""
        if die not in LIGHT_DICE:
            raise ValueError(f"the source's die is one of {LIGHT_DICE}")
        overview = self._overview()
        lights = [l for l in overview.get("lights") or [] if l["name"] != name]
        source = {"name": name, "die": die, "stretches": 0}
        if item:
            source.update(item=item, owner=self._member(who),
                          stretches=(overview.get("burnt") or {}).get(name, 0))
        lights.append(source)
        self._save_lights(lights)
        return {"lit": [l["name"] for l in lights]}

    def douse(self, name: str) -> Dict[str, Any]:
        lights = self._overview().get("lights") or []
        kept = [l for l in lights if l["name"].casefold() != name.casefold()]
        if len(kept) == len(lights):
            raise ValueError(f"{name} is not burning")
        for light in lights:
            if light not in kept:
                self._put_out(light)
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
        rolls = report.get("lifted", []) + ([report["guide"]] if report.get("guide") else [])
        lines = [f"🎲 {r['name']}: {r['die']} / {r['value']} {'✓' if r['success'] else '✗'}"
                 for r in rolls]
        # Held back by a load: no time passed.
        lines += ([describe(report)] if "passed" in report
                  else [f"⚠ {n}" for n in report["notes"]])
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
    travel.add_argument("--str-die", action="append", default=[],
                        help="The PC's own STR die when overloaded (player rolls ON)")
    travel.add_argument("--carried", action="append", default=[], metavar="NAME",
                        help="An animal or cart takes this one's pack")
    travel.add_argument("--encounter", type=int, help="Die of the encounter table")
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
    light.add_argument("--item", help="The pack line that burns away")
    light.add_argument("--who")
    for name in ("hunt", "catch", "fish", "gather", "cook"):
        p = sub.add_parser(name)
        p.add_argument("--who")
        p.add_argument("--skill", required=name != "cook")
        p.add_argument("--die", action="append", default=[])
        p.add_argument("--boon", action="append", default=[])
        p.add_argument("--bane", action="append", default=[])
    sub.choices["catch"].add_argument("--rations", required=True, help="Such as 1 or 2d6")
    sub.choices["fish"].add_argument("--net", action="store_true")
    sub.choices["cook"].add_argument("--auto", action="store_true", help="No roll needed")
    poison = sub.add_parser("poison")
    poison.add_argument("potency", type=int)
    poison.add_argument("kind", choices=list(POISONS))
    turn = sub.add_parser("poison-turn")
    turn.add_argument("who", nargs="?")
    turn.add_argument("--die", action="append", default=[])
    for name in ("douse", "flicker"):
        sub.add_parser(name).add_argument("name")
    for name in ("eat", "warm", "cold", "expose", "poison", "antidote"):
        p = sub.choices.get(name) or sub.add_parser(name)
        p.add_argument("--who", action="append", default=[])
        p.add_argument("--party", action="store_true")
    sub.choices["eat"].add_argument("--other", action="store_true",
                                    help="Other food than a ration: nothing leaves the pack")
    sub.choices["eat"].add_argument("--raw", choices=RAW, help="Uncooked food from the pack")
    for p in (travel, cold, sickness):
        p.add_argument("--boon", action="append", default=[])
    for p in (travel, cold):
        p.add_argument("--bane", action="append", default=[])
    args = parser.parse_args(strip_json_flag(sys.argv[1:]))

    try:
        game = Survival()
        faces = [parse_die(v, game.terms) for v in getattr(args, "die", [])] or None
        asked = game.base.player_rolls()
        # The player character's own dice are asked for when player rolls are ON.
        own = (args.action in ("hunt", "catch", "fish", "gather", "cook", "poison-turn")
               and game._member(args.who) is None and not getattr(args, "auto", False))
        if args.action == "poison-turn" and own:
            held = (game.base._pc().get("afflictions") or {}).get("poison") or {}
            own = held.get("type") != "lethal"
        if own and asked and not faces:
            raise ValueError("player rolls are ON: ask for the D20 and pass --die")
        rolled = dict(boons=getattr(args, "boon", []), banes=getattr(args, "bane", []),
                      faces=faces)
        if args.action == "travel":
            mine = not args.road and game._member(args.guide) is None
            if mine and not faces and asked:
                raise ValueError("player rolls are ON: ask for the guide's D20 and pass --die")
            strength = [parse_die(v, game.terms) for v in args.str_die] or None
            if (asked and not strength and game._overloaded(game.base._pc())
                    and None not in [game._member(n) for n in args.carried]):
                raise ValueError("player rolls are ON and the PC is overloaded: ask for the "
                                 "STR D20 and pass --str-die")
            result = game.travel(args.skill, args.guide, args.road, args.boon, args.bane,
                                 faces, args.carried, strength, args.encounter)
        elif args.action == "hunt":
            result = game.hunt(args.skill, args.who, **rolled)
        elif args.action == "catch":
            result = game.catch(args.skill, args.rations, args.who, **rolled)
        elif args.action == "fish":
            result = game.fish(args.skill, args.who, args.net, **rolled)
        elif args.action == "gather":
            result = game.gather(args.skill, args.who, **rolled)
        elif args.action == "cook":
            result = game.cook(args.skill, args.who, args.auto, **rolled)
        elif args.action == "poison":
            result = game.poison(args.potency, args.kind, args.who, args.party)
        elif args.action == "poison-turn":
            result = game.poison_turn(args.who, faces)
        elif args.action == "antidote":
            result = game.antidote(args.who, args.party)
        elif args.action == "eat":
            result = (game.eat_raw(args.raw, args.who, args.party) if args.raw
                      else game.eat(args.who, args.party, args.other))
        elif args.action == "cold":
            result = game.cold(args.skill, args.who, args.party, args.boon, args.bane, faces)
        elif args.action == "warm":
            result = game.warm(args.who, args.party)
        elif args.action == "expose":
            result = game.expose(args.value, args.who, args.party)
        elif args.action == "sickness":
            result = game.sickness(args.who, args.carer, args.skill, args.boon)
        elif args.action == "light":
            result = game.light(args.name, args.die_size, args.item, args.who)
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
