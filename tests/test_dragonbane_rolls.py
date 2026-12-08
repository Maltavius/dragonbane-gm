"""Tests for Dragonbane: the d20-roll-under model, conditions that give a
bane, pushing a failed roll, and opposed rolls.

RNG is pinned by monkeypatching random.randint with a scripted sequence, so every
assertion is about the rules, not about luck.
"""

import json
import random
from pathlib import Path

import pytest

from lib import game_core as gc
from lib.roll_under import RollUnder, describe, parse_die
from lib.world_kit import WorldKit

MODEL = "d20-roll-under"
SIX = ["exhausted", "sickly", "dazed", "angry", "scared", "disheartened"]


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


def _world(tmp_path, push_rolls=True, conditions=()):
    world = tmp_path / "world-state"
    campaign = world / "campaigns" / "dod"
    campaign.mkdir(parents=True)
    (world / "active-campaign.txt").write_text("dod", encoding="utf-8")
    ruleset = {"resolution": MODEL,
               "skills": [{"name": "Tiptoe", "attribute": "AGL"},
                          {"name": "Paddle"}]}
    if push_rolls is not None:
        ruleset["push_rolls"] = push_rolls
    (campaign / "ruleset.json").write_text(json.dumps(ruleset), encoding="utf-8")
    (campaign / "character.json").write_text(
        json.dumps({"name": "Tyra", "hp": {"current": 12, "max": 12},
                    "stats": {"STR": 10, "CON": 10, "AGL": 10},
                    "skills": {"Tiptoe": 12, "Paddle": 6, "Hopping": 8},
                    "conditions": list(conditions)}), encoding="utf-8")
    return str(world)


def _conditions(world):
    path = f"{world}/campaigns/dod/character.json"
    with open(path, encoding="utf-8") as f:
        return json.load(f)["conditions"]


def _roll(skill=10, **kw):
    return gc.resolve_check(skill, model=MODEL, **kw)


# --- the roll ------------------------------------------------------------------

def test_success_on_equal_or_under_the_skill_value(faces):
    faces.extend([10, 11])
    assert _roll(10)['success'] is True
    assert _roll(10)['success'] is False


def test_dc_is_ignored(faces):
    faces.append(9)
    r = gc.resolve_check(modifier=10, dc=1, model=MODEL)
    assert r['success'] is True and r['dc'] == 10 and r['margin'] == 1


def test_dragon_on_a_one(faces):
    faces.append(1)
    r = _roll(0)
    assert r['success'] is True and r['critical'] == 'hit'


def test_demon_on_a_twenty_fails_whatever_the_skill(faces):
    faces.append(20)
    r = _roll(25)
    assert r['success'] is False and r['critical'] == 'miss'


def test_boon_keeps_the_lowest(faces):
    faces.extend([14, 6])
    assert _roll(advantage="advantage")['die'] == 6


def test_bane_keeps_the_highest(faces):
    faces.extend([6, 14])
    assert _roll(advantage="disadvantage")['die'] == 14


def test_each_extra_bane_adds_a_die(faces):
    faces.extend([3, 17, 8])
    r = _roll(advantage=["disadvantage", "disadvantage"])
    assert r['die'] == 17 and r['advantage'] == -2 and not faces


def test_boons_and_banes_cancel_one_for_one(faces):
    faces.append(7)
    assert _roll(advantage=["advantage", "disadvantage"])['advantage'] == 0
    faces.extend([12, 4])
    r = _roll(advantage=["advantage", "advantage", "disadvantage"])
    assert r['die'] == 4 and r['advantage'] == 1 and not faces


# --- conditions ----------------------------------------------------------------

@pytest.mark.parametrize("condition,attribute", [
    ("exhausted", "STR"), ("sickly", "CON"), ("dazed", "AGL"),
    ("angry", "INT"), ("scared", "WIL"), ("disheartened", "CHA"),
])
def test_matching_condition_gives_a_bane(faces, condition, attribute):
    faces.extend([5, 15])
    r = _roll(attribute=attribute, conditions=[condition])
    assert r['die'] == 15 and r['advantage'] == -1


def test_other_conditions_do_not_apply(faces):
    faces.append(5)
    assert _roll(attribute="STR", conditions=["scared", "poisoned"])['advantage'] == 0


def test_a_boon_cancels_a_condition(faces):
    faces.append(5)
    r = _roll(attribute="STR", conditions=["Exhausted"], advantage="advantage")
    assert r['advantage'] == 0 and not faces


def test_check_reads_the_characters_conditions(tmp_path, faces):
    rolls = RollUnder(_world(tmp_path, conditions=["dazed"]))
    faces.extend([4, 16])
    assert rolls.check(attribute="agl")['die'] == 16
    faces.append(4)
    assert rolls.check(attribute="AGL", npc=True, value=10)['die'] == 4


def test_unknown_attribute_is_refused(tmp_path, faces):
    with pytest.raises(ValueError, match="unknown attribute"):
        RollUnder(_world(tmp_path)).check(attribute="DEX")


# --- values come from the sheet -------------------------------------------------

def test_skill_value_and_its_attribute_come_from_sheet_and_ruleset(tmp_path, faces):
    rolls = RollUnder(_world(tmp_path, conditions=["dazed"]))
    faces.extend([4, 12])
    r = rolls.check(skill="tiptoe")
    assert r['modifier'] == 12 and r['attribute'] == "AGL"
    assert r['advantage'] == -1 and r['success'] is True


def test_attribute_value_comes_from_the_sheet(tmp_path, faces):
    faces.append(11)
    r = RollUnder(_world(tmp_path)).check(attribute="str")
    assert r['modifier'] == 10 and r['success'] is False


def test_an_explicit_value_overrides_the_sheet(tmp_path, faces):
    faces.append(14)
    assert RollUnder(_world(tmp_path)).check(skill="Tiptoe", value=15)['success'] is True


@pytest.mark.parametrize("kw,reason", [
    ({"skill": "Clamber"}, "says which attribute"),
    ({"skill": "Hopping"}, "says which attribute"),     # on the sheet only
    ({"skill": "Paddle"}, "says which attribute"),     # declared without one
    ({"attribute": "CHA"}, "has no value"),
    ({}, "either a skill or an attribute"),
    ({"skill": "Tiptoe", "attribute": "AGL"}, "either a skill or an attribute"),
    ({"skill": "Tiptoe", "npc": True}, "needs --value"),
])
def test_a_missing_value_is_an_error_not_a_guess(tmp_path, faces, kw, reason):
    with pytest.raises(ValueError, match=reason):
        RollUnder(_world(tmp_path)).check(**kw)


def test_a_declared_skill_missing_from_the_sheet_is_an_error(tmp_path, faces):
    world = _world(tmp_path)
    path = f"{world}/campaigns/dod/character.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"name": "Tyra", "skills": {}, "conditions": []}, f)
    with pytest.raises(ValueError, match="has no value"):
        RollUnder(world).check(skill="Tiptoe")


# --- pushing -------------------------------------------------------------------

def test_push_takes_the_new_result_even_if_worse(tmp_path, faces):
    world = _world(tmp_path)
    rolls = RollUnder(world)
    faces.extend([12, 20])
    rolls.check(attribute="STR")
    r = rolls.push("Tyra", "scared")
    assert r['die'] == 20 and r['success'] is False
    assert _conditions(world) == ["scared"]


def test_condition_is_taken_when_the_reroll_succeeds(tmp_path, faces):
    world = _world(tmp_path)
    rolls = RollUnder(world)
    faces.extend([15, 3])
    rolls.check(attribute="STR")
    assert rolls.push("tyra", "Exhausted")['success'] is True
    assert _conditions(world) == ["exhausted"]


def test_push_rerolls_every_die_without_the_new_condition(tmp_path, faces):
    rolls = RollUnder(_world(tmp_path))
    faces.extend([12, 18, 2, 9])
    rolls.check(attribute="STR", banes=["halt underlag"])
    r = rolls.push("Tyra", "exhausted")
    assert sorted(r['rolls']) == [2, 9] and r['advantage'] == -1 and not faces


def _assert_refused(world, rolls, faces, reason, name="Tyra", condition="scared"):
    """A refused push rolls no dice and saves no condition."""
    before = _conditions(world)
    faces.clear()
    with pytest.raises(ValueError, match=reason):
        rolls.push(name, condition)
    assert _conditions(world) == before


def test_a_demon_cannot_be_pushed(tmp_path, faces):
    world = _world(tmp_path)
    rolls = RollUnder(world)
    faces.append(20)
    rolls.check(attribute="STR")
    _assert_refused(world, rolls, faces, "demon")


def test_a_success_cannot_be_pushed(tmp_path, faces):
    world = _world(tmp_path)
    rolls = RollUnder(world)
    faces.append(2)
    rolls.check(attribute="STR")
    _assert_refused(world, rolls, faces, "only a failed roll")


def test_cannot_choose_a_condition_already_held(tmp_path, faces):
    world = _world(tmp_path, conditions=["scared"])
    rolls = RollUnder(world)
    faces.append(15)
    rolls.check(attribute="STR")
    _assert_refused(world, rolls, faces, "already has the condition", condition="Scared")


def test_cannot_push_with_all_six_conditions(tmp_path, faces):
    world = _world(tmp_path, conditions=SIX)
    rolls = RollUnder(world)
    faces.extend([15, 16])
    rolls.check(attribute="STR")
    _assert_refused(world, rolls, faces, "all six")


@pytest.mark.parametrize("flag", [False, None, "true"])
def test_cannot_push_when_the_flag_is_off(tmp_path, faces, flag):
    world = _world(tmp_path, push_rolls=flag)
    rolls = RollUnder(world)
    faces.append(15)
    rolls.check(attribute="STR")
    _assert_refused(world, rolls, faces, "pushing is off")


def test_a_roll_can_only_be_pushed_once(tmp_path, faces):
    world = _world(tmp_path)
    rolls = RollUnder(world)
    faces.extend([15, 16])
    rolls.check(attribute="STR")
    rolls.push("Tyra", "angry")
    _assert_refused(world, rolls, faces, "already been pushed")


def test_a_no_push_roll_cannot_be_pushed(tmp_path, faces):
    world = _world(tmp_path)
    rolls = RollUnder(world)
    faces.append(15)
    rolls.check(attribute="CON", no_push=True)
    _assert_refused(world, rolls, faces, "cannot be pushed")


def test_only_the_player_character_can_push(tmp_path, faces):
    world = _world(tmp_path)
    rolls = RollUnder(world)
    faces.append(15)
    rolls.check(attribute="STR")
    _assert_refused(world, rolls, faces, "only the player character", name="Grym")


def test_a_companion_pushes_their_own_roll(tmp_path, faces):
    world = _world(tmp_path)
    npcs = Path(world) / "campaigns/dod/npcs.json"
    sheet = {"name": "Urd", "stats": {"STR": 10}, "conditions": []}
    npcs.write_text(json.dumps({"Urd": {"is_party_member": True, "character_sheet": sheet}}))
    faces.append(12)
    RollUnder(world).check(attribute="STR")
    faces.append(18)
    RollUnder(world, member="Urd").check(attribute="STR")
    faces.append(3)
    result = RollUnder(world).push("urd", "exhausted")
    assert result["success"] and result["character"] == "Urd"
    assert json.loads(npcs.read_text())["Urd"]["character_sheet"]["conditions"]
    # The PC's own roll is untouched and still the PC's to push.
    faces.append(4)
    assert RollUnder(world).push("Tyra", "dazed")["success"]


def test_an_npc_roll_is_never_pushable(tmp_path, faces):
    world = _world(tmp_path)
    rolls = RollUnder(world)
    faces.append(15)
    rolls.check(attribute="STR", npc=True, value=10)
    _assert_refused(world, rolls, faces, "no roll by Tyra")


def test_unknown_condition_is_refused(tmp_path, faces):
    world = _world(tmp_path)
    rolls = RollUnder(world)
    faces.append(15)
    rolls.check(attribute="STR")
    _assert_refused(world, rolls, faces, "unknown condition", condition="poisoned")


# --- opposed rolls --------------------------------------------------------------

@pytest.mark.parametrize("die_a,die_b,winner", [
    (15, 18, 'b'),    # active fails: loses even though both failed
    (8, 15, 'a'),     # only the active party succeeds
    (4, 9, 'a'),      # both succeed, active lower
    (9, 9, 'a'),      # both succeed, equal: active wins
    (9, 4, 'b'),      # both succeed, opponent lower
])
def test_opposed_roll_with_an_active_party(faces, die_a, die_b, winner):
    faces.extend([die_a, die_b])
    assert gc.opposed_check(10, 10, model=MODEL)['winner'] == winner


@pytest.mark.parametrize("die_a,die_b,winner", [
    (15, 18, 'tie'), (9, 9, 'tie'), (15, 8, 'b'), (4, 9, 'a'),
])
def test_open_opposed_roll(faces, die_a, die_b, winner):
    faces.extend([die_a, die_b])
    contest = gc.opposed_check(10, 10, model=MODEL, open_contest=True)
    assert contest['winner'] == winner


# --- pushing an opposed roll ----------------------------------------------------

def test_push_rerolls_only_the_pc_and_compares_again(tmp_path, faces):
    world = _world(tmp_path)
    rolls = RollUnder(world)
    faces.extend([15, 8])
    assert rolls.opposed(14, skill="Tiptoe")['winner'] == 'opponent'
    faces.append(5)
    r = rolls.push("Tyra", "scared")
    assert r['winner'] == 'pc' and r['opponent']['die'] == 8 and not faces
    assert _conditions(world) == ["scared"]


def test_a_die_under_the_value_that_lost_can_be_pushed(tmp_path, faces):
    world = _world(tmp_path)
    rolls = RollUnder(world)
    faces.extend([9, 4])
    r = rolls.opposed(14, skill="Tiptoe")
    assert r['success'] is True and r['winner'] == 'opponent'
    faces.append(11)
    assert rolls.push("Tyra", "scared")['winner'] == 'opponent'
    assert _conditions(world) == ["scared"]


def test_either_side_of_an_open_contest_can_push(tmp_path, faces):
    rolls = RollUnder(_world(tmp_path))
    faces.extend([9, 4])
    rolls.opposed(14, skill="Tiptoe", open_contest=True)
    faces.append(4)
    assert rolls.push("Tyra", "scared")['winner'] == 'tie'


@pytest.mark.parametrize("dice,kw,reason", [
    ([5, 8], {}, "cannot be pushed"),                              # PC won
    ([15, 8], {"defending": True}, "cannot be pushed"),            # PC not active
    ([15, 18], {"open_contest": True}, "cannot be pushed"),        # tie: roll again
    ([20, 8], {}, "demon"),
])
def test_opposed_rolls_that_cannot_be_pushed(tmp_path, faces, dice, kw, reason):
    world = _world(tmp_path)
    rolls = RollUnder(world)
    faces.extend(dice)
    rolls.opposed(14, skill="Tiptoe", **kw)
    _assert_refused(world, rolls, faces, reason)


def test_defending_pc_loses_only_to_a_successful_attacker(tmp_path, faces):
    rolls = RollUnder(_world(tmp_path))
    faces.extend([15, 18])          # PC fails, active opponent fails too
    assert rolls.opposed(14, skill="Tiptoe", defending=True)['winner'] == 'pc'


# --- the kit drives it ---------------------------------------------------------

def test_kit_resolve_and_oppose_use_roll_under(tmp_path, faces):
    kit = WorldKit(_world(tmp_path))
    faces.extend([7, 5, 12])
    assert kit.resolve(modifier=8)['success'] is True
    assert kit.oppose(10, 14)['winner'] == 'a'
    assert kit.push_rolls() is True


def test_other_models_refuse_the_roll_command(tmp_path):
    world = _world(tmp_path)
    with open(f"{world}/campaigns/dod/ruleset.json", "w", encoding="utf-8") as f:
        json.dump({"resolution": "d20-vs-dc"}, f)
    with pytest.raises(ValueError, match="does not use"):
        RollUnder(world)


# --- the player rolls their own dice ----------------------------------------------

@pytest.mark.parametrize("text,face", [
    ("14", 14), ("dragon", 1), ("Dragon", 1), ("DEMON", 20), (" demon ", 20)])
def test_results_as_the_player_says_them(text, face):
    assert parse_die(text) == face


@pytest.mark.parametrize("text", ["0", "21", "bra", ""])
def test_nonsense_results_are_refused(text):
    with pytest.raises(ValueError, match="not a d20 result"):
        parse_die(text)


def test_preview_names_boon_or_bane_and_rolls_nothing(tmp_path, faces):
    world = _world(tmp_path, conditions=["dazed"])
    text = describe(RollUnder(world).check(skill="Tiptoe", preview=True))
    assert "BANE: roll 2D20, the HIGHEST counts" in text and "dazed" in text
    assert not (RollUnder(world).players.campaign_dir / "last-roll.json").exists()
    boon = describe(RollUnder(world).check(skill="Tiptoe", boons=["a", "b"], preview=True))
    assert "BOON: roll 2D20, the LOWEST counts" in boon
    assert "roll 1D20" in describe(RollUnder(world).check(attribute="STR", preview=True))


def test_reported_dice_follow_boon_and_bane(tmp_path, faces):
    rolls = RollUnder(_world(tmp_path))
    assert rolls.check(skill="Tiptoe", banes=["x"], faces=[4, 15])['die'] == 15
    assert rolls.check(skill="Tiptoe", boons=["x"], faces=[4, 15])['die'] == 4
    assert rolls.check(skill="Tiptoe", banes=["x"], faces=[7])['die'] == 7   # already picked
    with pytest.raises(ValueError, match="d20 results"):
        rolls.check(skill="Tiptoe", faces=[3, 4])


def test_a_reported_demon_cannot_be_pushed_and_preview_says_so(tmp_path, faces):
    rolls = RollUnder(_world(tmp_path))
    rolls.check(attribute="STR", faces=[parse_die("demon")])
    with pytest.raises(ValueError, match="demon"):
        rolls.push("Tyra", "scared", preview=True)


def test_a_push_can_be_previewed_then_reported(tmp_path, faces):
    world = _world(tmp_path)
    rolls = RollUnder(world)
    rolls.check(attribute="STR", faces=[15])
    assert rolls.push("Tyra", "scared", preview=True)['dice'] == 1
    assert _conditions(world) == []
    assert rolls.push("Tyra", "scared", faces=[2])['success'] is True
    assert _conditions(world) == ["scared"]
