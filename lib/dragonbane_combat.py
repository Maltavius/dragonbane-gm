#!/usr/bin/env python3
"""
Dragonbane combat on top of the persisted combat state.

Initiative is a deck of cards 1-10, redrawn every round, lowest first. A monster
draws one card per point of ferocity. Monster attacks come from its D6 table,
hit automatically and never repeat twice in a row. The PC's HP stays on the
character sheet; combat state only points at it.
"""

import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).parent))

from combat_manager import CombatManager
from dice import DiceRoller
from world_kit import WorldKit

CARDS = range(1, 11)
_roller = DiceRoller()


class DragonbaneCombat(CombatManager):
    def __init__(self, world_state_dir: str = None):
        super().__init__(world_state_dir)
        self.terms = WorldKit(world_state_dir).terms()

    def start(self) -> Dict[str, Any]:
        data = super().start()
        data['turns'] = []
        self._save(data)
        return data

    def _sheet(self) -> Dict[str, Any]:
        return self.json_ops.load_json('character.json') or {}

    def _active(self) -> Dict[str, Any]:
        data = self._load()
        if not data.get('active'):
            data = self.start()
        return data

    def _unique(self, data: Dict[str, Any], name: str) -> str:
        taken = {c['name'].casefold() for c in data.get('combatants', [])}
        label, number = name, 2
        while label.casefold() in taken:
            label, number = f"{name} {number}", number + 1
        return label

    def _append(self, data: Dict[str, Any], combatant: Dict[str, Any]) -> Dict[str, Any]:
        data.setdefault('combatants', []).append(combatant)
        self._save(data)
        return combatant

    # --- who is in the fight ---
    def add_pc(self) -> Dict[str, Any]:
        sheet = self._sheet()
        if not sheet.get('name'):
            raise ValueError("no player character in this campaign")
        data = self._active()
        if any(c.get('side') == 'pc' for c in data.get('combatants', [])):
            raise ValueError("the player character is already in the fight")
        return self._append(data, {'name': sheet['name'], 'side': 'pc', 'conditions': []})

    def add_enemy(self, name: str, hp: int, group: str = None,
                  side: str = 'enemy') -> Dict[str, Any]:
        """An NPC or animal. Members of a `group` share one initiative card."""
        data = self._active()
        return self._append(data, {
            'name': self._unique(data, name), 'side': side, 'group': group,
            'hp_current': int(hp), 'hp_max': int(hp), 'conditions': []})

    def add_monster(self, name: str, label: str = None, ferocity: int = None,
                    hp: int = None, attacks_from: str = None) -> Dict[str, Any]:
        """A monster from monsters.json. `ferocity` and `hp` change this
        encounter only."""
        wanted = ''.join(name.split()).casefold()
        entry = next((m for m in self.json_ops.load_json('monsters.json') or []
                      if ''.join(m['name'].split()).casefold() == wanted), None)
        if entry is None:
            raise ValueError(f"no monster '{name}' in monsters.json - read the books in "
                             f"with `gm-extract.sh write-monsters <pdf>`")
        if attacks_from:
            other = ''.join(attacks_from.split()).casefold()
            source = next((m for m in self.json_ops.load_json('monsters.json') or []
                           if ''.join(m['name'].split()).casefold() == other
                           and m.get('attacks')), None)
            if source is None:
                raise ValueError(f"no attack table to borrow from '{attacks_from}'")
            entry = {**entry, 'attacks': source['attacks']}
        elif not entry.get('attacks'):
            raise ValueError(f"{entry['name']} has no attack table of its own - see its "
                             f"description in monsters.json and add --attacks-from <monster>")
        data = self._active()
        points = hp if hp is not None else entry['hp']
        return self._append(data, {
            'name': self._unique(data, label or entry['name']), 'side': 'enemy',
            'monster': entry['name'], 'hp_current': points, 'hp_max': points,
            'ferocity': ferocity or entry['ferocity'],
            'conditions': [], 'last_attack': None,
            **{k: entry.get(k) for k in ('size', 'movement', 'armor',
                                         'abilities', 'attacks')},
            # The book's rule for the ferocity, when it is not a plain number.
            **({'ferocity_note': entry['ferocity_note']}
               if entry.get('ferocity_note') and not ferocity else {})})

    def modify_hp(self, name: str, delta: int):
        data = self._load()
        c = self._find(data, name)
        if c is not None and c.get('side') == 'pc':
            raise ValueError("the PC's HP is on the sheet - use gm-player.sh hp")
        return super().modify_hp(name, delta)

    def _standing(self, combatant: Dict[str, Any]) -> bool:
        # A PC at 0 HP still has a turn: the death roll.
        return combatant.get('side') == 'pc' or combatant.get('hp_current', 1) > 0

    # --- initiative ---
    def initiative(self, chosen: Dict[str, List[int]] = None) -> Dict[str, Any]:
        """Draw this round's cards for everyone still standing. `chosen` fixes
        cards (a surprise attacker picks; failed ambush victims get the last)."""
        data = self._load()
        units: Dict[str, Dict[str, Any]] = {}
        for c in data.get('combatants', []):
            if not self._standing(c):
                continue
            unit = units.setdefault(c.get('group') or c['name'], {'names': [], 'cards': 1})
            unit['names'].append(c['name'])
            unit['cards'] = max(unit['cards'], c.get('ferocity') or 1)
        if not units:
            raise ValueError("nobody is in the fight")
        needed = sum(u['cards'] for u in units.values())
        if needed > len(CARDS):
            raise ValueError(f"{needed} cards needed but there are only {len(CARDS)} - "
                             f"let identical NPCs share a card with --group")

        deck, drawn = list(CARDS), {}
        for name, cards in (chosen or {}).items():
            key = next((k for k, u in units.items() if name.casefold() in
                        [k.casefold()] + [n.casefold() for n in u['names']]), None)
            if key is None:
                raise ValueError(f"'{name}' is not in the fight")
            if len(cards) > units[key]['cards'] or any(card not in deck for card in cards):
                raise ValueError(f"cannot give {name} the card(s) {cards}")
            for card in cards:
                deck.remove(card)
            drawn[key] = list(cards)
        for key, unit in units.items():
            hand = drawn.setdefault(key, [])
            while len(hand) < unit['cards']:
                hand.append(deck.pop(_roller.roll(f"1d{len(deck)}")['total'] - 1))

        data['turns'] = sorted(
            ({'card': card, 'names': units[key]['names']}
             for key, hand in drawn.items() for card in hand),
            key=lambda turn: turn['card'])
        data['turn_index'] = 0
        self._save(data)
        return data

    def next_turn(self) -> Dict[str, Any]:
        """Advance to the next turn with someone standing; a finished round draws
        new cards."""
        data = self._load()
        if not data.get('turns'):
            raise ValueError("draw initiative first")
        index = data['turn_index']
        while True:
            index += 1
            if index >= len(data['turns']):
                data['round'] = data.get('round', 1) + 1
                self._save(data)
                return self.initiative()
            if any(self._standing(self._find(data, n)) for n in data['turns'][index]['names']):
                data['turn_index'] = index
                self._save(data)
                return data

    # --- monster attacks ---
    def attack(self, name: str, choose: int = None) -> Dict[str, Any]:
        """The monster's next attack: rolled on its table's die, or `choose`n.
        No roll to hit."""
        data = self._load()
        c = self._find(data, name)
        if c is None or not c.get('attacks'):
            raise ValueError(f"'{name}' is not a monster in this fight")
        if not self._standing(c):
            raise ValueError(f"{c['name']} is down")
        by_face = {a['d6']: a for a in c['attacks']}
        sides = max(by_face)

        def repeats(face):
            # Several faces may share one attack, so compare the attack itself.
            last = by_face.get(c.get('last_attack'))
            return last is not None and \
                (by_face[face]['name'], by_face[face]['text']) == (last['name'], last['text'])

        if choose is not None:
            if choose not in by_face:
                raise ValueError(f"choose an attack from 1 to {sides}")
            if repeats(choose):
                raise ValueError("a monster never repeats an attack twice in a row")
            rolled, number = None, choose
        else:
            rolled = number = _roller.roll(f'1d{sides}')['total']
            while repeats(number):
                number = number % sides + 1
        c['last_attack'] = number
        self._save(data)
        found = by_face[number]
        return {'monster': c['name'], 'rolled': rolled, **found}

    def header(self) -> str:
        data = self._load()
        if not data.get('combatants'):
            return self.terms.ui('no_combat')
        lines = [f"⚔ {self.terms.ui('combat', round=data.get('round', 1))}"]
        for i, turn in enumerate(data.get('turns') or []):
            marker = '>' if i == data.get('turn_index', 0) else ' '
            lines.append(f"{marker} {turn['card']:>2}  {', '.join(turn['names'])}")
        for c in data['combatants']:
            if c.get('side') == 'pc':
                sheet = self._sheet()
                hp = sheet.get('hp') or {}
                points, conditions = f"{hp.get('current')}/{hp.get('max')}", sheet.get('conditions')
            else:
                points, conditions = f"{c['hp_current']}/{c['hp_max']}", c.get('conditions')
            extra = ""
            if c.get('monster'):
                extra = (f", {self.terms.ui('ferocity')} {c['ferocity']}, {c.get('size')}, "
                         f"{self.terms.ui('movement')} {c.get('movement')}, "
                         f"{self.terms.ui('armor')} {c.get('armor') or '—'}")
                if c.get('ferocity_note'):
                    extra += f" · {c['ferocity_note']} (--ferocity)"
            marks = f" [{', '.join(conditions)}]" if conditions else ""
            down = '' if (c.get('side') == 'pc' or c['hp_current'] > 0) else ' 💀'
            lines.append(f"  {c['name']}: {points} {self.terms.ui('hp')}{extra}{marks}{down}")
        return "\n".join(lines)


def _chosen(values: List[str]) -> Dict[str, List[int]]:
    chosen: Dict[str, List[int]] = {}
    for value in values:
        name, _, card = value.rpartition('=')
        if not name or not card.isdigit():
            raise ValueError(f"--card takes NAME=NUMBER, not '{value}'")
        chosen.setdefault(name, []).append(int(card))
    return chosen


def main(argv: List[str], json_mode: bool) -> None:
    import argparse
    import json
    from cli_output import emit, emit_error

    parser = argparse.ArgumentParser(description="Dragonbane combat")
    sub = parser.add_subparsers(dest='action', required=True)
    for name in ('start', 'add-pc', 'next-turn', 'header', 'status', 'end'):
        sub.add_parser(name)
    p = sub.add_parser('add-enemy'); p.add_argument('name'); p.add_argument('hp', type=int)
    p.add_argument('--group', help='NPCs in one group share an initiative card')
    p.add_argument('--ally', action='store_true')
    p = sub.add_parser('add-monster'); p.add_argument('name'); p.add_argument('--label')
    p.add_argument('--attacks-from', help='Use another monster\'s attack table')
    p.add_argument('--ferocity', type=int); p.add_argument('--hp', type=int)
    p = sub.add_parser('initiative')
    p.add_argument('--card', action='append', default=[], metavar='NAME=N',
                   help='Fix a card (surprise attack, failed ambush)')
    p = sub.add_parser('attack'); p.add_argument('name')
    p.add_argument('--attack', type=int, help='Choose 1-6 instead of rolling')
    p = sub.add_parser('hp'); p.add_argument('name'); p.add_argument('delta', type=int)
    p = sub.add_parser('condition'); p.add_argument('name')
    p.add_argument('op', choices=['add', 'remove']); p.add_argument('condition')
    args = parser.parse_args(argv)

    m = DragonbaneCombat()
    try:
        if args.action in ('header', 'status'):
            print(m.header())
            return
        if args.action == 'start':
            out = m.start()
        elif args.action == 'add-pc':
            out = m.add_pc()
        elif args.action == 'add-enemy':
            out = m.add_enemy(args.name, args.hp, args.group,
                              'ally' if args.ally else 'enemy')
        elif args.action == 'add-monster':
            out = m.add_monster(args.name, args.label, args.ferocity, args.hp,
                                args.attacks_from)
        elif args.action == 'initiative':
            out = m.initiative(_chosen(args.card))
        elif args.action == 'next-turn':
            out = m.next_turn()
        elif args.action == 'attack':
            out = m.attack(args.name, args.attack)
        elif args.action == 'hp':
            out = m.modify_hp(args.name, args.delta)
        elif args.action == 'condition':
            out = m.set_condition(args.name, args.op, args.condition)
        else:
            out = m.end()
        if out is None:
            raise ValueError("combatant not found")
    except ValueError as e:
        sys.exit(emit_error(e, json_mode))

    if json_mode:
        emit(out, json_mode=True)
    elif args.action == 'attack':
        how = (m.terms.ui('rolled', rolled=out['rolled'], number=out['d6']) if out['rolled']
               else m.terms.ui('chosen', number=out['d6']))
        print(f"⚔ {out['monster']} ({how}) {out['name']}\n{out['text']}\n"
              f"{m.terms.ui('auto_hit')}")
    elif args.action == 'end':
        print(json.dumps(out, indent=2, ensure_ascii=False))
    else:
        print(m.header())
