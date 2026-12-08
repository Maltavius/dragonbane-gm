#!/usr/bin/env python3
"""
Dragonbane combat on top of the persisted combat state.

Initiative is a deck of cards 1-10, redrawn every round, lowest first. A monster
draws one card per point of ferocity. On their turn a character or NPC may wait:
swap cards with a later one. The heroic ability that keeps a card costs WP and is
declared before the next draw. A reaction uses up a turn still to come. Monster attacks come from its D6 table,
hit automatically and never repeat twice in a row. The PC's HP stays on the
character sheet; combat state only points at it.
"""

import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).parent))

from combat_manager import CombatManager
from dice import DiceRoller
from roll_under import RollUnder
from world_kit import WorldKit

CARDS = range(1, 11)
KEEP_WP = 1
_roller = DiceRoller()


class DragonbaneCombat(CombatManager):
    def __init__(self, world_state_dir: str = None):
        super().__init__(world_state_dir)
        self.world_state_dir = world_state_dir
        self.terms = WorldKit(world_state_dir).terms()

    def start(self) -> Dict[str, Any]:
        data = super().start()
        data['turns'] = []
        data.pop('keep', None)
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
        # A card kept from last round counts only once a new round has begun.
        kept, wanted = data.get('keep') or {}, dict(chosen or {})
        if kept and data.get('round', 1) > kept['round']:
            for name, card in data.pop('keep')['cards'].items():
                unit = next((u for k, u in units.items() if name in u['names']), None)
                if unit and not any(n in wanted for n in unit['names']):
                    wanted[name] = [card]
        for name, cards in wanted.items():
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
            turn = data['turns'][index]
            if any(self._standing(self._find(data, n)) and n not in turn.get('acted', [])
                   for n in turn['names']):
                data['turn_index'] = index
                self._save(data)
                return data

    def _later_turn(self, data: Dict[str, Any], name: str,
                    card: int = None) -> int:
        """The index of `name`'s turn after the current one; a monster with several
        needs `card`."""
        if not data.get('turns'):
            raise ValueError("draw initiative first")
        found = self._find(data, name)
        if found is None:
            raise ValueError(f"'{name}' is not in the fight")
        name = found['name']
        now = data['turn_index']
        if name in data['turns'][now]['names'] and card in (None, data['turns'][now]['card']):
            raise ValueError(f"it is {name}'s turn")
        later = [i for i, turn in enumerate(data['turns'])
                 if i > now and name in turn['names'] and name not in turn.get('acted', [])
                 and card in (None, turn['card'])]
        if not later:
            raise ValueError(f"{name} has no turn left this round"
                             + (f" with card {card}" if card else ""))
        if len(later) > 1:
            cards = ', '.join(str(data['turns'][i]['card']) for i in later)
            raise ValueError(f"{name} has several turns left - choose --card {cards}")
        return later[0]

    def wait(self, name: str, card: int = None) -> Dict[str, Any]:
        """Whoever has the turn swaps cards, and so places, with `name`, who acts
        later and cannot refuse. For the start of a turn, before anything is done."""
        data = self._load()
        other = self._later_turn(data, name, card)
        now = data['turn_index']
        mine, theirs = data['turns'][now], data['turns'][other]
        if any((self._find(data, n) or {}).get('monster') for n in mine['names']):
            raise ValueError("a monster never waits")
        if mine.get('waited'):
            raise ValueError("they have already waited this round")
        if theirs.get('waited'):
            raise ValueError(f"{name} has waited this round and cannot be swapped with")
        if theirs.get('acted'):
            raise ValueError(f"{name}'s turn has already been used")
        if not any(self._standing(self._find(data, n)) for n in theirs['names']):
            raise ValueError(f"{name} is down")
        mine['waited'] = True
        mine['card'], theirs['card'] = theirs['card'], mine['card']
        data['turns'][now], data['turns'][other] = theirs, mine
        self._save(data)
        return data

    def react(self, name: str, card: int = None) -> Dict[str, Any]:
        """A reaction (parry, dodge) uses up `name`'s turn still to come."""
        data = self._load()
        turn = data['turns'][self._later_turn(data, name, card)]
        turn.setdefault('acted', []).append(self._find(data, name)['name'])
        self._save(data)
        return data

    def keep(self, name: str) -> Dict[str, Any]:
        """Keep the card now held instead of drawing one next round (the heroic
        ability). Declared before the new cards are drawn; the WP is paid at once."""
        data = self._load()
        if not data.get('turns'):
            raise ValueError("there is no card to keep until initiative is drawn")
        found = self._find(data, name)
        if found is None:
            raise ValueError(f"'{name}' is not in the fight")
        if found.get('monster'):
            raise ValueError("a monster has no heroic abilities")
        name = found['name']
        card = next(t['card'] for t in data['turns'] if name in t['names'])
        kept = data.get('keep') or {'round': data.get('round', 1), 'cards': {}}
        if name in kept['cards']:
            raise ValueError(f"{name} is already keeping card {card}")
        paid = self._pay(name, found.get('side') == 'pc')
        kept['cards'][name] = card
        data['keep'] = kept
        self._save(data)
        return {'name': name, 'card': card, 'wp': paid}

    def _pay(self, name: str, pc: bool) -> Optional[str]:
        """Take the WP from the sheet; None for an NPC without one (the GM counts)."""
        if not pc:
            npc = (self.json_ops.load_json('npcs.json') or {}).get(name) or {}
            if not (npc.get('is_party_member') and npc.get('character_sheet')):
                return None
        sheet = RollUnder(self.world_state_dir, member=None if pc else name)
        wp = sheet._pc().get('wp') or {}
        if wp.get('current', 0) < KEEP_WP:
            raise ValueError(f"{name} has no {self.terms.ui('wp')} left for it")
        left = wp['current'] - KEEP_WP
        sheet._update_sheet(wp={**wp, 'current': left})
        return f"{left}/{wp.get('max')}"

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
            names = ', '.join(f"{n} ✓" if n in turn.get('acted', []) else n
                              for n in turn['names'])
            mark = ' ⇄' if turn.get('waited') else ''
            if any(n in (data.get('keep') or {}).get('cards', {}) for n in turn['names']):
                mark += ' ↻'
            lines.append(f"{marker} {turn['card']:>2}  {names}{mark}")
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
    for name, text in (('wait', 'Swap cards: whoever has the turn takes this one\'s place'),
                       ('react', 'A parry or dodge uses up this one\'s coming turn')):
        p = sub.add_parser(name, help=text); p.add_argument('name')
        p.add_argument('--card', type=int, help='Which turn, for a monster with several')
    sub.add_parser('keep', help='Keep this card next round, for 1 WP').add_argument('name')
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
        elif args.action == 'wait':
            out = m.wait(args.name, args.card)
        elif args.action == 'react':
            out = m.react(args.name, args.card)
        elif args.action == 'keep':
            out = m.keep(args.name)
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
    elif args.action == 'keep':
        paid = f" · {m.terms.ui('wp')} {out['wp']}" if out['wp'] else ""
        print(f"↻ {out['name']}: {out['card']}{paid}")
    elif args.action == 'end':
        print(json.dumps(out, indent=2, ensure_ascii=False))
    else:
        print(m.header())
