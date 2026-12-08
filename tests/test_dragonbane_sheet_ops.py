"""Coins, WP, companion death rolls and hidden rolls on a roll-under campaign."""
import json
import re
import shutil
from pathlib import Path

import pytest

from lib.npc_manager import NPCManager
from lib.roll_under import RollUnder

ROOT = Path(__file__).parent.parent
SHEET = {"stats": {"CON": 10}, "hp": {"current": 0, "max": 11}, "wp": {"current": 5, "max": 10},
         "silver": 3, "conditions": [], "death_rolls": {"successes": 0, "failures": 0}}


@pytest.fixture
def world(tmp_path):
    camp = tmp_path / "campaigns/dod"
    camp.mkdir(parents=True)
    (tmp_path / "active-campaign.txt").write_text("dod")
    shutil.copy(ROOT / "tests/fixtures/dragonbane/ruleset.json", camp)
    (camp / "campaign-overview.json").write_text("{}")
    (camp / "npcs.json").write_text(json.dumps(
        {"Urd": {"is_party_member": True, "character_sheet": SHEET}}))
    return str(tmp_path)


def _urd(world):
    return json.loads((Path(world) / "campaigns/dod/npcs.json").read_text())["Urd"]


def test_coins_and_wp_stay_in_range(world):
    rolls = RollUnder(world, member="Urd")
    rolls.coin("silver", -2)
    rolls.coin("gold", 4)
    rolls.willpower(99)
    sheet = _urd(world)["character_sheet"]
    assert (sheet["silver"], sheet["gold"], sheet["wp"]["current"]) == (1, 4, 10)
    with pytest.raises(ValueError, match="not enough"):
        rolls.coin("sc", -5)
    with pytest.raises(ValueError, match="not enough"):
        rolls.willpower(-11)


def test_three_successes_bring_a_companion_back(world):
    for _ in range(3):
        result = RollUnder(world, member="Urd").death_roll(faces=[5])
    sheet = _urd(world)["character_sheet"]
    assert sheet["hp"]["current"] == result["recovered"] > 0
    assert sheet["death_rolls"] == {"successes": 0, "failures": 0}


def test_three_failures_kill_a_companion(world):
    RollUnder(world, member="Urd").death_roll(faces=[20])
    RollUnder(world, member="Urd").death_roll(faces=[15])
    urd = _urd(world)
    assert urd["status"] == "dead" and not urd["is_party_member"]


def test_damage_at_zero_counts_and_healing_clears(world):
    npcs = NPCManager(world)
    npcs.update_npc_hp("Urd", -3)
    assert _urd(world)["character_sheet"]["death_rolls"]["failures"] == 1
    npcs.update_npc_hp("Urd", 4)
    assert _urd(world)["character_sheet"]["death_rolls"]["failures"] == 0


@pytest.mark.parametrize("advantage", [-1, 0, 1])
def test_hidden_roll_shows_only_a_code(world, advantage):
    codes = {RollUnder(world).hidden(10, advantage) for _ in range(40)}
    assert all(re.fullmatch(r"\d[ABCD]", c) for c in codes)
