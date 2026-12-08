"""Tests for Drakar och Demoner character creation.

The numeric rules come from the shipped ruleset. The book's tables are not in the
repo, so most tests use a small invented set; one test runs every profession
through the real tables when they are present.
"""

import json
import random
import shutil
from pathlib import Path

import pytest

from lib.dod_chargen import DATA_FILE, CharGen, lookup
from lib.schemas import validate_character

ROOT = Path(__file__).parent.parent
TEMPLATE = ROOT / "world-kits" / "drakar-och-demoner" / "ruleset.json"
FIXTURES = ROOT / "tests" / "fixtures" / "dod"
RULES = json.loads(TEMPLATE.read_text(encoding="utf-8"))["creation"]
KIN = [r["name"] for r in RULES["kin"]]

INVENTED = {
    "kin": {k: {"abilities": [f"{k}förmåga"], "names": list("ABCDEF")} for k in KIN},
    "professions": [
        {"name": "Provyrke", "skills": ["Smyga", "Simma", "Kniv", "Yxa", "Svärd", "Bluffa",
                                        "Rida", "Stav"],
         "abilities": ["Provkonst"], "silver": "1d6", "surnames": list("UVWXYZ"),
         "gear": [["Provklinga/Provpåk", "Provbrynja", "Provsten", "T6 ransoner mat"]] * 3},
        {"name": "Provmagiker", "skills": [], "abilities": [], "silver": "1d6",
         "surnames": list("UVWXYZ"), "gear": [["Provsten"]] * 3,
         "schools": {"Provmagi": ["Provmagi", "Stav", "Undvika", "Simma", "Rida", "Bluffa",
                                  "Smyga"]}},
    ],
    "weapons": {"Provklinga": {"grepp": "1h"}, "Provpåk": {"grepp": "1h"}},
    "aliases": {}, "helmets": {}, "trinkets": [], "mounts": [],
    "armor": {"Provbrynja": {"namn": "Provbrynja", "skyddsvarde": 2, "nackdel_pa": ["Smyga"]}},
    "weaknesses": ["w"] * 20, "mementos": ["m"] * 20, "appearances": ["u"] * 20,
}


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


def _gen(tmp_path, data=INVENTED):
    world = tmp_path / "world-state"
    campaign = world / "campaigns" / "dod"
    campaign.mkdir(parents=True)
    (world / "active-campaign.txt").write_text("dod", encoding="utf-8")
    shutil.copy(TEMPLATE, campaign / "ruleset.json")
    (campaign / "campaign-overview.json").write_text("{}", encoding="utf-8")
    tables = tmp_path / "tables.json"
    tables.write_text(json.dumps(data), encoding="utf-8")
    gen = CharGen(str(world), tables)
    gen.start()
    return gen


def _rolled(gen, faces, values=((6, 6, 6, 1),) * 6):
    faces.extend(face for four in values for face in four)
    return gen.attributes()


# --- the numeric tables, as printed in the rulebook -------------------------------
# The sheets in tests/fixtures/dod/ are sample data only and prove nothing here.

@pytest.mark.parametrize("value,chance", [
    (1, 3), (5, 3), (6, 4), (8, 4), (9, 5), (12, 5), (13, 6), (15, 6), (16, 7), (18, 7)])
def test_base_chance(value, chance):
    assert lookup(RULES["base_chance"], value) == chance


@pytest.mark.parametrize("smi,change", [
    (1, -4), (6, -4), (7, -2), (9, -2), (10, 0), (12, 0), (13, 2), (15, 2), (16, 4), (18, 4)])
def test_movement_modifier(smi, change):
    assert lookup(RULES["movement_by_smi"], smi) == change


@pytest.mark.parametrize("value,bonus", [
    (3, None), (12, None), (13, "T4"), (16, "T4"), (17, "T6"), (18, "T6")])
def test_damage_bonus(value, bonus):
    assert lookup(RULES["damage_bonus"], value) == bonus


def test_movement_by_kin():
    assert {r["name"]: r["movement"] for r in RULES["kin"]} == {
        "Människa": 10, "Halvling": 8, "Dvärg": 8, "Alv": 10, "Anka": 8, "Vargfolk": 12}


def test_trained_skills_by_age():
    assert {r["name"]: r["trained"] for r in RULES["ages"]} == {
        "Ung": 8, "Medelålders": 10, "Gammal": 12}


# --- steps ------------------------------------------------------------------------

def test_attributes_are_rolled_in_order_and_only_once(tmp_path, faces):
    gen = _gen(tmp_path)
    values = [(n, n, n, 1) for n in (6, 5, 4, 3, 2, 6)]
    assert _rolled(gen, faces, values)['grundegenskaper'] == {
        "STY": 18, "FYS": 15, "SMI": 12, "INT": 9, "PSY": 6, "KAR": 18}
    with pytest.raises(ValueError, match="already rolled"):
        gen.attributes()


def test_rolled_appearance_is_three_rolls_without_duplicates(tmp_path, faces):
    gen = _gen(tmp_path, {**INVENTED, "appearances": [f"u{n}" for n in range(1, 21)]})
    faces.extend([7, 2, 7])
    assert gen.detail('utseende', roll=True) == {'utseende': "u7, u2"}
    faces.extend([1, 2, 3])
    assert gen.roll_appearance() == "u1, u2, u3"
    assert gen.draft()['utseende'] == "u7, u2"      # a bare roll saves nothing


def test_two_values_may_swap_once(tmp_path, faces):
    gen = _gen(tmp_path)
    _rolled(gen, faces, [(n, n, n, 1) for n in (6, 5, 4, 3, 2, 6)])
    assert gen.swap("sty", "psy")['grundegenskaper']["PSY"] == 18
    with pytest.raises(ValueError, match="already been swapped"):
        gen.swap("FYS", "SMI")


def test_age_adjusts_attributes_but_never_above_18(tmp_path, faces):
    gen = _gen(tmp_path)
    _rolled(gen, faces)
    gen.age("gammal")
    assert gen.stats(gen.draft()) == {
        "STY": 16, "FYS": 16, "SMI": 16, "INT": 18, "PSY": 18, "KAR": 18}
    gen.age("Ung")
    assert gen.stats(gen.draft())["SMI"] == 18


@pytest.mark.parametrize("roll,kin", [(4, "Människa"), (5, "Halvling"), (9, "Dvärg"),
                                      (10, "Alv"), (11, "Anka"), (12, "Vargfolk")])
def test_kin_table(tmp_path, faces, roll, kin):
    faces.append(roll)
    assert _gen(tmp_path).kin(roll=True)['släkte'] == kin


@pytest.mark.parametrize("step", [
    lambda g: g.kin(), lambda g: g.profession(), lambda g: g.age(), lambda g: g.name(),
    lambda g: g.gear(), lambda g: g.detail('svaghet'),
    lambda g: g.kin("Alv", roll=True),
])
def test_a_table_is_only_used_when_asked_for(tmp_path, faces, step):
    with pytest.raises(ValueError, match="--sla"):
        step(_gen(tmp_path))


def test_own_name_and_kin_are_kept_without_rolling(tmp_path, faces):
    gen = _gen(tmp_path)
    gen.name("Eget Namn")
    gen.kin("alv")
    assert gen.draft() == {"name": "Eget Namn", "race": "Alv"} and not faces


def _ready(gen, faces, profession="Provyrke", **kw):
    gen.kin("Anka")
    gen.profession(profession, **kw)
    gen.age("Ung")
    _rolled(gen, faces)


@pytest.mark.parametrize("skills,reason", [
    (["Smyga", "Simma", "Kniv", "Yxa", "Svärd", "Bluffa", "Rida"], "exactly 8"),
    (["Smyga", "Simma", "Kniv", "Yxa", "Svärd", "Jakt & fiske", "Hantverk", "Köpslå"], "at least 6"),
    (["Smyga"] * 8, "exactly 8"),
])
def test_trained_skills_are_checked(tmp_path, faces, skills, reason):
    gen = _gen(tmp_path)
    _ready(gen, faces)
    with pytest.raises(ValueError, match=reason):
        gen.skills(skills)


def test_a_finished_character_is_a_valid_sheet(tmp_path, faces):
    gen = _gen(tmp_path)
    _ready(gen, faces)
    gen.name("Mogge", "Svartfot")
    gen.skills(["Smyga", "Simma", "Kniv", "Yxa", "Svärd", "Bluffa", "Köpslå", "Hantverk"])
    with pytest.raises(ValueError, match="Provklinga / Provpåk"):
        gen.gear(1)
    faces.extend([4, 3])              # rations T6, silver T6
    gen.gear(1, ["provpåk"])
    gen.detail('utseende', "Lång")
    sheet = gen.finish()
    assert validate_character(sheet, gen.kit) == (True, [])
    assert sheet["name"] == "Mogge Svartfot" and sheet["features"] == ["Ankaförmåga", "Provkonst"]
    assert sheet["vapen"][0]["namn"] == "Provpåk" and sheet["rustning"]["skyddsvarde"] == 2
    assert sheet["equipment"] == ["Provsten", "4 ransoner mat"] and sheet["silver"] == 3
    assert sheet["skills"]["Smyga"] == 14 and sheet["skills"]["Jakt & fiske"] == 7
    assert not (gen.players.campaign_dir / "chargen.json").exists()


def test_a_magician_gets_a_school_and_free_text_spells(tmp_path, faces):
    gen = _gen(tmp_path)
    _ready(gen, faces, "Provmagiker", school="provmagi")
    gen.name("Tym")
    with pytest.raises(ValueError, match="must be one of the trained"):
        gen.skills(["Stav", "Undvika", "Simma", "Rida", "Bluffa", "Smyga", "Kniv", "Yxa"])
    gen.skills(["Provmagi", "Stav", "Undvika", "Simma", "Rida", "Bluffa", "Kniv", "Yxa"])
    with pytest.raises(ValueError, match="3 spells"):
        gen.spells(["a"], ["b"])
    gen.spells(["a", "b", "c"], ["d", "e", "f"])
    faces.append(2)
    gen.gear(3)
    gen.detail('utseende', "Liten")
    sheet = gen.finish()
    assert sheet["secondary_skills"] == {"Provmagi": {"fv": 14, "attribute": "INT"}}
    assert sheet["features"] == ["Ankaförmåga", "Magi", "a", "b", "c", "d", "e", "f"]


def test_finish_names_the_missing_step_and_protects_an_existing_sheet(tmp_path):
    gen = _gen(tmp_path)
    with pytest.raises(ValueError, match="`slakte` first"):
        gen.finish()
    with pytest.raises(ValueError, match="already being created"):
        gen.start()


def test_missing_tables_are_explained(tmp_path):
    _gen(tmp_path)
    with pytest.raises(ValueError, match="creation tables are missing"):
        CharGen(str(tmp_path / "world-state"), tmp_path / "nowhere.json")


@pytest.mark.skipif(not DATA_FILE.is_file(), reason="the book tables are not in the repo")
def test_every_profession_builds_from_the_real_tables(tmp_path):
    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    for number, profession in enumerate(data["professions"]):
        for gear_roll in (1, 3, 5):
            gen = _gen(tmp_path / f"{number}-{gear_roll}", data)
            gen.kin(roll=True)
            school = next(iter(profession.get("schools", {})), None)
            gen.profession(profession["name"], school)
            if len(profession["abilities"]) > 1:
                gen.ability(profession["abilities"][0])
            gen.age("Medelålders")
            gen.attributes()
            gen.name(roll=True, roll_surname=True)
            listed = profession["schools"][school] if school else profession["skills"]
            extra = [s for s in gen.kit.skills() if s not in listed]
            gen.skills(listed + extra[:10 - len(listed)])
            if school:
                gen.spells(["a", "b", "c"], ["d", "e", "f"])
            gear = profession["gear"][(gear_roll - 1) // 2]
            gen.gear(gear_roll, [item.split("/")[0] for item in gear if "/" in item])
            gen.detail('utseende', roll=True)
            sheet = gen.finish()
            assert validate_character(sheet, gen.kit) == (True, []), profession["name"]
            # Every weapon and armour in the tables must be recognised, not packed.
            known = set(data["weapons"]) | set(data["armor"]) | set(data["helmets"])
            stray = [i for i in sheet["equipment"] if data["aliases"].get(i, i) in known]
            assert not stray or len(sheet["vapen"]) == 3, (profession["name"], stray)
