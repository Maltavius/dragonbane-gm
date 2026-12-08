"""Shifts, rests and lack of sleep."""
import json
import shutil
from pathlib import Path

import pytest

from lib.dragonbane_time import Clock

ROOT = Path(__file__).parent.parent
SHEET = {"name": "Pip", "hp": {"current": 2, "max": 20}, "wp": {"current": 1, "max": 20},
         "conditions": ["dazed", "angry"], "stats": {"CON": 10}}


@pytest.fixture
def world(tmp_path):
    camp = tmp_path / "campaigns/dod"
    camp.mkdir(parents=True)
    (tmp_path / "active-campaign.txt").write_text("dod")
    shutil.copy(ROOT / "tests/fixtures/dragonbane/ruleset.json", camp)
    (camp / "character.json").write_text(json.dumps(SHEET))
    (camp / "campaign-overview.json").write_text(json.dumps(
        {"time_of_day": "Morning", "current_date": "day 1"}))
    (camp / "npcs.json").write_text(json.dumps(
        {"Nib": {"is_party_member": True, "character_sheet": {**SHEET, "name": "Nib"}}}))
    (camp / "consequences.json").write_text(json.dumps({"active": [], "resolved": []}))
    return str(tmp_path)


def _read(world, name):
    return json.loads((Path(world) / "campaigns/dod" / name).read_text())


def _pc(world):
    return _read(world, "character.json")


def _edit(world, name, **fields):
    data = {**_read(world, name), **fields}
    (Path(world) / "campaigns/dod" / name).write_text(json.dumps(data))


def test_a_shift_is_twenty_four_stretches(world):
    Clock(world).advance(23, "stretch")
    assert Clock(world).now()["shift"] == "morning"
    report = Clock(world).advance(1, "stretch")
    assert (report["shifts_ended"], Clock(world).now()["shift"]) == (1, "day")
    assert _read(world, "campaign-overview.json")["time_of_day"] == "Day"
    assert _pc(world)["awake_shifts"] == 1
    assert any("new" in n.lower() for n in Clock(world).advance(3, "shift")["notes"])


def test_each_short_rest_once_per_shift(world):
    first = Clock(world).rest("round")["rested"][0]
    assert "wp" in first and "hp" not in first
    with pytest.raises(ValueError, match="already"):
        Clock(world).rest("round")
    Clock(world).rest("stretch", heal=["dazed"])
    sheet = _pc(world)
    assert 3 <= sheet["hp"]["current"] <= 8 and sheet["conditions"] == ["angry"]
    Clock(world).advance(1, "shift")
    Clock(world).rest("round")


def test_a_nursed_stretch_rest_rolls_two_dice(world):
    _edit(world, "campaign-overview.json", preferences={"player_rolls": True})
    asked = Clock(world).rest("stretch", care=["Pip"])
    assert asked["roll"] == {"HP": "2D6", "WP": "1D6"} and _pc(world)["hp"]["current"] == 2
    Clock(world).rest("stretch", care=["Pip"], hp_dice=[6, 5], wp_die=4)
    sheet = _pc(world)
    assert (sheet["hp"]["current"], sheet["wp"]["current"]) == (13, 5)


def test_a_long_rest_restores_the_resting_and_tires_the_watch(world):
    Clock(world).rest("shift", who=["Pip"])
    pip, nib = _pc(world), _read(world, "npcs.json")["Nib"]["character_sheet"]
    assert (pip["hp"]["current"], pip["wp"]["current"], pip["conditions"]) == (20, 20, [])
    assert (pip["awake_shifts"], nib["awake_shifts"]) == (0, 1)
    assert nib["hp"]["current"] == 2


def test_lack_of_sleep_stops_healing_and_drains_wp(world):
    _edit(world, "character.json", wp={"current": 20, "max": 20})
    assert any("Pip" in n for n in Clock(world).advance(3, "shift")["notes"])
    assert _pc(world)["wp"]["current"] == 20
    Clock(world).advance(1, "shift")
    assert 14 <= _pc(world)["wp"]["current"] <= 19
    with pytest.raises(ValueError, match="sleep"):
        Clock(world).rest("stretch", heal=["dazed"])
    assert "wp" not in Clock(world).rest("stretch")["rested"][0]


def test_nothing_changes_when_one_of_the_resters_may_not(world):
    npcs = _read(world, "npcs.json")
    npcs["Nib"]["character_sheet"]["hp"]["current"] = 0
    _edit(world, "npcs.json", **npcs)
    with pytest.raises(ValueError, match="0 HP"):
        Clock(world).rest("shift", who=["Pip", "Nib"])
    assert _pc(world) == SHEET


def test_time_written_by_hand_gives_the_rests_back(world):
    Clock(world).rest("round")
    Clock(world).sync()
    with pytest.raises(ValueError, match="already"):
        Clock(world).rest("round")
    _edit(world, "campaign-overview.json", current_date="day 2")
    Clock(world).sync()
    Clock(world).rest("round")
