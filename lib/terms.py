"""
The words of the user's own rulebook, for a roll-under campaign.

Code and saved keys use English ids. What the book calls things, in whatever
language, is the campaign's `ruleset.json` -> `terms`:

    "terms": {
      "attributes": {"STR": "...", ...},        # all optional, id -> book word
      "conditions": {"exhausted": "...", ...},
      "coins": {"gold": "...", "silver": "...", "copper": "..."},
      "dice": {"letter": "...", "dragon": "...", "demon": "..."},
      "items": {"backpack": "...", "ration": "...", "magic": "..."},
      "session_questions": ["..."],
      "ui": {"hp": "...", ...}                  # any key of UI below
    }

A missing term falls back to the English id or the default below. Input is
accepted as either the id or the term.
"""

from typing import Any, Dict, Iterable, List, Optional

from game_core import ROLL_UNDER_CONDITIONS

ATTRIBUTE_IDS = tuple(ROLL_UNDER_CONDITIONS.values())
COIN_IDS = ('gold', 'silver', 'copper')
REST_IDS = ('round', 'stretch', 'shift')
SHIFT_IDS = ('morning', 'day', 'evening', 'night')

DEFAULTS = {
    'coins': {'gold': 'gc', 'silver': 'sc', 'copper': 'cc'},
    'dice': {'letter': 'D', 'dragon': 'dragon', 'demon': 'demon'},
    'items': {'backpack': 'backpack', 'ration': 'ration', 'magic': 'Magic',
              'bandage': 'bandage'},
    'time': {i: i for i in REST_IDS + SHIFT_IDS},
}

# Every line the tools print about a roll-under campaign.
UI = {
    'value': 'value',
    'hp': 'HP',
    'wp': 'WP',
    'boon': 'Boon',
    'bane': 'Bane',
    'armor': 'Armor',
    'helmet': 'Helmet',
    'unnamed': 'unnamed',
    'dragon': 'DRAGON',
    'demon': 'DEMON',
    'success': 'SUCCESS',
    'failure': 'FAILURE',
    'net_boon': 'Net {n} boon',
    'net_bane': 'Net {n} bane',
    'net_even': 'Net: they cancel out',
    'opponent': 'Opponent',
    'pc_wins': 'the player character wins',
    'opponent_wins': 'the opponent wins',
    'tie': 'tie, roll again',
    'death_roll': 'Death roll',
    'tally': 'Successes {successes}/3 · failures {failures}/3',
    'dies': 'Three failures: the character dies. Run the Death Protocol.',
    'survives': '▲{n} HP: the character survives.',
    'roll_yourself': 'Your roll: {label} · value {value} (equal or under)',
    'preview_boon': 'BOON: roll {dice}D20, the LOWEST counts',
    'preview_bane': 'BANE: roll {dice}D20, the HIGHEST counts',
    'preview_plain': 'No boon or bane: roll 1D20',
    'preview_reply': "Answer with the result: a number, 'dragon' (1) or 'demon' (20).",
    'weakness': 'Weakness',
    'none': 'none',
    'struck': 'struck',
    'marks': 'Improvement marks',
    'unchanged': 'unchanged',
    'improvement': '{skill}: D20 {die} against {value} - {outcome}',
    'heroic': '{skill} is 18: choose a heroic ability',
    'marked': 'Already marked',
    'available': 'Can be marked',
    'no_questions': "(no session questions in terms - ask the rulebook's own)",
    'combat': 'COMBAT — round {round}',
    'no_combat': '(no active combat)',
    'ferocity': 'ferocity',
    'movement': 'movement',
    'rolled': 'D6: {rolled} → {number}',
    'chosen': 'chosen: {number}',
    'auto_hit': 'Hits automatically.',
    'load': 'Encumbrance',
    'overloaded': 'OVERLOADED: STR roll to move',
    'too_many_weapons': 'More than three weapons at hand',
    'unhurt': 'Unhurt',
    'wounded': 'Wounded',
    'badly_wounded': 'Badly wounded',
    'dying': 'Dying · death rolls {successes} successes / {failures} failures',
    'dead': 'Dead',
    'of_which_helmet': 'helmet',
    'at_hand': 'At hand',
    'at_zero': 'at 0 HP',
    'mishap': 'Mishap: {die} on the travel mishap table (rulebook, journeys)',
    'shortcut': 'A shortcut: twice the distance this shift',
    'starving': 'starving: nothing heals, 1 HP lost a day',
    'cold': 'chilled: nothing heals until warm',
    'sick': 'ill: nothing heals',
    'freezes_to_death': 'freezes to death',
    'resists': 'resists the disease',
    'infected': 'infected: falls ill after a day',
    'breaks_out': 'the disease breaks out',
    'recovers': 'beats the disease',
    'sickness_due': 'the day\'s roll against the disease is due',
    'light_out': '{name} goes out',
    'no_bandage': 'no bandage',
    'raw_meat': 'raw meat',
    'raw_plants': 'raw plants',
    'hunt_table': 'D6: {die} on the hunting table (rulebook, food in the wild), then the catch',
    'nothing_found': 'finds nothing',
    'still_raw': 'the food is still raw',
    'burnt_up': '{name} is used up',
    'poison_full': 'poisoned: full effect',
    'poison_limited': 'poisoned: limited effect',
    'cannot_act': 'cannot move or act this round',
    'shakes_off': 'can act this turn',
    'asleep': 'falls asleep for a shift',
    'poison_gone': 'the poison has run its course',
    'encounter': 'Encounter die D{sides}: {die}',
    'held_back': 'too loaded to march: drop gear, or stay',
    'not_eaten_companion': 'has not eaten today: the GM decides from the food at hand (eat --who, or --other)',
    'not_eaten': 'has not eaten today: a ration (gm-time.sh eat) or other food (eat --other)',
    'new_day': 'A new day began ({days}): write the date with gm-time.sh',
    'deprived': 'lacks sleep ({n} shifts awake): VP and conditions do not heal',
    'collapses': 'no VP left: collapses and sleeps at least a shift',
}


class Terms:
    def __init__(self, terms: Optional[Dict[str, Any]] = None):
        self.raw = terms if isinstance(terms, dict) else {}

    def _group(self, group: str) -> Dict[str, Any]:
        return {**DEFAULTS.get(group, {}), **(self.raw.get(group) or {})}

    def _find_id(self, group: str, ids: Iterable[str], text: str) -> Optional[str]:
        wanted = (text or '').strip().casefold()
        words = self._group(group)
        return next((i for i in ids if wanted in
                     (i.casefold(), str(words.get(i, i)).casefold())), None)

    def ui(self, key: str, **values) -> str:
        text = str((self.raw.get('ui') or {}).get(key) or UI[key])
        return text.format(**values) if values else text

    def attribute(self, ident: str) -> str:
        return self._group('attributes').get(ident, ident)

    def attribute_id(self, text: str) -> Optional[str]:
        return self._find_id('attributes', ATTRIBUTE_IDS, text)

    def condition(self, ident: str) -> str:
        """The word written on sheets and shown to the player."""
        return self._group('conditions').get(ident, ident)

    def condition_id(self, text: str) -> Optional[str]:
        return self._find_id('conditions', ROLL_UNDER_CONDITIONS, text)

    def condition_ids(self, held: Optional[Iterable[str]]) -> List[str]:
        """Ids of the roll-under conditions among `held`; others are ignored."""
        return [i for i in map(self.condition_id, held or []) if i]

    def condition_names(self) -> List[str]:
        return [self.condition(i) for i in ROLL_UNDER_CONDITIONS]

    def coin(self, ident: str) -> str:
        return self._group('coins')[ident]

    def coin_id(self, text: str) -> Optional[str]:
        return self._find_id('coins', COIN_IDS, text)

    def dice(self, key: str) -> str:
        return str(self._group('dice')[key])

    def item(self, key: str) -> str:
        return str(self._group('items')[key])

    def time(self, ident: str) -> str:
        return str(self._group('time')[ident])

    def rest_id(self, text: str) -> Optional[str]:
        return self._find_id('time', REST_IDS, text)

    def shift_id(self, text: str) -> Optional[str]:
        return self._find_id('time', SHIFT_IDS, text)

    def session_questions(self) -> List[str]:
        return list(self.raw.get('session_questions') or [])
