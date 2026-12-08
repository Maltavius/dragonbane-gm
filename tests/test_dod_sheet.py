"""Tests for the Drakar och Demoner character sheet and everything the dice read
from it, using the three filled-in sheets in tests/fixtures/dod/ and the shipped
ruleset template.
"""

import json
import os
import random
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from lib.roll_under import RollUnder, describe
from lib.game_core import marked_skills
from lib.schemas import validate_character
from lib.world_kit import WorldKit

ROOT = Path(__file__).parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "dod"
TEMPLATE = ROOT / "world-kits" / "drakar-och-demoner" / "ruleset.json"
FIGURES = ["aodhan", "makander", "orla"]


@pytest.fixture
def faces(monkeypatch):
    """Feed dice.py an exact sequence of die faces; returns the remaining queue."""
    queue = []

    def scripted(low, high):
        assert queue, "ran out of scripted die faces"
        face = queue.pop(0)
        assert low <= face <= high, f"scripted face {face} outside d{high}"
        return face

    monkeypatch.setattr(random, "randint", scripted)
    return queue


def _figure(slug):
    return json.loads((FIXTURES / f"{slug}.json").read_text(encoding="utf-8"))


def _world(tmp_path, slug="aodhan", **changes):
    world = tmp_path / "world-state"
    campaign = world / "campaigns" / "dod"
    campaign.mkdir(parents=True)
    (world / "active-campaign.txt").write_text("dod", encoding="utf-8")
    shutil.copy(TEMPLATE, campaign / "ruleset.json")
    (campaign / "character.json").write_text(
        json.dumps({**_figure(slug), **changes}), encoding="utf-8")
    return str(world)


def _sheet(world):
    path = Path(world) / "campaigns" / "dod" / "character.json"
    return json.loads(path.read_text(encoding="utf-8"))


# --- the template and the sheets -------------------------------------------------

def test_template_declares_all_thirty_skills(tmp_path):
    kit = WorldKit(_world(tmp_path))
    assert len(kit.skills()) == 30
    assert all(kit.skill_attribute(s) for s in kit.skills())
    assert [s for s in kit.skills() if kit.is_ranged_skill(s)] == ["Armborst", "Pilbåge", "Slunga"]
    assert kit.push_rolls() is True and kit.vitals() == ["hp", "vp"]


@pytest.mark.parametrize("slug", FIGURES)
def test_example_sheets_are_valid(tmp_path, slug):
    kit = WorldKit(_world(tmp_path, slug))
    sheet = _figure(slug)
    assert validate_character(sheet, kit) == (True, [])
    assert set(sheet["skills"]) == set(kit.skills())


@pytest.mark.parametrize("field,value,error", [
    ("stats", {"STY": 8}, "stats.FYS"),
    ("skills", {"Smyga": "10"}, "skills.Smyga"),
    ("secondary_skills", {"Elementalism": {"fv": 14}}, "secondary_skills.Elementalism"),
    ("rustning", {"namn": "Läder"}, "rustning"),
])
def test_a_malformed_sheet_is_reported(tmp_path, field, value, error):
    kit = WorldKit(_world(tmp_path))
    ok, errors = validate_character({**_figure("aodhan"), field: value}, kit)
    assert not ok and any(error in e for e in errors)


@pytest.mark.parametrize("slug", FIGURES)
def test_saving_a_sheet_keeps_every_field(tmp_path, slug):
    world = _world(tmp_path)
    sheet = _figure(slug)
    run = subprocess.run(
        [sys.executable, str(ROOT / "features/character-creation/save_character.py"),
         json.dumps(sheet)],
        capture_output=True, text=True, cwd=str(Path(world).parent),
        env={**os.environ, "GM_WORLD_STATE_BASE": world})
    assert run.returncode == 0, run.stdout + run.stderr
    saved = _sheet(world)
    assert {k: saved.get(k) for k in sheet} == sheet


# --- values from the sheet --------------------------------------------------------

def test_secondary_skill_brings_its_own_attribute(tmp_path, faces):
    rolls = RollUnder(_world(tmp_path, conditions=["Arg"]))
    faces.extend([3, 14])
    r = rolls.check(skill="elementalism")
    assert r['modifier'] == 14 and r['attribute'] == "INT" and r['banes'] == ["Arg"]
    assert r['success'] is True


def test_unknown_skill_is_an_error(tmp_path, faces):
    with pytest.raises(ValueError, match="says which attribute"):
        RollUnder(_world(tmp_path)).check(skill="Nekromanti")


def test_condition_hits_only_its_own_attribute(tmp_path, faces):
    rolls = RollUnder(_world(tmp_path, conditions=["Omtöcknad"]))
    faces.append(5)
    assert rolls.check(skill="Bestiologi")['banes'] == []


# --- armour, helmet, abilities ----------------------------------------------------

@pytest.mark.parametrize("skill", ["Smyga", "Undvika", "Hoppa & klättra"])
def test_armour_gives_a_bane_on_listed_skills(tmp_path, faces, skill):
    faces.extend([3, 17])
    r = RollUnder(_world(tmp_path, "makander")).check(skill=skill)
    assert r['die'] == 17 and r['banes'] == ["Rustning (Plåtrustning)"]


def test_armour_leaves_other_rolls_alone(tmp_path, faces):
    rolls = RollUnder(_world(tmp_path, "makander"))
    faces.extend([3, 3])
    assert rolls.check(skill="Svärd")['banes'] == []
    assert rolls.check(attribute="SMI")['banes'] == []


def test_condition_and_armour_stack(tmp_path, faces):
    rolls = RollUnder(_world(tmp_path, "makander", conditions=["Omtöcknad"]))
    faces.extend([3, 9, 15])
    r = rolls.check(skill="Smyga")
    assert r['advantage'] == -2 and r['die'] == 15 and not faces


HELMET = {"namn": "Tunnhjälm", "skyddsvarde": 2,
          "nackdel_pa": ["Upptäcka fara", "avståndsattacker"]}


def test_helmet_gives_a_bane_on_listed_and_ranged_skills(tmp_path, faces):
    rolls = RollUnder(_world(tmp_path, "orla", hjalm=HELMET))
    for skill in ("Upptäcka fara", "Pilbåge", "Slunga"):
        faces.extend([2, 9])
        assert rolls.check(skill=skill)['banes'] == ["Hjälm (Tunnhjälm)"], skill


def test_helmet_applies_to_a_thrown_weapon_only_when_marked(tmp_path, faces):
    rolls = RollUnder(_world(tmp_path, "orla", hjalm=HELMET))
    faces.append(2)
    assert rolls.check(skill="Kniv")['banes'] == []
    faces.extend([2, 9])
    assert rolls.check(skill="Kniv", ranged=True)['advantage'] == -1


def test_webbed_feet_give_a_boon_on_swimming(tmp_path, faces):
    faces.extend([15, 4])
    r = RollUnder(_world(tmp_path, "makander")).check(skill="Simma")
    assert r['boons'] == ["Simfötter"] and r['die'] == 4


def test_npc_rolls_ignore_the_sheet(tmp_path, faces):
    faces.append(3)
    r = RollUnder(_world(tmp_path, "makander")).check(skill="Smyga", fv=5, npc=True)
    assert r['banes'] == [] and r['boons'] == []


# --- output -----------------------------------------------------------------------

def test_output_shows_value_dice_reasons_and_result(tmp_path, faces):
    rolls = RollUnder(_world(tmp_path, "makander", conditions=["Omtöcknad"]))
    faces.extend([6, 14, 9])
    text = describe(rolls.check(skill="Smyga", boons=["hjälp av Bryn"]))
    for part in ("Smyga (SMI) · FV 5", "Fördel: hjälp av Bryn",
                 "Nackdel: Omtöcknad; Rustning (Plåtrustning)", "Netto 1 nackdel",
                 "[14, 6] → 14", "MISSLYCKAT"):
        assert part in text, (part, text)


def test_a_push_keeps_the_reasons(tmp_path, faces):
    rolls = RollUnder(_world(tmp_path, "makander"))
    faces.extend([15, 16, 2, 3])
    rolls.check(skill="Smyga")
    r = rolls.push("Makander av Halvsundet", "Rädd")
    assert r['banes'] == ["Rustning (Plåtrustning)"] and r['skill'] == "Smyga"


# --- improvement marks ------------------------------------------------------------

@pytest.mark.parametrize("face", [1, 20])
def test_dragon_and_demon_mark_the_skill_once(tmp_path, faces, face):
    world = _world(tmp_path)
    rolls = RollUnder(world)
    faces.extend([face, face])
    rolls.check(skill="Smyga")
    rolls.check(skill="Smyga")
    assert marked_skills(_sheet(world)) == ["Smyga"]


def test_no_mark_for_attributes_ordinary_rolls_or_npcs(tmp_path, faces):
    world = _world(tmp_path)
    rolls = RollUnder(world)
    faces.extend([1, 7, 1])
    rolls.check(attribute="STY")
    rolls.check(skill="Smyga")
    rolls.check(skill="Smyga", fv=10, npc=True)
    assert marked_skills(_sheet(world)) == []


# --- death rolls ------------------------------------------------------------------

def _dying(tmp_path, **changes):
    return _world(tmp_path, hp={"current": 0, "max": 11}, status="dying", **changes)


def test_three_successes_restore_t6_kp(tmp_path, faces):
    world = _dying(tmp_path)
    rolls = RollUnder(world)
    faces.extend([1, 5, 4])
    assert rolls.death_roll()['tally'] == {"lyckade": 2, "misslyckade": 0}
    assert rolls.death_roll()['recovered'] == 4
    sheet = _sheet(world)
    assert sheet["hp"]["current"] == 4 and sheet["status"] == "alive"
    assert sheet["dodsslag"] == {"lyckade": 0, "misslyckade": 0}


def test_demon_counts_double_and_three_failures_are_death(tmp_path, faces):
    world = _dying(tmp_path)
    rolls = RollUnder(world)
    faces.extend([20, 19])
    assert rolls.death_roll()['dead'] is False
    assert rolls.death_roll()['dead'] is True
    assert _sheet(world)["dodsslag"]["misslyckade"] == 3
    with pytest.raises(ValueError, match="already failed"):
        rolls.death_roll()


def test_krasslig_gives_a_bane_on_death_rolls(tmp_path, faces):
    faces.extend([3, 18])
    r = RollUnder(_dying(tmp_path, conditions=["Krasslig"])).death_roll()
    assert r['die'] == 18 and r['banes'] == ["Krasslig"]


def test_death_rolls_need_zero_kp_and_cannot_be_pushed(tmp_path, faces):
    with pytest.raises(ValueError, match="at 0 KP"):
        RollUnder(_world(tmp_path / "a")).death_roll()
    rolls = RollUnder(_dying(tmp_path / "b"))
    faces.append(18)
    rolls.death_roll()
    with pytest.raises(ValueError, match="cannot be pushed"):
        rolls.push("Ärkemäster Aodhan", "Rädd")


# --- advancement ------------------------------------------------------------------

def test_only_a_roll_above_the_value_raises_it_and_marks_are_erased(tmp_path, faces):
    world = _world(tmp_path, forbattringskryss=["Smyga", "Elementalism"])
    faces.extend([10, 15])          # Smyga 10: equal is not enough. Elementalism 14.
    RollUnder(world).improve()
    sheet = _sheet(world)
    assert sheet["skills"]["Smyga"] == 10
    assert sheet["secondary_skills"]["Elementalism"]["fv"] == 15
    assert marked_skills(sheet) == []


def test_a_skill_never_passes_18_and_reaching_it_is_announced(tmp_path, faces):
    world = _world(tmp_path, skills={"Smyga": 17, "Simma": 18},
                   forbattringskryss=["Smyga", "Simma"])
    faces.extend([20, 20])
    first, second = RollUnder(world).improve()['forbattring']
    assert first['till'] == 18 and first['hjalteformaga'] is True
    assert second['raised'] is False and _sheet(world)["skills"]["Simma"] == 18


def test_a_mark_goes_on_an_unmarked_known_skill(tmp_path):
    rolls = RollUnder(_world(tmp_path))
    assert rolls.mark("smyga")['forbattringskryss'] == ["Smyga"]
    with pytest.raises(ValueError, match="already has a mark"):
        rolls.mark("Smyga")
    with pytest.raises(ValueError, match="has no value"):
        rolls.mark("Nekromanti")


def test_improving_without_marks_is_refused(tmp_path):
    with pytest.raises(ValueError, match="no improvement marks"):
        RollUnder(_world(tmp_path)).improve()


def test_a_teacher_raises_once_until_experience_does(tmp_path, faces):
    world = _world(tmp_path)
    rolls = RollUnder(world)
    for too_weak in (14, 10):
        with pytest.raises(ValueError, match="FV 15"):
            rolls.teacher("Smyga", too_weak)
    faces.append(20)
    rolls.teacher("Smyga", 16)
    with pytest.raises(ValueError, match="raised by experience"):
        rolls.teacher("Smyga", 16)
    rolls.mark("Smyga")
    faces.extend([20, 20])
    rolls.improve()
    rolls.teacher("Smyga", 16)
    assert _sheet(world)["skills"]["Smyga"] == 13


def test_the_weakness_can_be_struck_and_replaced(tmp_path):
    world = _world(tmp_path)
    RollUnder(world).weakness()
    assert _sheet(world)["svaghet"] is None
    RollUnder(world).weakness("Nyfiken")
    assert _sheet(world)["svaghet"] == "Nyfiken"


def test_improvement_rolls_can_be_reported(tmp_path, faces):
    world = _world(tmp_path, forbattringskryss=["Smyga", "Simma"])
    rolls = RollUnder(world)
    with pytest.raises(ValueError, match="each mark"):
        rolls.improve({"Smyga": 20})
    rolls.improve({"smyga": 20, "Simma": 2})
    assert _sheet(world)["skills"]["Smyga"] == 11 and not faces


def test_companion_marks_land_on_the_companion_sheet_only(tmp_path, faces):
    world = _world(tmp_path)
    campaign = next(Path(world).glob("campaigns/*"))
    sheet = _sheet(world)
    (campaign / "npcs.json").write_text(json.dumps(
        {"Urd Orädd": {"is_party_member": True, "character_sheet": sheet}}))
    faces.extend([1])
    RollUnder(world, member="urd orädd").check(skill="Smyga")
    npc = json.loads((campaign / "npcs.json").read_text())["Urd Orädd"]
    assert marked_skills(npc["character_sheet"]) == ["Smyga"]
    assert marked_skills(_sheet(world)) == []
    assert not (campaign / "last-roll.json").exists()
