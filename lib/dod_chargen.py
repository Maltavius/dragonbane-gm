#!/usr/bin/env python3
"""
Drakar och Demoner character creation: the code rolls and calculates, the player
chooses. A random table is used only when the player asks for it.

Numbers (ages, base chance, movement, damage bonus) come from `ruleset.json` ->
`creation`. The book's tables (kin, professions, gear, names) are copyrighted and
live outside the repo in world-kits/drakar-och-demoner/private/chargen.json.
The half-built character is kept in the campaign's chargen.json until `finish`.
"""

import argparse
import contextlib
import io
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).parent))

from cli_output import emit, emit_error, strip_json_flag, wants_json
from dice import DiceRoller
from game_core import ROLL_UNDER_CONDITIONS, ROLL_UNDER_MODEL, carry_load, mark_boxes
from player_manager import PlayerManager

DATA_FILE = Path(__file__).parent.parent / "world-kits/drakar-och-demoner/private/chargen.json"
DRAFT = "chargen.json"
ATTRIBUTES = tuple(ROLL_UNDER_CONDITIONS.values())
_roller = DiceRoller()


def _die(sides: int) -> int:
    return _roller.roll(f"1d{sides}")['total']


def _match(name: str, options, what: str) -> str:
    found = next((o for o in options if o.casefold() == name.strip().casefold()), None)
    if found is None:
        raise ValueError(f"unknown {what} '{name}' - choose one of: {', '.join(options)}")
    return found


def _ask(choice, roll: bool, what: str) -> None:
    """Either the player gives a value or asks for the table, never both or neither."""
    if bool(choice) == bool(roll):
        raise ValueError(f"give {what}, or ask for the table with --sla (not both)")


def lookup(table: List[list], value: int):
    """The result of the first [upper_bound, result] row that holds `value`;
    values past the table take the last row."""
    return next((result for bound, result in table if value <= bound), table[-1][1])


class CharGen:
    def __init__(self, world_state_dir: str = None, data_file: Path = None):
        self.players = PlayerManager(world_state_dir)
        self.kit = self.players.world_kit()
        if self.kit.resolution_model() != ROLL_UNDER_MODEL:
            raise ValueError(f"this campaign does not use {ROLL_UNDER_MODEL}")
        self.rules = self.kit.ruleset.get("creation")
        if not self.rules:
            raise ValueError("ruleset.json has no 'creation' rules - copy them from "
                             "world-kits/drakar-och-demoner/ruleset.json")
        path = Path(data_file or DATA_FILE)
        if not path.is_file():
            raise ValueError(f"the creation tables are missing: {path} (they are not "
                             f"part of the repo; copy the file from where you play)")
        self.data = json.loads(path.read_text(encoding="utf-8"))

    # --- the draft ---
    def start(self, restart: bool = False) -> Dict[str, Any]:
        if (self.players.campaign_dir / DRAFT).exists() and not restart:
            raise ValueError("a character is already being created (--restart to discard it)")
        return self._save({})

    def draft(self) -> Dict[str, Any]:
        if not (self.players.campaign_dir / DRAFT).exists():
            raise ValueError("run `start` first")
        return self.players.json_ops.load_json(DRAFT) or {}

    def _save(self, draft: Dict[str, Any]) -> Dict[str, Any]:
        if not self.players.json_ops.save_json(DRAFT, draft):
            raise ValueError(f"could not save {DRAFT}")
        return draft

    def _need(self, draft, key: str, step: str):
        if key not in draft:
            raise ValueError(f"do `{step}` first")
        return draft[key]

    def _profession(self, draft) -> Dict[str, Any]:
        name = self._need(draft, 'class', 'yrke')
        return next(p for p in self.data['professions'] if p['name'] == name)

    # --- steps; each takes the player's choice, or `roll` for the table ---
    def kin(self, choice: str = None, roll: bool = False):
        _ask(choice, roll, "a släkte")
        draft = self.draft()
        rows = self.rules['kin']
        if choice:
            name = _match(choice, [r['name'] for r in rows], 'släkte')
        else:
            result = _die(rows[-1]['max_roll'])
            name = next(r['name'] for r in rows if result <= r['max_roll'])
        # A name stays: the player may have chosen it independently of the kin.
        draft['race'] = name
        self._save(draft)
        return {'släkte': name, 'förmågor': self.data['kin'][name]['abilities']}

    def profession(self, choice: str = None, school: str = None, roll: bool = False):
        _ask(choice, roll, "an yrke")
        draft = self.draft()
        names = [p['name'] for p in self.data['professions']]
        name = _match(choice, names, 'yrke') if choice else names[_die(len(names)) - 1]
        for key in ('class', 'school', 'ability', 'skills', 'gear', 'spells'):
            draft.pop(key, None)
        draft['class'] = name
        found = self._profession(draft)
        if found.get('schools'):
            if not school:
                self._save(draft)
                return {'yrke': name, 'välj skola': list(found['schools'])}
            draft['school'] = _match(school, found['schools'], 'skola')
        elif len(found['abilities']) == 1:
            draft['ability'] = found['abilities'][0]
        self._save(draft)
        skills = found['schools'][draft['school']] if found.get('schools') else found['skills']
        return {'yrke': name, 'färdigheter': skills, 'hjälteförmåga': found['abilities']}

    def ability(self, choice: str):
        draft = self.draft()
        draft['ability'] = _match(choice, self._profession(draft)['abilities'], 'hjälteförmåga')
        self._save(draft)
        return {'hjälteförmåga': draft['ability']}

    def age(self, choice: str = None, roll: bool = False):
        _ask(choice, roll, "an ålder")
        draft = self.draft()
        rows = self.rules['ages']
        if choice:
            name = _match(choice, [r['name'] for r in rows], 'ålder')
        else:
            result = _die(rows[-1]['max_roll'])
            name = next(r['name'] for r in rows if result <= r['max_roll'])
        draft['alder'] = name
        draft.pop('skills', None)
        self._save(draft)
        row = self._age(draft)
        return {'ålder': name, 'tränade färdigheter': row['trained'], 'justering': row['modifiers']}

    def _age(self, draft):
        name = self._need(draft, 'alder', 'alder')
        return next(r for r in self.rules['ages'] if r['name'] == name)

    def name(self, choice: str = None, surname: str = None, roll: bool = False,
             roll_surname: bool = False):
        """Any name is allowed. `roll` takes one from the kin's table, and
        `roll_surname` a byname from the profession's."""
        _ask(choice, roll, "a name")
        if surname and roll_surname:
            raise ValueError("give a byname or roll one, not both")
        draft = self.draft()
        first = choice
        if not first:
            names = self.data['kin'][self._need(draft, 'race', 'slakte')]['names']
            first = names[_die(len(names)) - 1]
        if roll_surname:
            options = self._profession(draft)['surnames']
            surname = options[_die(len(options)) - 1]
        if surname:
            first = f"{first} {surname}"
        draft['name'] = first
        self._save(draft)
        return {'namn': first}

    def attributes(self):
        """Roll all six, in sheet order. Once only."""
        draft = self.draft()
        if 'rolled' in draft:
            raise ValueError("the attributes are already rolled")
        draft['rolled'] = {a: _roller.roll(self.rules['attribute_roll'])['total']
                           for a in ATTRIBUTES}
        self._save(draft)
        return {'grundegenskaper': draft['rolled']}

    def swap(self, first: str, second: str):
        """Let two rolled values trade places. Once only."""
        draft = self.draft()
        rolled = self._need(draft, 'rolled', 'egenskaper')
        if draft.get('swapped'):
            raise ValueError("two values have already been swapped")
        a = _match(first, ATTRIBUTES, 'grundegenskap')
        b = _match(second, ATTRIBUTES, 'grundegenskap')
        if a == b:
            raise ValueError("choose two different attributes")
        rolled[a], rolled[b] = rolled[b], rolled[a]
        draft['swapped'] = True
        draft.pop('skills', None)
        self._save(draft)
        return {'grundegenskaper': rolled}

    def stats(self, draft) -> Dict[str, int]:
        """Rolled values adjusted for age, never above 18."""
        rolled = self._need(draft, 'rolled', 'egenskaper')
        mods = self._age(draft)['modifiers']
        return {a: min(18, rolled[a] + mods.get(a, 0)) for a in ATTRIBUTES}

    def skill_values(self, draft, trained: List[str]) -> Dict[str, int]:
        """Base chance for every skill, doubled for the trained ones."""
        stats = self.stats(draft)
        values = {}
        for skill in self.kit.skills():
            chance = lookup(self.rules['base_chance'], stats[self.kit.skill_attribute(skill)])
            values[skill] = chance * 2 if skill in trained else chance
        return values

    def skills(self, chosen: List[str]):
        draft = self.draft()
        found = self._profession(draft)
        school = draft.get('school')
        if found.get('schools') and not school:
            raise ValueError("choose a school of magic with `yrke` first")
        listed = found['schools'][school] if school else found['skills']
        allowed = self.kit.skills() + ([school] if school else [])
        picked = [_match(s, allowed, 'färdighet') for s in chosen]
        wanted = self._age(draft)['trained']
        required = self.rules['profession_skills_required']
        if len(set(picked)) != len(picked) or len(picked) != wanted:
            raise ValueError(f"choose exactly {wanted} different skills (got {len(set(picked))})")
        if sum(s in listed for s in picked) < required:
            raise ValueError(f"at least {required} must be from the profession: {', '.join(listed)}")
        if school and school not in picked:
            raise ValueError(f"the school {school} must be one of the trained skills")
        draft['skills'] = picked
        self._save(draft)
        return {'färdigheter': {s: v for s, v in self.skill_values(draft, picked).items()
                                if s in picked}}

    def spells(self, spells: List[str], tricks: List[str]):
        """Free text: the spell lists are not checked."""
        draft = self.draft()
        if not draft.get('school'):
            raise ValueError("only a magician chooses spells")
        if len(spells) != 3 or len(tricks) != 3:
            raise ValueError("a new magician has 3 spells and 3 tricks")
        draft['spells'] = spells + tricks
        self._save(draft)
        return {'besvärjelser': spells, 'trolleritrick': tricks}

    def gear(self, number: int = None, choices: List[str] = (), roll: bool = False):
        """The profession's gear set for `number` (1-2, 3-4, 5-6), chosen or rolled
        on T6. Dice for rations and silver are always rolled."""
        _ask(number, roll, "a gear set (1-6)")
        draft = self.draft()
        found = self._profession(draft)
        if roll:
            number = _die(6)
        if number not in range(1, 7):
            raise ValueError("the gear roll is 1-6")
        items = []
        picks = [c.casefold() for c in choices]
        for item in found['gear'][(number - 1) // 2]:
            if '/' in item:
                options = item.split('/')
                item = next((o for o in options if o.casefold() in picks), None)
                if item is None:
                    raise ValueError(f"choose one of {' / '.join(options)} with --val "
                                     f"(gear roll {number})")
            words = item.split(' ', 1)
            if words[0][:1] == 'T' and words[0][1:].isdigit():
                item = f"{_die(int(words[0][1:]))} {words[1]}"
            items.append(item)
        draft['gear'] = {'items': items, 'silver': _roller.roll(found['silver'])['total']}
        self._save(draft)
        return {'slag': number, 'ägodelar': items, 'silver': draft['gear']['silver']}

    def roll_appearance(self) -> str:
        """Three T20 rolls on the appearance table; identical results count once."""
        table = self.data['appearances']
        rolled = [table[_die(len(table)) - 1] for _ in range(3)]
        return ", ".join(dict.fromkeys(rolled))

    def detail(self, kind: str, text: str = None, none: bool = False, roll: bool = False):
        """Weakness, memento or appearance: write your own, roll T20, or skip.
        A rolled appearance is three rolls (`roll_appearance`)."""
        if sum((bool(text), none, roll)) != 1:
            raise ValueError(f"for {kind}: write your own, --sla, or --ingen")
        table, key = {'svaghet': ('weaknesses', 'svaghet'),
                      'minnessak': ('mementos', 'minnessak'),
                      'utseende': ('appearances', 'utseende')}[kind]
        draft = self.draft()
        if none:
            if kind == 'utseende':
                raise ValueError("utseende is not optional")
            draft[key] = None
        elif not roll:
            draft[key] = text
        elif kind == 'utseende':
            draft[key] = self.roll_appearance()
        else:
            draft[key] = self.data[table][_die(len(self.data[table])) - 1]
        self._save(draft)
        return {kind: draft[key]}

    # --- the sheet ---
    def finish(self, replace: bool = False) -> Dict[str, Any]:
        draft = self.draft()
        for key, step in (('race', 'slakte'), ('class', 'yrke'), ('alder', 'alder'),
                          ('name', 'namn'), ('rolled', 'egenskaper'),
                          ('skills', 'fardigheter'), ('gear', 'agodelar'),
                          ('utseende', 'utseende')):
            self._need(draft, key, step)
        if draft.get('school'):
            self._need(draft, 'spells', 'besvarjelser')
        else:
            self._need(draft, 'ability', 'formaga')
        if self.players.character_file.exists() and not replace:
            raise ValueError("this campaign already has a character (--replace to overwrite)")
        sheet = self.build(draft)
        if not self.players.json_ops.save_json("character.json", sheet):
            raise ValueError("could not save the character")
        with contextlib.redirect_stdout(io.StringIO()):
            self.players.set_current_player(sheet['name'])
        (self.players.campaign_dir / DRAFT).unlink()
        return sheet

    def build(self, draft: Dict[str, Any]) -> Dict[str, Any]:
        stats = self.stats(draft)
        school = draft.get('school')
        values = self.skill_values(draft, draft['skills'])
        secondary = {}
        if school:
            attribute = self.rules['secondary_skill_attribute']
            secondary[school] = {'fv': 2 * lookup(self.rules['base_chance'], stats[attribute]),
                                 'attribute': attribute}
        movement = next(r['movement'] for r in self.rules['kin'] if r['name'] == draft['race'])
        features = list(self.data['kin'][draft['race']]['abilities'])
        features += ['Magi'] + draft['spells'] if school else [draft['ability']]

        aliases = self.data['aliases']
        equipment, weapons, trinkets, mounts = [], [], [], []
        armour = helmet = None
        for item in draft['gear']['items']:
            known = aliases.get(item, item)
            if known in self.data['armor']:
                armour = dict(self.data['armor'][known])
            elif known in self.data['helmets']:
                helmet = dict(self.data['helmets'][known])
            elif known in self.data['weapons'] and len(weapons) < 3:
                weapons.append({'namn': known, **self.data['weapons'][known]})
            elif item in self.data['trinkets']:
                trinkets.append(item)
            elif item in self.data['mounts']:
                mounts.append(item)
            else:
                equipment.append(item)

        title = f"{draft['class']} – {school}" if school else draft['class']
        sheet = {
            'name': draft['name'], 'race': draft['race'], 'class': title,
            'alder': draft['alder'], 'level': 1, 'status': 'alive', 'stats': stats,
            'skills': values, 'secondary_skills': secondary, 'conditions': [],
            'hp': {'current': stats['FYS'], 'max': stats['FYS']},
            'vp': {'current': stats['PSY'], 'max': stats['PSY']},
            'dodsslag': {'lyckade': 0, 'misslyckade': 0},
            'skadebonus': {a: lookup(self.rules['damage_bonus'], stats[a]) for a in ('STY', 'SMI')},
            'forflyttning': movement + lookup(self.rules['movement_by_smi'], stats['SMI']),
            'features': features, 'equipment': equipment, 'vapen': weapons,
            'rustning': armour, 'hjalm': helmet, 'smasaker': trinkets, 'riddjur': mounts,
            'gold': 0, 'silver': draft['gear']['silver'], 'koppar': 0,
            'svaghet': draft.get('svaghet'), 'minnessak': draft.get('minnessak'),
            'utseende': draft['utseende'],
            'vila': {'snabb': False, 'kort': False},
        }
        sheet['forbattringskryss'] = mark_boxes(sheet, [])
        sheet['barformaga'] = carry_load(sheet)['capacity']
        return sheet


def main():
    json_mode = wants_json()
    parser = argparse.ArgumentParser(description="Drakar och Demoner character creation")
    sub = parser.add_subparsers(dest='step', required=True)
    sub.add_parser('start').add_argument('--restart', action='store_true')
    def rollable(step):
        p = sub.add_parser(step)
        p.add_argument('--sla', action='store_true', help='Use the random table')
        return p

    for step in ('slakte', 'alder'):
        rollable(step).add_argument('choice', nargs='?')
    p = rollable('yrke'); p.add_argument('choice', nargs='?'); p.add_argument('--skola')
    sub.add_parser('formaga').add_argument('choice')
    p = rollable('namn'); p.add_argument('choice', nargs='?')
    p.add_argument('--tillnamn', help='Your own byname')
    p.add_argument('--sla-tillnamn', action='store_true')
    sub.add_parser('egenskaper')
    p = sub.add_parser('byt'); p.add_argument('first'); p.add_argument('second')
    sub.add_parser('fardigheter').add_argument('skills', nargs='+')
    p = sub.add_parser('besvarjelser')
    p.add_argument('--besvarjelse', action='append', default=[])
    p.add_argument('--trick', action='append', default=[])
    p = rollable('agodelar'); p.add_argument('number', type=int, nargs='?')
    p.add_argument('--val', action='append', default=[])
    for step in ('svaghet', 'minnessak', 'utseende'):
        p = rollable(step); p.add_argument('text', nargs='?')
        p.add_argument('--ingen', action='store_true')
        if step == 'utseende':
            p.add_argument('--bara-slag', action='store_true',
                           help='Roll for a companion or SLP; nothing is saved')
    sub.add_parser('status')
    sub.add_parser('finish').add_argument('--replace', action='store_true')
    args = parser.parse_args(strip_json_flag(sys.argv[1:]))

    try:
        gen = CharGen()
        result = {
            'start': lambda: gen.start(args.restart),
            'slakte': lambda: gen.kin(args.choice, args.sla),
            'yrke': lambda: gen.profession(args.choice, args.skola, args.sla),
            'formaga': lambda: gen.ability(args.choice),
            'alder': lambda: gen.age(args.choice, args.sla),
            'namn': lambda: gen.name(args.choice, args.tillnamn, args.sla,
                                     args.sla_tillnamn),
            'egenskaper': lambda: gen.attributes(),
            'byt': lambda: gen.swap(args.first, args.second),
            'fardigheter': lambda: gen.skills(args.skills),
            'besvarjelser': lambda: gen.spells(args.besvarjelse, args.trick),
            'agodelar': lambda: gen.gear(args.number, args.val, args.sla),
            'svaghet': lambda: gen.detail('svaghet', args.text, args.ingen, args.sla),
            'minnessak': lambda: gen.detail('minnessak', args.text, args.ingen, args.sla),
            'utseende': lambda: ({'utseende': gen.roll_appearance()} if args.bara_slag else
                                 gen.detail('utseende', args.text, args.ingen, args.sla)),
            'status': lambda: gen.draft(),
            'finish': lambda: gen.finish(args.replace),
        }[args.step]()
    except ValueError as e:
        sys.exit(emit_error(e, json_mode))
    emit(result, json.dumps(result, indent=2, ensure_ascii=False), json_mode)


if __name__ == "__main__":
    main()
