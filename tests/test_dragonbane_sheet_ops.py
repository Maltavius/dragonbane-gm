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
        {"Nib": {"is_party_member": True, "character_sheet": SHEET}}))
    return str(tmp_path)


def _nib(world):
    return json.loads((Path(world) / "campaigns/dod/npcs.json").read_text())["Nib"]


def test_coins_and_wp_stay_in_range(world):
    rolls = RollUnder(world, member="Nib")
    rolls.coin("silver", -2)
    rolls.coin("gold", 4)
    rolls.willpower(99)
    sheet = _nib(world)["character_sheet"]
    assert (sheet["silver"], sheet["gold"], sheet["wp"]["current"]) == (1, 4, 10)
    with pytest.raises(ValueError, match="not enough"):
        rolls.coin("sc", -5)
    with pytest.raises(ValueError, match="not enough"):
        rolls.willpower(-11)


def test_three_successes_bring_a_companion_back(world):
    for _ in range(3):
        result = RollUnder(world, member="Nib").death_roll(faces=[5])
    sheet = _nib(world)["character_sheet"]
    assert sheet["hp"]["current"] == result["recovered"] > 0
    assert sheet["death_rolls"] == {"successes": 0, "failures": 0}


def test_three_failures_kill_a_companion(world):
    RollUnder(world, member="Nib").death_roll(faces=[20])
    RollUnder(world, member="Nib").death_roll(faces=[15])
    nib = _nib(world)
    assert nib["status"] == "dead" and not nib["is_party_member"]


def test_damage_at_zero_counts_and_healing_clears(world):
    npcs = NPCManager(world)
    npcs.update_npc_hp("Nib", -3)
    assert _nib(world)["character_sheet"]["death_rolls"]["failures"] == 1
    npcs.update_npc_hp("Nib", 4)
    assert _nib(world)["character_sheet"]["death_rolls"]["failures"] == 0


@pytest.mark.parametrize("advantage", [-1, 0, 1])
def test_hidden_roll_shows_only_a_code(world, advantage):
    codes = {RollUnder(world).hidden(10, advantage) for _ in range(40)}
    assert all(re.fullmatch(r"\d[ABCD]", c) for c in codes)


GEAR = {"weapons": {"Stick": {"grip": "1h", "damage": "D6", "features": []}},
        "armor": {"Hide armour": {"name": "Hide", "rating": 1, "bane_on": []},
                  "Plate": {"name": "Plate", "rating": 6, "bane_on": ["Sneaking"]}},
        "helmets": {"Pot": {"name": "Pot", "rating": 1, "bane_on": []}},
        "aliases": {"Cudgel": "Stick"}}


@pytest.fixture
def outfitter(world, tmp_path):
    data = tmp_path / "gear.json"
    data.write_text(json.dumps(GEAR))
    return lambda: RollUnder(world, member="Nib", data_file=data)


def test_equip_moves_gear_between_pack_and_body(world, outfitter):
    outfitter().equip("hide")
    outfitter().equip("Plate")
    outfitter().equip("Pot")
    sheet = _nib(world)["character_sheet"]
    assert sheet["armor"]["name"] == "Plate" and sheet["helmet"]["name"] == "Pot"
    assert sheet["equipment"] == ["Hide"]
    assert outfitter().equip("Hide")["from_pack"]
    assert _nib(world)["character_sheet"]["equipment"] == ["Plate"]


def test_equip_takes_the_table_key_or_the_name_on_the_sheet(world, outfitter):
    for wanted in ("Hide armour", "Hide"):
        assert outfitter().equip(wanted)["armor"] == "Hide"


def test_only_three_weapons_at_hand(world, outfitter):
    for _ in range(3):
        outfitter().equip("Cudgel")
    with pytest.raises(ValueError, match="three"):
        outfitter().equip("Stick")
    outfitter().unequip("stick", drop=True)
    sheet = _nib(world)["character_sheet"]
    assert len(sheet["weapons"]) == 2 and sheet["equipment"] == []


def test_a_changed_piece_keeps_its_stats_in_the_pack(world, outfitter):
    outfitter().equip("Stick")
    npcs_file = Path(world) / "campaigns/dod/npcs.json"
    npcs = json.loads(npcs_file.read_text())
    npcs["Nib"]["character_sheet"]["weapons"][0]["damage"] = "D10"
    npcs_file.write_text(json.dumps(npcs))
    outfitter().unequip("Stick")
    outfitter().equip("Stick")
    assert _nib(world)["character_sheet"]["weapons"][0]["damage"] == "D10"


def test_unknown_gear_changes_nothing(world, outfitter):
    before = _nib(world)
    with pytest.raises(ValueError, match="not a weapon"):
        outfitter().equip("Banana")
    with pytest.raises(ValueError, match="neither"):
        outfitter().unequip("Stick")
    assert _nib(world) == before


def test_stored_stats_are_forgotten_once_the_piece_leaves_the_pack(world, outfitter):
    npcs_file = Path(world) / "campaigns/dod/npcs.json"
    outfitter().equip("Stick")
    npcs = json.loads(npcs_file.read_text())
    npcs["Nib"]["character_sheet"]["weapons"][0]["damage"] = "D10"
    npcs_file.write_text(json.dumps(npcs))
    outfitter().unequip("Stick")
    NPCManager(world).update_npc_equipment("Nib", "remove", "Stick")
    outfitter().equip("Stick")
    assert _nib(world)["character_sheet"]["weapons"][0]["damage"] == "D6"


def test_holding_and_focus(world):
    camp = Path(world) / "campaigns/dod"
    sheet = {**SHEET, "weapons": [{"name": "Pan", "grip": "1h"}, {"name": "Lid", "grip": "1h"},
                                  {"name": "Oar", "grip": "2h"}]}
    (camp / "npcs.json").write_text(json.dumps(
        {"Nib": {"is_party_member": True, "character_sheet": sheet}}))
    (camp / "character.json").write_text(json.dumps({"name": "Zubbin"}))
    (camp / "campaign-overview.json").write_text('{"current_character": "Zubbin"}')
    nib = RollUnder(world, member="Nib")
    assert nib.hold(["pan", "lid"])["holding"] == "Pan, Lid"
    with pytest.raises(ValueError, match="two hands"):
        nib.hold(["Oar", "Pan"])
    with pytest.raises(ValueError, match="equip it first"):
        nib.hold(["Sword"])
    nib.hold([])
    assert _nib(world)["character_sheet"]["holding"] == []
    assert RollUnder(world).focus("nib")["status_line"] == "Nib"
    assert RollUnder(world).focus()["status_line"] == "Zubbin"
    with pytest.raises(ValueError, match="neither"):
        RollUnder(world).focus("Nobody")
