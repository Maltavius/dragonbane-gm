#!/usr/bin/env python3
"""
Casting, preparing and learning spells on a roll-under campaign.

Spells come from the campaign's spells.json, the caster's own from the sheet's
`magic` block. The tool checks what the sheet can answer (known, prepared, school,
metal, WP) and saves what it costs; words, gestures, focus and ingredients, range
and targets are the GM's to judge.
"""

import argparse
import contextlib
import io
import sys
from pathlib import Path
from typing import Any, Dict, List, Sequence

sys.path.insert(0, str(Path(__file__).parent))

from cli_output import emit, emit_error, strip_json_flag, wants_json
from dice import DiceRoller
from dragonbane_chargen import lookup
from game_core import mark_boxes, marked_skills
from roll_under import LAST_ROLL, RollUnder, describe, parse_die

LAST_CAST = "last-cast.json"
BODY_DICE = (4, 6, 8, 10, 12, 20)
MAX_GRADE = 3
SPELL_COST = 2          # WP per power grade, and for a spell without grades
TRICK_COST = 1


def _same(a: str, b: str) -> bool:
    return " ".join(str(a).split()).casefold() == " ".join(str(b).split()).casefold()


def _find(name: str, names) -> str:
    return next((n for n in names or [] if _same(n, name)), None)


class Casting(RollUnder):
    def __init__(self, world_state_dir: str = None, member: str = None,
                 data_file: Path = None):
        super().__init__(world_state_dir, member, data_file)
        self.world_state_dir = world_state_dir

    def _book(self) -> Dict[str, Any]:
        data = self.players.json_ops.load_json("spells.json") or {}
        if not data.get("spells"):
            raise ValueError("no spells.json - read the books in with `gm-extract.sh write-spells`")
        return data

    def _spell(self, name: str) -> Dict[str, Any]:
        entry = next((s for s in self._book()["spells"] if _same(s["name"], name)), None)
        if entry is None:
            raise ValueError(f"no spell or trick '{name}' in spells.json")
        return entry

    def _words(self) -> Dict[str, str]:
        return (self.kit.ruleset.get("layout") or {}).get("spells") or {}

    def _magic(self, char: Dict[str, Any]) -> Dict[str, List[str]]:
        magic = char.get("magic")
        if not magic:
            raise ValueError(f"{char.get('name')} has no magic on the sheet "
                             f"(old sheet? `gm-chargen.sh migrate-magic`)")
        return magic

    def _school(self, char: Dict[str, Any], entry: Dict[str, Any]) -> str:
        """The skill to roll: the spell's school, or the best one for general magic."""
        schools = char.get("secondary_skills") or {}
        general = self._words().get("any_school")
        if general and _same(entry.get("school") or "", general):
            usable = list(schools)
        else:
            usable = [s for s in schools if _same(s, entry.get("school") or "")]
        if not usable:
            raise ValueError(f"{char.get('name')} is not trained in "
                             f"{entry.get('school') or 'the school of this spell'}")
        return max(usable, key=lambda s: schools[s].get("value", 0))

    def _metal(self, char: Dict[str, Any]) -> List[str]:
        """Refuse worn or wielded metal; return the items nothing is known about."""
        held = [char.get("armor"), char.get("helmet"), *(char.get("weapons") or [])]
        flags = [(item.get("name"), self._is_metal(item)) for item in held if item]
        metal = [name for name, flag in flags if flag is True]
        if metal:
            raise ValueError(f"metal stops magic: put away {', '.join(metal)}")
        return [name for name, flag in flags if flag is None]

    def _is_metal(self, item: Dict[str, Any]):
        """The sheet's own word, else the gear tables'; None when neither says."""
        if "metal" in item:
            return item["metal"]
        try:
            return self._gear(str(item.get("name")))[2].get("metal")
        except ValueError:
            return None

    def _save_cast(self, **cast) -> None:
        if not self.players.json_ops.save_json(LAST_CAST, cast):
            raise ValueError(f"could not save {LAST_CAST}")

    def _hurt(self, char: Dict[str, Any], damage: int) -> int:
        if self.member:
            from npc_manager import NPCManager
            with contextlib.redirect_stdout(io.StringIO()):
                NPCManager(self.world_state_dir).update_npc_hp(
                    char["name"], -damage)
        else:
            with contextlib.redirect_stdout(io.StringIO()):
                self.players.modify_hp(char["name"], -damage)
        return self._pc()["hp"]["current"]

    def cast(self, name: str, grade: int = None, from_book: bool = False,
             body_die: int = None, boons: Sequence[str] = (), banes: Sequence[str] = (),
             faces: Sequence[int] = None, preview: bool = False,
             body_roll: int = None) -> Dict[str, Any]:
        """Cast a spell or trick. WP are paid whether or not the roll succeeds."""
        char = self._pc()
        magic, entry = self._magic(char), self._spell(name)
        trick = bool(entry.get("trick"))
        if not _find(entry["name"], magic["tricks" if trick else "known"]):
            raise ValueError(f"{char.get('name')} does not know {entry['name']}")
        if trick or not entry.get("graded"):
            if grade not in (None, 1):
                raise ValueError(f"{entry['name']} has no power grades")
            grade = None
        else:
            grade = grade or 1
            if grade not in range(1, MAX_GRADE + 1):
                raise ValueError(f"the power grade is 1-{MAX_GRADE}")
        if not trick:
            prepared = _find(entry["name"], magic.get("prepared"))
            if not prepared and not from_book:
                raise ValueError(f"{entry['name']} is not prepared - cast it from the "
                                 f"spellbook with --from-book (twice the time)")
            reactive = self._words().get("reactive")
            if from_book and not prepared and reactive and _same(entry.get("time") or "", reactive):
                raise ValueError("a reactive spell cannot be cast from the spellbook")
        unknown = self._metal(char)
        school = None if trick else self._school(char, entry)

        cost = TRICK_COST if trick else SPELL_COST * (grade or 1)
        wp = char.get("wp") or {}
        have = wp.get("current", 0)
        if body_die is not None:
            if have > 1:
                raise ValueError("power from the body is only for a caster with 0 or 1 WP")
            if body_die not in BODY_DICE:
                raise ValueError(f"the body die is one of {BODY_DICE}")
        elif have < cost:
            raise ValueError(f"not enough WP: {cost} needed, {have} left")

        result = {"character": char.get("name"), "spell": entry["name"], "grade": grade,
                  "cost": cost, "time": entry.get("time"), "from_book": from_book,
                  "metal_unknown": unknown, "roll": None}
        if preview:
            if school:
                result["roll"] = self.check(school, boons=boons, banes=banes, preview=True)
            return result

        gained = 0
        if body_die is not None:
            gained = body_roll or DiceRoller().roll(f"1d{body_die}")["total"]
            result["body"] = {"die": body_die, "result": gained}
            if have + gained < cost:
                result.update(failed_for_wp=True, wp=0, hp=self._hurt(char, gained))
                self._update_sheet(wp={**wp, "current": 0})
                return result

        if school:
            result["roll"] = self.check(school, boons=boons, banes=banes, faces=faces)
        # What the body gave and the spell did not use is lost.
        left = 0 if gained else have - cost
        self._update_sheet(wp={**wp, "current": left})
        result["wp"] = left
        roll = result["roll"]
        dragon = bool(roll and roll["success"] and roll["critical"])
        self._save_cast(character=char.get("name"), spell=entry["name"], school=school,
                        spent=have - left, dragon=dragon, refunded=False)
        if gained:
            result["hp"] = self._hurt(char, gained)
        if dragon:
            result["dragon_choices"] = ["double damage or range", "no WP cost (`gm-roll.sh refund`)",
                                        "one more spell at once, with a bane"]
        if roll and roll["die"] == 20 and self.kit.ruleset.get("magic_mishaps"):
            table = self._book().get("mishaps") or []
            if table:
                face = DiceRoller().roll(f"1d{len(table)}")["total"]
                result["mishap"] = {"roll": face, "text": table[face - 1]}
        return result

    def refund(self) -> Dict[str, Any]:
        """The dragon's choice of paying nothing for the spell just cast."""
        char = self._pc()
        cast = self.players.json_ops.load_json(LAST_CAST) or {}
        if cast.get("character") != char.get("name") or cast.get("refunded"):
            raise ValueError("there is no cast to pay back")
        dragon = cast.get("dragon")
        if not dragon and not self.member:
            # The dragon may have come from pushing the roll.
            last = self.players.json_ops.load_json(LAST_ROLL) or {}
            dragon = (last.get("pushed") and last.get("die") == 1
                      and last.get("skill") == cast.get("school"))
        if not dragon:
            raise ValueError("only a dragon roll can make a spell free")
        wp = char["wp"]
        current = min(wp["max"], wp["current"] + cast["spent"])
        self._update_sheet(wp={**wp, "current": current})
        self._save_cast(**{**cast, "refunded": True})
        return {"character": char.get("name"), "spell": cast["spell"], "wp": current}

    def _limit(self, char: Dict[str, Any]) -> int:
        return lookup(self.kit.ruleset["creation"]["base_chance"], char["stats"]["INT"])

    def prepare(self, names: List[str]) -> Dict[str, Any]:
        """Replace the prepared spells. It takes a shift: pass the time yourself."""
        char = self._pc()
        magic = self._magic(char)
        chosen = []
        for name in names:
            known = _find(name, magic["known"])
            if not known:
                raise ValueError(f"{char.get('name')} has not learnt '{name}' "
                                 f"(tricks are always prepared)")
            if known not in chosen:
                chosen.append(known)
        limit = self._limit(char)
        if len(chosen) > limit:
            raise ValueError(f"at most {limit} spells can be prepared (got {len(chosen)})")
        self._update_sheet(magic={**magic, "prepared": chosen})
        return {"character": char.get("name"), "prepared": chosen, "limit": limit}

    def learn(self, name: str, source: str = None) -> Dict[str, Any]:
        """A trick is learnt at once; a spell is noted until `study` after the session."""
        char = self._pc()
        magic = char.get("magic") or {"known": [], "prepared": [], "tricks": []}
        entry = self._spell(name)
        self._school(char, entry)
        trick = bool(entry.get("trick"))
        if _find(entry["name"], magic["tricks" if trick else "known"]):
            raise ValueError(f"{char.get('name')} already knows {entry['name']}")
        result = {"character": char.get("name"), "spell": entry["name"],
                  "requirement": entry.get("requirement")}
        if trick:
            self._update_sheet(magic={**magic, "tricks": magic["tricks"] + [entry["name"]]})
            return {**result, "learnt": True}
        if source not in ("teacher", "book"):
            raise ValueError("say --from teacher or --from book")
        lessons = {**(magic.get("learning") or {}), entry["name"]: source}
        self._update_sheet(magic={**magic, "learning": lessons})
        return {**result, "learnt": False, "from": source}

    def study(self, name: str, language: str = None,
              faces: Sequence[int] = None) -> Dict[str, Any]:
        """After the session: spend the school's improvement mark on the new spell.
        A teacher's lesson rolls INT with a boon, a spellbook the language skill."""
        char = self._pc()
        magic = self._magic(char)
        lessons = dict(magic.get("learning") or {})
        spell = _find(name, lessons)
        if not spell:
            raise ValueError(f"no lesson in '{name}' - start with `learn`")
        school = self._school(char, self._spell(spell))
        marks = marked_skills(char)
        if not _find(school, marks):
            raise ValueError(f"needs an improvement mark on {school}")
        if lessons[spell] == "teacher":
            roll = self.check(attribute="INT", boons=["teacher"], no_push=True, faces=faces)
        else:
            if not language:
                raise ValueError("name the language skill with --skill")
            roll = self.check(language, no_push=True, faces=faces)
        char = self._pc()
        marks = [m for m in marked_skills(char) if not _same(m, school)]
        del lessons[spell]
        magic = {**magic, "learning": lessons}
        if roll["success"]:
            magic["known"] = magic["known"] + [spell]
        self._update_sheet(magic=magic, improvement_marks=mark_boxes(char, marks))
        return {"character": char.get("name"), "spell": spell, "learnt": roll["success"],
                "roll": roll}


def _text(result: Dict[str, Any], terms) -> str:
    roll = result.get("roll")
    lines = [describe(roll, terms)] if roll and "success" in roll else []
    lines.append(" · ".join(f"{k}: {v}" for k, v in result.items()
                            if k != "roll" and v not in (None, False, [])))
    if roll and "success" not in roll:
        lines.append(" · ".join(f"{k}: {v}" for k, v in roll.items()))
    return "\n".join(lines)


def main():
    json_mode = wants_json()
    parser = argparse.ArgumentParser(description="Spells on a roll-under campaign")
    sub = parser.add_subparsers(dest="action", required=True)
    cast = sub.add_parser("cast")
    cast.add_argument("spell")
    cast.add_argument("--grade", type=int)
    cast.add_argument("--from-book", action="store_true")
    cast.add_argument("--body-die", help="T4-T20 / D4-D20: power from the body")
    cast.add_argument("--body-result", type=int, help="the player's own body die")
    cast.add_argument("--boon", action="append", default=[], metavar="REASON")
    cast.add_argument("--bane", action="append", default=[], metavar="REASON")
    cast.add_argument("--die", action="append", default=[], metavar="RESULT")
    cast.add_argument("--preview", action="store_true")
    sub.add_parser("refund")
    sub.add_parser("prepare").add_argument("spells", nargs="+")
    learn = sub.add_parser("learn")
    learn.add_argument("spell")
    learn.add_argument("--from", dest="source", choices=("teacher", "book"))
    study = sub.add_parser("study")
    study.add_argument("spell")
    study.add_argument("--skill", help="language skill, for a lesson from a spellbook")
    study.add_argument("--die", action="append", default=[], metavar="RESULT")
    for command in sub.choices.values():
        command.add_argument("--member", help="A party companion, not the PC")

    args = parser.parse_args(strip_json_flag(sys.argv[1:]))
    try:
        magic = Casting(member=args.member)
        faces = [parse_die(v, magic.terms) for v in getattr(args, "die", [])] or None
        # With player rolls ON the PC's dice are the player's to throw.
        waiting = not faces and not args.member and magic.player_rolls()
        if args.action == "cast":
            sides = int(args.body_die.lstrip("tTdD")) if args.body_die else None
            trick = bool(magic._spell(args.spell).get("trick"))
            if waiting and sides and not args.body_result:
                raise ValueError("player rolls are ON: ask for the body die and pass --body-result")
            result = magic.cast(args.spell, args.grade, args.from_book, sides, args.boon,
                                args.bane, faces, args.preview or (waiting and not trick),
                                args.body_result)
        elif args.action == "refund":
            result = magic.refund()
        elif args.action == "prepare":
            result = magic.prepare(args.spells)
        elif args.action == "learn":
            result = magic.learn(args.spell, args.source)
        else:
            if waiting:
                raise ValueError("player rolls are ON: ask for the D20 and pass --die")
            result = magic.study(args.spell, args.skill, faces)
    except ValueError as e:
        sys.exit(emit_error(e, json_mode))
    emit(result, _text(result, magic.terms), json_mode)


if __name__ == "__main__":
    main()
