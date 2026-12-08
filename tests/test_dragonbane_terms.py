"""The book's own words: accepted as input, written on sheets and shown to the
player, while saved keys stay English. All terms here are invented.
"""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from lib.roll_under import RollUnder, describe, parse_die

ROOT = Path(__file__).parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "dragonbane"
TERMS = {
    "attributes": {"AGL": "NIM", "CON": "GRIT"},
    "conditions": {"dazed": "Woozy", "scared": "Jumpy"},
    "coins": {"silver": "moon"},
    "dice": {"letter": "K", "dragon": "jackpot", "demon": "bust"},
    "session_questions": ["Did you turn up?"],
    "ui": {"success": "NAILED", "failure": "FLUFFED", "value": "score", "hp": "Health"},
}


@pytest.fixture
def world(tmp_path):
    campaign = tmp_path / "world-state" / "campaigns" / "dragonbane"
    campaign.mkdir(parents=True)
    (tmp_path / "world-state" / "active-campaign.txt").write_text("dragonbane")
    rules = json.loads((FIXTURES / "ruleset.json").read_text())
    (campaign / "ruleset.json").write_text(json.dumps({**rules, "terms": TERMS}))
    shutil.copy(FIXTURES / "pip.json", campaign / "character.json")
    return tmp_path / "world-state"


def _sheet(world):
    return json.loads((world / "campaigns/dragonbane/character.json").read_text())


def test_attribute_term_or_id_is_accepted_and_the_term_is_shown(world):
    rolls = RollUnder(str(world))
    for word in ("nim", "AGL"):
        result = rolls.check(attribute=word, faces=[3])
        assert result['attribute'] == "AGL" and result['modifier'] == 17
        assert result['label'] == "NIM"
    assert "NIM · score 17" in describe(result, rolls.terms)
    assert "NAILED" in describe(result, rolls.terms)


def test_a_pushed_condition_is_written_in_the_books_words(world):
    rolls = RollUnder(str(world))
    rolls.check(attribute="STR", faces=[15])
    rolls.push("Pip Larkspur", "dazed", faces=[16])
    assert _sheet(world)["conditions"] == ["Woozy"]
    result = rolls.check(skill="Tiptoe", faces=[2, 9])
    assert result['banes'] == ["Woozy"]
    assert "Tiptoe (NIM)" in describe(result, rolls.terms)


def test_the_books_coin_and_dice_words(world):
    rolls = RollUnder(str(world))
    assert rolls.coin("moon", 2) == {'character': "Pip Larkspur", 'coin': "moon", 'now': 7}
    assert _sheet(world)["silver"] == 7
    assert parse_die("Jackpot", rolls.terms) == 1 and parse_die("bust", rolls.terms) == 20
    assert rolls.session_end()['questions'] == ["Did you turn up?"]


def test_status_line_uses_the_terms(tmp_path, world):
    (tmp_path / "tools").mkdir()
    shutil.copy(ROOT / "tools/gm-statusline.sh", tmp_path / "tools")
    done = subprocess.run(["bash", str(tmp_path / "tools/gm-statusline.sh")],
                          input="{}", capture_output=True, text=True, check=True)
    out = re.sub(r"\x1b\[[0-9;]*m", "", done.stdout)
    assert "Health ██████████ 15/15" in out and "5 moon" in out
