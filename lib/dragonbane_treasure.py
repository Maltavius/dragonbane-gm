#!/usr/bin/env python3
"""
Treasure cards from the user's own sheet of cards: read them into the campaign's
treasures.json and draw them.

A drawn card goes back into the deck, so nothing is tracked. A card that states a
value in coins is rolled and added to a sheet; any other card is shown for the GM
to resolve (it may be an item, a table to roll on, or something that bites).
The words the cards use come from `ruleset.json` -> `layout.treasure`:
{"value": <label before a value>, "gold"/"silver"/"copper": <coin word>}.
"""

import argparse
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

sys.path.insert(0, str(Path(__file__).parent))

from cli_output import emit, emit_error, strip_json_flag, wants_json
from dice import DiceRoller
from dragonbane_books import _campaign_layout, _join
from game_core import ROLL_UNDER_MODEL
from json_ops import JsonOperations
from roll_under import RollUnder

DECK = "treasures.json"
COINS = ("gold", "silver", "copper")
GRID = 4                 # cards are printed 4 x 4, fronts and backs
BACK_SIZE = 15           # only the back of a card has type this large
TINY = 3                 # the imprint along a card's edge
NAME_SIZE = 7.5
_roller = DiceRoller()


def read_cards(pdf_path: str) -> List[Dict[str, Any]]:
    """{name, text, page} for the front of every card."""
    import pdfplumber

    cards = []
    with pdfplumber.open(pdf_path) as pdf:
        for number, page in enumerate(pdf.pages, 1):
            width, height = page.width / GRID, page.height / GRID
            for row in range(GRID):
                for column in range(GRID):
                    cell = page.crop((column * width, row * height,
                                      (column + 1) * width, (row + 1) * height))
                    if any(c["size"] >= BACK_SIZE for c in cell.chars):
                        continue
                    body = cell.filter(lambda o: o.get("object_type") != "char"
                                       or o["size"] >= TINY)
                    lines = body.extract_text_lines(return_chars=True)
                    name = [l["text"] for l in lines if l["chars"][0]["size"] >= NAME_SIZE]
                    text = [l["text"] for l in lines if l["chars"][0]["size"] < NAME_SIZE]
                    if name:
                        cards.append({"name": _join(name).capitalize(), "text": _join(text),
                                      "page": number})
    return cards


def coin_value(text: str, words: Dict[str, str]):
    """(coin id, dice, sides, factor) for a card that is worth coins, else None."""
    label = words.get("value")
    if not label or not text.casefold().startswith(label.casefold()):
        return None
    rest = text[len(label):].strip()
    for coin in COINS:
        if not words.get(coin):
            continue
        found = re.fullmatch(rf"(\d*)\s*[TtDd](\d+)(?:\s*[×x*]\s*(\d+))?\s*{re.escape(words[coin])}",
                             rest, re.IGNORECASE)
        if found:
            return coin, int(found.group(1) or 1), int(found.group(2)), int(found.group(3) or 1)
    return None


class Treasure(RollUnder):
    def _words(self) -> Dict[str, str]:
        return (self.kit.ruleset.get("layout") or {}).get("treasure") or {}

    def draw(self, count: int = 1, total: int = None, save: bool = True) -> Dict[str, Any]:
        """Draw `count` cards. `total` is the player's own sum of the value dice
        (before any multiplier) and only works for a single card."""
        cards = self.players.json_ops.load_json(DECK) or []
        if not cards:
            raise ValueError("no treasures.json - read the cards in with "
                             "`gm-extract.sh write-treasure <pdf>`")
        if count < 1 or (total is not None and count != 1):
            raise ValueError("draw one or more cards; your own dice only for one")
        drawn = []
        for _ in range(count):
            card = dict(cards[_roller.roll(f"1d{len(cards)}")["total"] - 1])
            value = coin_value(card["text"], self._words())
            if value:
                coin, dice, sides, factor = value
                if total is not None and not dice <= total <= dice * sides:
                    raise ValueError(f"{dice}d{sides} cannot give {total}")
                rolled = total if total is not None else _roller.roll(f"{dice}d{sides}")["total"]
                card.update(coin=coin, amount=rolled * factor, saved=save)
                if save:
                    self.coin(coin, rolled * factor)
            drawn.append(card)
        return {"character": self._pc().get("name"), "cards": drawn}


def write_cards(pdf_path: str, world_state_dir: str = "world-state") -> Dict[str, Any]:
    """Read the card sheet into the campaign. Only counts are reported."""
    if not Path(pdf_path).is_file():
        raise ValueError(f"no such file: {pdf_path}")
    campaign, layout = _campaign_layout(world_state_dir)
    cards = read_cards(pdf_path)
    if not cards:
        raise ValueError("found no cards in the file")
    if not JsonOperations(str(campaign)).save_json(DECK, cards):
        raise ValueError(f"could not save {DECK}")
    words = layout.get("treasure") or {}
    return {"file": DECK, "cards": len(cards),
            "worth_coins": sum(bool(coin_value(c["text"], words)) for c in cards)}


def _text(result: Dict[str, Any], terms) -> str:
    lines = []
    for card in result["cards"]:
        lines.append(f"🃏 {card['name']}: {card['text']}")
        if "amount" in card:
            saved = f" → {result['character']}" if card["saved"] else ""
            lines.append(f"   {card['amount']} {terms.coin(card['coin'])}{saved}")
    return "\n".join(lines)


def main():
    json_mode = wants_json()
    parser = argparse.ArgumentParser(description="Dragonbane treasure cards")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("write", help="Read a card sheet into the campaign").add_argument("pdf")
    draw = sub.add_parser("treasure", help="Draw treasure cards")
    draw.add_argument("--count", type=int, default=1)
    draw.add_argument("--total", type=int, help="the player's own value dice, summed")
    draw.add_argument("--no-save", action="store_true", help="Do not add coins to a sheet")
    draw.add_argument("--member", help="A party companion, not the PC")
    args = parser.parse_args(strip_json_flag(sys.argv[1:]))
    try:
        if args.action == "write":
            result = write_cards(args.pdf)
            emit(result, f"{result['cards']} cards, {result['worth_coins']} worth coins "
                         f"-> {result['file']}", json_mode)
            return
        treasure = Treasure(member=args.member)
        if treasure.kit.resolution_model() != ROLL_UNDER_MODEL:
            raise ValueError(f"this campaign does not use {ROLL_UNDER_MODEL}")
        result = treasure.draw(args.count, args.total, not args.no_save)
    except ValueError as e:
        sys.exit(emit_error(e, json_mode))
    emit(result, _text(result, treasure.terms), json_mode)


if __name__ == "__main__":
    main()
