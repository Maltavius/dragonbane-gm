#!/usr/bin/env python3
"""
Dragonbane character creation: the code rolls and calculates, the player
chooses. A random table is used only when the player asks for it.

Numbers (ages, base chance, movement, damage bonus) come from `ruleset.json` ->
`creation`. The book's tables (kin, professions, gear, names) are copyrighted and
live outside the repo in world-kits/dragonbane/private/chargen.json.
Keys and steps are English; names in the tables are the book's own.
The half-built character is kept in the campaign's chargen.json until `finish`.
"""

import argparse
import contextlib
import io
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).parent))

from cli_output import emit, emit_error, strip_json_flag, wants_json
from dice import DiceRoller
from dragonbane_magic import NEW_SPELLS, NEW_TRICKS, from_features, magic_block, new_magician
from game_core import ROLL_UNDER_MODEL, carry_load, mark_boxes
from player_manager import PlayerManager
from terms import ATTRIBUTE_IDS as ATTRIBUTES

DATA_FILE = Path(__file__).parent.parent / "world-kits/dragonbane/private/chargen.json"
DRAFT = "chargen.json"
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
        raise ValueError(f"give {what}, or ask for the table with --roll (not both)")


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
            raise ValueError("ruleset.json has no 'creation' rules - see "
                             "docs/schema-reference.md")
        self.terms = self.kit.terms()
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
        name = self._need(draft, 'class', 'profession')
        return next(p for p in self.data['professions'] if p['name'] == name)

    # --- steps; each takes the player's choice, or `roll` for the table ---
    def kin(self, choice: str = None, roll: bool = False):
        _ask(choice, roll, "a kin")
        draft = self.draft()
        rows = self.rules['kin']
        if choice:
            name = _match(choice, [r['name'] for r in rows], 'kin')
        else:
            result = _die(rows[-1]['max_roll'])
            name = next(r['name'] for r in rows if result <= r['max_roll'])
        # A name stays: the player may have chosen it independently of the kin.
        draft['race'] = name
        self._save(draft)
        return {'kin': name, 'abilities': self.data['kin'][name]['abilities']}

    def profession(self, choice: str = None, school: str = None, roll: bool = False):
        _ask(choice, roll, "a profession")
        draft = self.draft()
        names = [p['name'] for p in self.data['professions']]
        name = _match(choice, names, 'profession') if choice else names[_die(len(names)) - 1]
        for key in ('class', 'school', 'ability', 'skills', 'gear', 'spells', 'tricks'):
            draft.pop(key, None)
        draft['class'] = name
        found = self._profession(draft)
        if found.get('schools'):
            if not school:
                self._save(draft)
                return {'profession': name, 'choose_school': list(found['schools'])}
            draft['school'] = _match(school, found['schools'], 'school')
        elif len(found['abilities']) == 1:
            draft['ability'] = found['abilities'][0]
        self._save(draft)
        skills = found['schools'][draft['school']] if found.get('schools') else found['skills']
        return {'profession': name, 'skills': skills, 'heroic_abilities': found['abilities']}

    def ability(self, choice: str):
        draft = self.draft()
        draft['ability'] = _match(choice, self._profession(draft)['abilities'], 'heroic ability')
        self._save(draft)
        return {'heroic_ability': draft['ability']}

    def age(self, choice: str = None, roll: bool = False):
        _ask(choice, roll, "an age")
        draft = self.draft()
        rows = self.rules['ages']
        if choice:
            name = _match(choice, [r['name'] for r in rows], 'age')
        else:
            result = _die(rows[-1]['max_roll'])
            name = next(r['name'] for r in rows if result <= r['max_roll'])
        draft['age'] = name
        draft.pop('skills', None)
        self._save(draft)
        row = self._age(draft)
        return {'age': name, 'trained_skills': row['trained'], 'modifiers': row['modifiers']}

    def _age(self, draft):
        name = self._need(draft, 'age', 'age')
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
            names = self.data['kin'][self._need(draft, 'race', 'kin')]['names']
            first = names[_die(len(names)) - 1]
        if roll_surname:
            options = self._profession(draft)['surnames']
            surname = options[_die(len(options)) - 1]
        if surname:
            first = f"{first} {surname}"
        draft['name'] = first
        self._save(draft)
        return {'name': first}

    def attributes(self):
        """Roll all six, in sheet order. Once only."""
        draft = self.draft()
        if 'rolled' in draft:
            raise ValueError("the attributes are already rolled")
        draft['rolled'] = {a: _roller.roll(self.rules['attribute_roll'])['total']
                           for a in ATTRIBUTES}
        self._save(draft)
        return {'attributes': self._shown(draft['rolled'])}

    def swap(self, first: str, second: str):
        """Let two rolled values trade places. Once only."""
        draft = self.draft()
        rolled = self._need(draft, 'rolled', 'attributes')
        if draft.get('swapped'):
            raise ValueError("two values have already been swapped")
        a, b = self._attribute(first), self._attribute(second)
        if a == b:
            raise ValueError("choose two different attributes")
        rolled[a], rolled[b] = rolled[b], rolled[a]
        draft['swapped'] = True
        draft.pop('skills', None)
        self._save(draft)
        return {'attributes': self._shown(rolled)}

    def _attribute(self, text: str) -> str:
        found = self.terms.attribute_id(text)
        if found is None:
            names = ', '.join(self.terms.attribute(a) for a in ATTRIBUTES)
            raise ValueError(f"unknown attribute '{text}' - choose one of: {names}")
        return found

    def _shown(self, values: Dict[str, int]) -> Dict[str, int]:
        return {self.terms.attribute(a): v for a, v in values.items()}

    def stats(self, draft) -> Dict[str, int]:
        """Rolled values adjusted for age, never above 18."""
        rolled = self._need(draft, 'rolled', 'attributes')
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
            raise ValueError("choose a school of magic with `profession` first")
        listed = found['schools'][school] if school else found['skills']
        allowed = self.kit.skills() + ([school] if school else [])
        picked = [_match(s, allowed, 'skill') for s in chosen]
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
        return {'skills': {s: v for s, v in self.skill_values(draft, picked).items()
                                if s in picked}}

    def _book_spells(self) -> List[Dict[str, Any]]:
        """The campaign's spells.json, or nothing when no book has been read in."""
        return (self.players.json_ops.load_json('spells.json') or {}).get('spells') or []

    def _prepared_limit(self, stats: Dict[str, int]) -> int:
        return lookup(self.rules['base_chance'], stats['INT'])

    def spells(self, spells: List[str], tricks: List[str]):
        """Checked against spells.json; free text when the campaign has none."""
        draft = self.draft()
        if not draft.get('school'):
            raise ValueError("only a magician chooses spells")
        if len(spells) != NEW_SPELLS or len(tricks) != NEW_TRICKS:
            raise ValueError(f"a new magician has {NEW_SPELLS} spells and {NEW_TRICKS} tricks")
        book = self._book_spells()
        if book:
            general = ((self.kit.ruleset.get('layout') or {}).get('spells') or {}).get('any_school')
            spells, tricks = new_magician(book, draft['school'], general, spells, tricks)
        draft['spells'], draft['tricks'] = spells, tricks
        self._save(draft)
        return {'spells': spells, 'tricks': tricks, 'checked': bool(book)}

    def migrate_magic(self) -> Dict[str, Any]:
        """Move spells written among the abilities into the magic block, for the
        PC and the companions. Sheets that already have the block are left alone."""
        book = self._book_spells()
        if not book:
            raise ValueError("no spells.json - read the books in with `gm-extract.sh write-spells`")
        moved = {}

        def move(sheet: Dict[str, Any], name: str) -> bool:
            if sheet.get('magic') or self.terms.item('magic') not in (sheet.get('features') or []):
                return False
            features, magic = from_features(sheet['features'], book,
                                            self._prepared_limit(sheet['stats']))
            if not (magic['known'] or magic['tricks']):
                return False
            sheet['features'], sheet['magic'] = features, magic
            moved[name] = magic
            return True

        char = self.players.json_ops.load_json('character.json')
        if char and move(char, char['name']):
            self.players.json_ops.save_json('character.json', char)
        npcs = self.players.json_ops.load_json('npcs.json') or {}
        sheets = [move(npc['character_sheet'], name) for name, npc in npcs.items()
                  if npc.get('character_sheet')]
        if any(sheets):
            self.players.json_ops.save_json('npcs.json', npcs)
        return {'moved': moved}

    def gear(self, number: int = None, choices: List[str] = (), roll: bool = False):
        """The profession's gear set for `number` (1-2, 3-4, 5-6), chosen or rolled
        on D6. Dice for rations and silver are always rolled."""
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
                    raise ValueError(f"choose one of {' / '.join(options)} with --choose "
                                     f"(gear roll {number})")
            dice = re.match(rf"(?:D|{re.escape(self.terms.dice('letter'))})(\d+) (.+)", item)
            if dice:
                item = f"{_die(int(dice.group(1)))} {dice.group(2)}"
            items.append(item[:1].upper() + item[1:])
        draft['gear'] = {'items': items, 'silver': _roller.roll(found['silver'])['total']}
        self._save(draft)
        return {'roll': number, 'items': items, 'silver': draft['gear']['silver']}

    def roll_appearance(self) -> str:
        """Three D20 rolls on the appearance table; identical results count once."""
        table = self.data['appearances']
        rolled = [table[_die(len(table)) - 1] for _ in range(3)]
        return ", ".join(dict.fromkeys(rolled))

    def detail(self, kind: str, text: str = None, none: bool = False, roll: bool = False):
        """Weakness, memento or appearance: write your own, roll D20, or skip.
        A rolled appearance is three rolls (`roll_appearance`)."""
        if sum((bool(text), none, roll)) != 1:
            raise ValueError(f"for {kind}: write your own, --roll, or --none")
        table = {'weakness': 'weaknesses', 'memento': 'mementos',
                 'appearance': 'appearances'}[kind]
        key = kind
        draft = self.draft()
        if none:
            if kind == 'appearance':
                raise ValueError("appearance is not optional")
            draft[key] = None
        elif not roll:
            draft[key] = text
        elif kind == 'appearance':
            draft[key] = self.roll_appearance()
        else:
            draft[key] = self.data[table][_die(len(self.data[table])) - 1]
        self._save(draft)
        return {kind: draft[key]}

    # --- the sheet ---
    def finish(self, replace: bool = False) -> Dict[str, Any]:
        draft = self.draft()
        for key, step in (('race', 'kin'), ('class', 'profession'), ('age', 'age'),
                          ('name', 'name'), ('rolled', 'attributes'),
                          ('skills', 'skills'), ('gear', 'gear'),
                          ('appearance', 'appearance')):
            self._need(draft, key, step)
        if draft.get('school'):
            self._need(draft, 'spells', 'spells')
        else:
            self._need(draft, 'ability', 'ability')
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
            secondary[school] = {'value': 2 * lookup(self.rules['base_chance'], stats[attribute]),
                                 'attribute': attribute}
        movement = next(r['movement'] for r in self.rules['kin'] if r['name'] == draft['race'])
        features = list(self.data['kin'][draft['race']]['abilities'])
        features += [self.terms.item('magic')] if school else [draft['ability']]

        # The book writes the same item with and without a capital: ignore case.
        aliases = {a.casefold(): t for a, t in self.data['aliases'].items()}
        gear_tables = {key: {n.casefold(): (n, row) for n, row in self.data[key].items()}
                       for key in ('weapons', 'armor', 'helmets')}
        loose = {key: {n.casefold() for n in self.data[key]} for key in ('trinkets', 'mounts')}
        equipment, weapons, trinkets, mounts = [], [], [], []
        armour = helmet = None
        for item in draft['gear']['items']:
            key = item.casefold()
            known = aliases.get(key, key).casefold()
            if known in gear_tables['armor']:
                armour = dict(gear_tables['armor'][known][1])
            elif known in gear_tables['helmets']:
                helmet = dict(gear_tables['helmets'][known][1])
            elif known in gear_tables['weapons'] and len(weapons) < 3:
                name, row = gear_tables['weapons'][known]
                weapons.append({'name': name, **row})
            elif key in loose['trinkets']:
                trinkets.append(item)
            elif key in loose['mounts']:
                mounts.append(item)
            else:
                equipment.append(item)

        title = f"{draft['class']} – {school}" if school else draft['class']
        sheet = {
            'name': draft['name'], 'race': draft['race'], 'class': title,
            'age': draft['age'], 'level': 1, 'status': 'alive', 'stats': stats,
            'skills': values, 'secondary_skills': secondary, 'conditions': [],
            'hp': {'current': stats['CON'], 'max': stats['CON']},
            'wp': {'current': stats['WIL'], 'max': stats['WIL']},
            'death_rolls': {'successes': 0, 'failures': 0},
            'damage_bonus': {a: lookup(self.rules['damage_bonus'], stats[a]) for a in ('STR', 'AGL')},
            'movement': movement + lookup(self.rules['movement_by_agl'], stats['AGL']),
            'features': features, 'equipment': equipment, 'weapons': weapons,
            'armor': armour, 'helmet': helmet, 'trinkets': trinkets, 'mounts': mounts,
            'gold': 0, 'silver': draft['gear']['silver'], 'copper': 0,
            'weakness': draft.get('weakness'), 'memento': draft.get('memento'),
            'appearance': draft['appearance'],
            'rest': {'round': False, 'stretch': False},
        }
        if school:
            sheet['magic'] = magic_block(draft['spells'], draft['tricks'],
                                         self._prepared_limit(stats))
        sheet['improvement_marks'] = mark_boxes(sheet, [])
        sheet['carrying_capacity'] = carry_load(
            sheet, self.terms.item('backpack'), self.terms.item('ration'))['capacity']
        return sheet


def main():
    json_mode = wants_json()
    parser = argparse.ArgumentParser(description="Dragonbane character creation")
    sub = parser.add_subparsers(dest='step', required=True)
    sub.add_parser('start').add_argument('--restart', action='store_true')
    def rollable(step):
        p = sub.add_parser(step)
        p.add_argument('--roll', action='store_true', help='Use the random table')
        return p

    for step in ('kin', 'age'):
        rollable(step).add_argument('choice', nargs='?')
    p = rollable('profession'); p.add_argument('choice', nargs='?'); p.add_argument('--school')
    sub.add_parser('ability').add_argument('choice')
    p = rollable('name'); p.add_argument('choice', nargs='?')
    p.add_argument('--surname', help='Your own byname')
    p.add_argument('--roll-surname', action='store_true')
    sub.add_parser('attributes')
    p = sub.add_parser('swap'); p.add_argument('first'); p.add_argument('second')
    sub.add_parser('skills').add_argument('skills', nargs='+')
    p = sub.add_parser('spells')
    p.add_argument('--spell', action='append', default=[])
    p.add_argument('--trick', action='append', default=[])
    p = rollable('gear'); p.add_argument('number', type=int, nargs='?')
    p.add_argument('--choose', action='append', default=[])
    for step in ('weakness', 'memento', 'appearance'):
        p = rollable(step); p.add_argument('text', nargs='?')
        p.add_argument('--none', action='store_true')
        if step == 'appearance':
            p.add_argument('--roll-only', action='store_true',
                           help='Roll for a companion or NPC; nothing is saved')
    sub.add_parser('status')
    sub.add_parser('migrate-magic')
    sub.add_parser('finish').add_argument('--replace', action='store_true')
    p = sub.add_parser('import'); p.add_argument('file'); p.add_argument('--pc', required=True)
    p.add_argument('--keys', help="Key map for a file in another language")
    p.add_argument('--edits', help='Background changes: {name: {old: new}}')
    p.add_argument('--replace', action='store_true')
    args = parser.parse_args(strip_json_flag(sys.argv[1:]))

    from dragonbane_import import import_characters
    try:
        gen = CharGen()
        result = {
            'start': lambda: gen.start(args.restart),
            'kin': lambda: gen.kin(args.choice, args.roll),
            'profession': lambda: gen.profession(args.choice, args.school, args.roll),
            'ability': lambda: gen.ability(args.choice),
            'age': lambda: gen.age(args.choice, args.roll),
            'name': lambda: gen.name(args.choice, args.surname, args.roll,
                                     args.roll_surname),
            'attributes': lambda: gen.attributes(),
            'swap': lambda: gen.swap(args.first, args.second),
            'skills': lambda: gen.skills(args.skills),
            'spells': lambda: gen.spells(args.spell, args.trick),
            'gear': lambda: gen.gear(args.number, args.choose, args.roll),
            'weakness': lambda: gen.detail('weakness', args.text, args.none, args.roll),
            'memento': lambda: gen.detail('memento', args.text, args.none, args.roll),
            'appearance': lambda: ({'appearance': gen.roll_appearance()} if args.roll_only else
                                   gen.detail('appearance', args.text, args.none, args.roll)),
            'status': lambda: gen.draft(),
            'migrate-magic': lambda: gen.migrate_magic(),
            'finish': lambda: gen.finish(args.replace),
            'import': lambda: import_characters(gen, args.file, args.pc, args.keys,
                                                args.edits, args.replace),
        }[args.step]()
    except ValueError as e:
        sys.exit(emit_error(e, json_mode))
    emit(result, json.dumps(result, indent=2, ensure_ascii=False), json_mode)


if __name__ == "__main__":
    main()
