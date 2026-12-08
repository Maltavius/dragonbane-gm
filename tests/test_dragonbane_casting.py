"""Casting, preparing and learning, with invented spells."""
import json
import shutil
from pathlib import Path

import pytest

from lib.dragonbane_casting import Casting

ROOT = Path(__file__).parent.parent


def _spell(name, school="Hexing", graded=False, trick=False, time="Action"):
    return {"name": name, "school": school, "graded": graded, "trick": trick,
            "level": 0 if trick else 1, "time": time, "requirement": None}


SPELLS = [_spell("Mud eye", graded=True), _spell("Soot veil"), _spell("Duck", time="Reaction"),
          _spell("Wet socks", "Anything"), _spell("Elsewhere", "Humming"),
          _spell("Blink", trick=True), _spell("Squeak", trick=True)]

SHEET = {"name": "Zubbin", "stats": {"INT": 10, "CON": 10, "WIL": 10}, "conditions": [],
         "hp": {"current": 10, "max": 10}, "wp": {"current": 10, "max": 10},
         "skills": {}, "secondary_skills": {"Hexing": {"value": 12, "attribute": "INT"}},
         "weapons": [], "armor": None, "helmet": None, "improvement_marks": {},
         "magic": {"known": ["Mud eye", "Soot veil", "Wet socks", "Duck"],
                   "prepared": ["Mud eye", "Wet socks"], "tricks": ["Blink"]}}


@pytest.fixture
def camp(tmp_path):
    camp = tmp_path / "campaigns/dod"
    camp.mkdir(parents=True)
    (tmp_path / "active-campaign.txt").write_text("dod")
    rules = json.loads((ROOT / "tests/fixtures/dragonbane/ruleset.json").read_text())
    rules["layout"] = {"spells": {"any_school": "Anything", "reactive": "Reaction"}}
    rules["magic_mishaps"] = True
    (camp / "ruleset.json").write_text(json.dumps(rules))
    (camp / "campaign-overview.json").write_text('{"current_character": "Zubbin"}')
    (camp / "spells.json").write_text(json.dumps({"spells": SPELLS, "mishaps": ["Oops"] * 20}))
    _write(camp, SHEET)
    return camp


def _write(camp, sheet):
    (camp / "character.json").write_text(json.dumps(sheet))


def _sheet(camp):
    return json.loads((camp / "character.json").read_text())


def _casting(camp):
    # Never the user's own gear tables.
    return Casting(str(camp.parent.parent), data_file=camp / "gear.json")


def test_wp_follow_the_grade_and_are_paid_on_a_failure(camp):
    result = _casting(camp).cast("mud eye", grade=3, faces=[15])
    assert not result["roll"]["success"]
    assert (result["cost"], _sheet(camp)["wp"]["current"]) == (6, 4)
    assert _casting(camp).cast("Wet socks", faces=[3])["cost"] == 2
    with pytest.raises(ValueError, match="no power grades"):
        _casting(camp).cast("Wet socks", grade=2)
    with pytest.raises(ValueError, match="not enough WP"):
        _casting(camp).cast("Mud eye", grade=2)


def test_a_trick_costs_one_and_needs_no_roll(camp):
    result = _casting(camp).cast("blink")
    assert result["roll"] is None and _sheet(camp)["wp"]["current"] == 9


def test_only_known_and_prepared_spells(camp):
    with pytest.raises(ValueError, match="does not know"):
        _casting(camp).cast("Squeak")
    with pytest.raises(ValueError, match="not prepared"):
        _casting(camp).cast("Soot veil")
    assert _casting(camp).cast("Soot veil", from_book=True, faces=[3])["roll"]["success"]
    with pytest.raises(ValueError, match="reactive"):
        _casting(camp).cast("Duck", from_book=True)


def test_metal_in_hand_stops_magic_and_unmarked_items_are_named(camp):
    _write(camp, {**SHEET, "weapons": [{"name": "Pan", "metal": True}]})
    with pytest.raises(ValueError, match="metal stops magic: put away Pan"):
        _casting(camp).cast("Blink")
    _write(camp, {**SHEET, "weapons": [{"name": "Stick", "metal": False}, {"name": "Thing"}]})
    assert _casting(camp).cast("Blink")["metal_unknown"] == ["Thing"]


def test_the_gear_tables_say_what_is_metal(camp):
    (camp / "gear.json").write_text(json.dumps(
        {"weapons": {"Pan": {"metal": True}, "Stick": {"metal": False}}}))
    _write(camp, {**SHEET, "weapons": [{"name": "Pan"}]})
    with pytest.raises(ValueError, match="put away Pan"):
        _casting(camp).cast("Blink")
    _write(camp, {**SHEET, "weapons": [{"name": "Stick"}]})
    assert _casting(camp).cast("Blink")["metal_unknown"] == []


def test_a_preview_costs_nothing(camp):
    _casting(camp).cast("Mud eye", preview=True)
    assert _sheet(camp)["wp"]["current"] == 10


def test_a_dragon_can_make_the_spell_free_once(camp):
    result = _casting(camp).cast("Mud eye", grade=2, faces=[1])
    assert result["dragon_choices"]
    assert _casting(camp).refund()["wp"] == 10
    with pytest.raises(ValueError, match="no cast"):
        _casting(camp).refund()


def test_no_refund_without_a_dragon(camp):
    _casting(camp).cast("Mud eye", faces=[4])
    with pytest.raises(ValueError, match="only a dragon"):
        _casting(camp).refund()


def test_a_demon_rolls_a_mishap(camp):
    assert _casting(camp).cast("Mud eye", faces=[20])["mishap"]["text"] == "Oops"


def test_power_from_the_body_costs_hp_and_the_rest_is_lost(camp):
    with pytest.raises(ValueError, match="0 or 1 WP"):
        _casting(camp).cast("Mud eye", body_die=6)
    _write(camp, {**SHEET, "wp": {"current": 1, "max": 10}})
    result = _casting(camp).cast("Mud eye", body_die=6, body_roll=5, faces=[3])
    assert (result["wp"], result["hp"]) == (0, 5)
    assert _sheet(camp)["hp"]["current"] == 5


def test_a_companion_pays_from_their_own_sheet(camp):
    sheet = {**SHEET, "wp": {"current": 0, "max": 10}}
    (camp / "npcs.json").write_text(json.dumps(
        {"Nib": {"is_party_member": True, "character_sheet": sheet}}))
    result = Casting(str(camp.parent.parent), member="Nib").cast(
        "Mud eye", body_die=6, body_roll=4, faces=[3])
    assert (result["wp"], result["hp"]) == (0, 6)
    nib = json.loads((camp / "npcs.json").read_text())["Nib"]["character_sheet"]
    assert nib["hp"]["current"] == 6 and _sheet(camp)["wp"]["current"] == 10


def test_preparing_is_limited_by_the_base_chance(camp):
    assert _casting(camp).prepare(["soot veil", "mud eye"])["prepared"] == ["Soot veil", "Mud eye"]
    _write(camp, {**SHEET, "stats": {**SHEET["stats"], "INT": 5}})
    with pytest.raises(ValueError, match="at most 2"):
        _casting(camp).prepare(["Soot veil", "Mud eye", "Wet socks"])
    with pytest.raises(ValueError, match="not learnt"):
        _casting(camp).prepare(["Blink"])


def test_a_trick_is_learnt_at_once_and_a_spell_after_the_session(camp):
    assert _casting(camp).learn("Squeak")["learnt"]
    sheet = _sheet(camp)
    sheet["magic"]["known"].remove("Soot veil")
    _write(camp, sheet)
    with pytest.raises(ValueError, match="not trained"):
        _casting(camp).learn("Elsewhere", "teacher")
    assert not _casting(camp).learn("Soot veil", "teacher")["learnt"]
    with pytest.raises(ValueError, match="improvement mark"):
        _casting(camp).study("soot veil")
    sheet = _sheet(camp)
    sheet["improvement_marks"] = {"Hexing": True}
    _write(camp, sheet)
    assert _casting(camp).study("soot veil", faces=[2, 3])["learnt"]
    sheet = _sheet(camp)
    assert "Soot veil" in sheet["magic"]["known"] and not sheet["improvement_marks"].get("Hexing")
