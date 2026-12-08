"""Treasure cards, with invented cards and words."""
import json
import random
import shutil
from pathlib import Path

import pytest

from lib.dragonbane_treasure import Treasure, coin_value

ROOT = Path(__file__).parent.parent
WORDS = {"value": "WORTH", "gold": "suns", "silver": "moons", "copper": "pips"}


@pytest.mark.parametrize("text, expected", [
    ("WORTH D6 pips", ("copper", 1, 6, 1)),
    ("WORTH 4D6 × 10 moons", ("silver", 4, 6, 10)),
    ("worth 2T8 suns", ("gold", 2, 8, 1)),
    ("Roll D6 for its name.", None),
    ("WORTH more than you think", None),
])
def test_only_a_stated_coin_value_is_money(text, expected):
    assert coin_value(text, WORDS) == expected


@pytest.fixture
def camp(tmp_path):
    camp = tmp_path / "campaigns/dod"
    camp.mkdir(parents=True)
    (tmp_path / "active-campaign.txt").write_text("dod")
    rules = json.loads((ROOT / "tests/fixtures/dragonbane/ruleset.json").read_text())
    rules["layout"] = {"treasure": WORDS}
    (camp / "ruleset.json").write_text(json.dumps(rules))
    (camp / "campaign-overview.json").write_text('{"current_character": "Zubbin"}')
    (camp / "character.json").write_text(json.dumps({"name": "Zubbin", "silver": 1}))
    (camp / "treasures.json").write_text(json.dumps(
        [{"name": "Purse", "text": "WORTH 2D6 × 5 moons", "page": 1},
         {"name": "Eel", "text": "It bites.", "page": 1}]))
    return camp


def _draw(camp, monkeypatch, faces, **kwargs):
    queue = list(faces)
    monkeypatch.setattr(random, "randint", lambda low, high: queue.pop(0))
    return Treasure(str(camp.parent.parent)).draw(**kwargs)["cards"]


def _silver(camp):
    return json.loads((camp / "character.json").read_text())["silver"]


def test_coins_are_rolled_and_saved_and_the_card_goes_back(camp, monkeypatch):
    cards = _draw(camp, monkeypatch, [1, 2, 3, 1, 1, 1], count=2)
    assert [c["amount"] for c in cards] == [25, 10]
    assert _silver(camp) == 36


def test_other_cards_are_only_shown(camp, monkeypatch):
    cards = _draw(camp, monkeypatch, [2])
    assert cards == [{"name": "Eel", "text": "It bites.", "page": 1}]
    assert _silver(camp) == 1


def test_the_players_own_dice(camp, monkeypatch):
    assert _draw(camp, monkeypatch, [1], total=7)[0]["amount"] == 35
    with pytest.raises(ValueError, match="cannot give"):
        _draw(camp, monkeypatch, [1], total=13)
    _draw(camp, monkeypatch, [1], total=2, save=False)
    assert _silver(camp) == 36
