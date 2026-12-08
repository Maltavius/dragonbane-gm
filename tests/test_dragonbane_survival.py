"""Travel, food, cold, disease, light and first aid, on invented sheets."""
import json
import random
import shutil
from pathlib import Path

import pytest

from lib.dragonbane_survival import Survival
from lib.roll_under import RollUnder

ROOT = Path(__file__).parent.parent
SHEET = {"name": "Pip", "hp": {"current": 10, "max": 20}, "wp": {"current": 8, "max": 20},
         "conditions": [], "stats": {"CON": 10, "AGL": 10, "INT": 10},
         "skills": {"Tiptoe": 10}, "equipment": ["2 rations", "Bandage (2)"]}


@pytest.fixture
def world(tmp_path):
    camp = tmp_path / "campaigns/dod"
    camp.mkdir(parents=True)
    (tmp_path / "active-campaign.txt").write_text("dod")
    shutil.copy(ROOT / "tests/fixtures/dragonbane/ruleset.json", camp)
    (camp / "character.json").write_text(json.dumps(SHEET))
    (camp / "campaign-overview.json").write_text(json.dumps(
        {"time_of_day": "Morning", "current_date": "day 1", "current_character": "Pip"}))
    (camp / "npcs.json").write_text(json.dumps(
        {"Nib": {"is_party_member": True, "character_sheet": {**SHEET, "name": "Nib"}}}))
    (camp / "consequences.json").write_text(json.dumps({"active": [], "resolved": []}))
    return str(tmp_path)


@pytest.fixture
def faces(monkeypatch):
    queue = []
    monkeypatch.setattr(random, "randint", lambda low, high: queue.pop(0) if queue else high)
    return queue


def _pc(world):
    return json.loads((Path(world) / "campaigns/dod/character.json").read_text())


def _nib(world):
    return json.loads((Path(world) / "campaigns/dod/npcs.json").read_text())["Nib"]["character_sheet"]


def _edit(world, **fields):
    (Path(world) / "campaigns/dod/character.json").write_text(json.dumps({**_pc(world), **fields}))


def test_the_third_march_exhausts_and_there_is_no_fourth(world):
    for _ in range(2):
        Survival(world).travel(road=True)
    assert _pc(world)["conditions"] == []
    Survival(world).travel(road=True)
    assert _pc(world)["conditions"] and _nib(world)["conditions"]
    with pytest.raises(ValueError, match="cannot march"):
        Survival(world).travel(road=True)


def test_off_the_road_the_guide_rolls(world, faces):
    with pytest.raises(ValueError, match="--skill"):
        Survival(world).travel()
    faces.extend([15, 7])
    report = Survival(world).travel("Tiptoe")
    assert not report["guide"]["success"] and any("7" in n for n in report["notes"])
    faces.append(1)
    assert any("twice" in n for n in Survival(world).travel("Tiptoe", guide="Nib")["notes"])


def test_a_day_without_food_starves_and_stops_healing(world, faces):
    Survival(world).advance(4, "shift")          # the first day counts as fed
    assert not _pc(world).get("afflictions")
    Survival(world).advance(4, "shift")
    assert _pc(world)["afflictions"]["starving"] and _pc(world)["hp"]["current"] == 9
    rested = Survival(world).rest("shift")["rested"][0]
    assert "hp" not in rested and "starving" in rested["note"]
    assert Survival(world).eat()["eaten"] == ["Pip: 1"]
    assert _pc(world)["equipment"][0] == "1 rations" and not _pc(world)["afflictions"]


def test_cold_costs_hp_and_wp_until_warm(world, faces):
    faces.extend([18, 4, 3])
    Survival(world).cold("Tiptoe")
    sheet = _pc(world)
    assert (sheet["hp"]["current"], sheet["wp"]["current"]) == (6, 5)
    assert sheet["afflictions"]["cold"]
    Survival(world).warm()
    assert not _pc(world)["afflictions"]


def test_a_disease_breaks_out_after_a_day_and_is_beaten_by_winning(world, faces):
    faces.extend([18, 5])                       # CON fails, the disease succeeds
    Survival(world).expose(12)
    assert _pc(world)["afflictions"]["sick"]["onset"]
    faces.append(4)
    Survival(world).sickness()
    assert _pc(world)["conditions"] and _pc(world)["hp"]["current"] == 6
    faces.extend([3, 19])                       # the carer wins
    assert "beats" in Survival(world).sickness(carer="Nib", skill="Tiptoe")["sick"]
    assert not _pc(world)["afflictions"]


def test_a_light_burns_until_a_one(world, faces):
    Survival(world).light("Torch")
    faces.extend([4, 5])
    assert Survival(world).advance(2, "stretch")["notes"] == []
    faces.append(1)
    assert "Torch" in Survival(world).advance(1, "stretch")["notes"][0]
    with pytest.raises(ValueError, match="not burning"):
        Survival(world).douse("Torch")


def test_first_aid_uses_a_bandage_and_has_a_bane_without(world, faces):
    npcs = Path(world) / "campaigns/dod/npcs.json"
    data = json.loads(npcs.read_text())
    data["Nib"]["character_sheet"]["hp"]["current"] = 0
    npcs.write_text(json.dumps(data))
    faces.extend([18])
    result = RollUnder(world).first_aid("Nib", "Tiptoe")
    assert not result["success"] and result["bandages_left"] == 1
    assert _pc(world)["equipment"][1] == "Bandage (1)"
    _edit(world, equipment=[])
    faces.extend([3, 12])                       # a bane: the worse die counts
    result = RollUnder(world).first_aid("Nib", "Tiptoe")
    assert not result["success"] and result["banes"]
    faces.extend([3, 4, 5])
    result = RollUnder(world).first_aid("Nib", "Tiptoe")
    assert result["success"] and _nib(world)["hp"]["current"] == 5
    with pytest.raises(ValueError, match="0 HP"):
        RollUnder(world).first_aid("Nib", "Tiptoe")


def test_a_long_rest_reminds_the_hungry_and_can_feed_them(world, faces):
    notes = Survival(world).rest("shift")["notes"]
    assert any(n.startswith("Pip") and "eaten" in n for n in notes)
    report = Survival(world).rest("shift", eat=True)
    assert not any("eaten" in n for n in report["notes"])
    assert _pc(world)["equipment"][0] == "1 rations" and _pc(world)["fed"]
    assert not any("eaten" in n for n in Survival(world).rest("shift")["notes"])
    with pytest.raises(ValueError, match="--eat"):
        Survival(world).rest("stretch", eat=True)


def test_other_food_feeds_without_touching_the_pack(world, faces):
    _edit(world, equipment=[], afflictions={"starving": True})
    assert Survival(world).eat(other=True) == {"fed": ["Pip"]}
    sheet = _pc(world)
    assert sheet["fed"] and sheet["equipment"] == [] and not sheet["afflictions"]
    assert not any("eaten" in n for n in Survival(world).rest("shift")["notes"])


def test_the_gm_feeds_the_companions(world, faces):
    report = Survival(world).rest("shift", who=[None, "Nib"], eat=True)
    assert [n for n in report["notes"] if "GM decides" in n and n.startswith("Nib")]
    assert _pc(world)["fed"] and _nib(world)["equipment"][0] == "2 rations"
    assert not _nib(world).get("fed")


# --- loads, food from the wild, poison, torches -----------------------------------

def test_an_overloaded_walker_must_lift_the_load(world, faces):
    _edit(world, stats={**SHEET["stats"], "STR": 2}, equipment=["Anvil", "Anvil"])
    faces.append(15)
    held = Survival(world).travel(road=True)
    assert "passed" not in held and "too loaded" in held["notes"][0]
    assert _pc(world)["march_held"] and not _pc(world).get("march_shifts")
    with pytest.raises(ValueError, match="drop gear"):
        Survival(world).travel(road=True)
    assert "passed" in Survival(world).travel(road=True, carried=["Pip"])
    assert not _pc(world)["march_held"]          # a new shift, a new try
    faces.extend([1, 4])
    report = Survival(world).travel(road=True, encounter=6)
    assert report["lifted"][0]["success"] and any("D6: 4" in n for n in report["notes"])


def test_food_from_the_wild_is_raw_until_cooked(world, faces):
    faces.extend([3, 3])                         # success, three rations of fish
    Survival(world).fish("Tiptoe")
    faces.extend([3, 2, 4])                      # success, 2d6 = 2 + 4
    Survival(world).catch("Tiptoe", "2d6")
    faces.extend([3, 2])
    Survival(world).gather("Tiptoe")
    sheet = _pc(world)
    assert "9 raw meat" in sheet["equipment"] and "2 raw plants" in sheet["equipment"]
    assert sheet["weights"] == {"9 raw meat": 3, "2 raw plants": 1}
    faces.append(18)
    assert "still raw" in Survival(world).cook("Tiptoe")["cook"]
    Survival(world).cook(auto=True)              # ten at once, meat first
    sheet = _pc(world)
    assert sheet["equipment"][0] == "12 rations" and "1 raw plants" in sheet["equipment"]
    assert sheet["weights"] == {"1 raw plants": 1}
    with pytest.raises(ValueError, match="does not have 2"):
        Survival(world).eat_raw("plants")


def test_a_failed_hunt_finds_nothing(world, faces):
    faces.append(18)
    assert "nothing" in Survival(world).hunt("Tiptoe")["hunt"]
    faces.extend([3, 5])
    assert "D6: 5" in Survival(world).hunt("Tiptoe")["hunt"]
    with pytest.raises(ValueError, match="not an amount"):
        Survival(world).catch("Tiptoe", "many")


def test_lethal_poison_hurts_every_turn_until_the_antidote(world, faces):
    faces.append(19)                             # CON fails against potency
    faces.append(2)
    assert "full" in Survival(world).poison(12, "lethal")["poison"][0]
    faces.append(4)
    Survival(world).poison_turn()
    assert _pc(world)["hp"]["current"] == 6 and _pc(world)["afflictions"]["poison"]
    Survival(world).antidote()
    with pytest.raises(ValueError, match="no poison"):
        Survival(world).poison_turn()


def test_a_paralyzing_poison_fades_after_a_stretch(world, faces):
    faces.extend([19, 2])
    Survival(world).poison(12, "paralyzing")
    assert _pc(world)["conditions"] and _pc(world)["afflictions"]["poison"]["full"]
    faces.append(19)
    assert "cannot move" in Survival(world).poison_turn()["poison"]
    Survival(world).advance(1, "stretch")
    assert "poison" not in _pc(world)["afflictions"]


def test_a_torch_burns_away_after_a_shift(world, faces):
    _edit(world, equipment=["Torch", "Torch"])
    game = Survival(world)
    game.light("Pip's torch", item="Torch")
    game.advance(10, "stretch")                  # unscripted dice roll high
    game.douse("Pip's torch")
    assert _pc(world)["equipment"] == ["Torch", "Torch"]
    Survival(world).light("Pip's torch", item="Torch")
    report = Survival(world).advance(14, "stretch")
    assert any("used up" in n for n in report["notes"])
    assert _pc(world)["equipment"] == ["Torch"]


def _run(world, monkeypatch, capsys, *argv):
    import functools
    import lib.dragonbane_survival as module
    monkeypatch.setattr(module, "Survival", functools.partial(Survival, world))
    monkeypatch.setattr("sys.argv", ["survival", *argv])
    try:
        module.main()
    except SystemExit as stopped:
        return f"exit {stopped.code} {capsys.readouterr()}"
    return capsys.readouterr().out


def test_every_new_command_runs_and_asks_for_the_players_own_dice(world, faces, monkeypatch, capsys):
    run = lambda *argv: _run(world, monkeypatch, capsys, *argv)
    for argv in (["hunt", "--skill", "Tiptoe"], ["catch", "--skill", "Tiptoe", "--rations", "1"],
                 ["fish", "--skill", "Tiptoe", "--net"], ["gather", "--skill", "Tiptoe"],
                 ["gather", "--skill", "Tiptoe", "--who", "Nib"]):
        assert not run(*argv).startswith("exit"), argv
    faces.extend([2, 2])
    run("fish", "--skill", "Tiptoe", "--die", "2")
    for argv in (["cook", "--auto"], ["poison", "9", "lethal"], ["poison-turn"], ["antidote"],
                 ["light", "Pip's torch", "--item", "Torch"], ["travel", "--road", "--encounter", "6"]):
        assert not run(*argv).startswith("exit"), (argv, run(*argv))

    overview = Path(world) / "campaigns/dod/campaign-overview.json"
    overview.write_text(json.dumps({**json.loads(overview.read_text()),
                                    "preferences": {"player_rolls": True}}))
    assert "pass --die" in run("hunt", "--skill", "Tiptoe")
    assert not run("hunt", "--skill", "Tiptoe", "--who", "Nib").startswith("exit")
    assert not run("hunt", "--skill", "Tiptoe", "--die", "3").startswith("exit")
    _edit(world, stats={**SHEET["stats"], "STR": 2}, equipment=["Anvil", "Anvil"])
    assert "--str-die" in run("travel", "--road")
    assert not run("travel", "--road", "--str-die", "1").startswith("exit")
