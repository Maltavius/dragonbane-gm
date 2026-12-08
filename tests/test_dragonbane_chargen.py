"""Tests for Dragonbane character creation.

The rules come from the invented ruleset in tests/fixtures/dragonbane/ and the
tables are invented here: the book's own are not in the repo. One test runs every
profession through the user's real tables when they and their ruleset are present.
"""

import json
import random
import shutil
from pathlib import Path

import pytest

from lib.dragonbane_chargen import DATA_FILE, CharGen, lookup
from lib.schemas import validate_character

ROOT = Path(__file__).parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "dragonbane"
TEMPLATE = FIXTURES / "ruleset.json"
RULES = json.loads(TEMPLATE.read_text(encoding="utf-8"))["creation"]
KIN = [r["name"] for r in RULES["kin"]]
LOCAL_RULES = DATA_FILE.parent / "ruleset.json"

INVENTED = {
    "kin": {k: {"abilities": [f"{k} knack"], "names": list("ABCDEF")} for k in KIN},
    "professions": [
        {"name": "Trier", "skills": ["Tiptoe", "Paddle", "Whittling", "Chopping", "Pokery",
                                     "Fibbing", "Perching", "Twirling"],
         "abilities": ["Knack"], "silver": "1d6", "surnames": list("UVWXYZ"),
         "gear": [["Blade/Club", "Mail", "Stone", "D6 rations"]] * 3},
        {"name": "Hexer", "skills": [], "abilities": [], "silver": "1d6",
         "surnames": list("UVWXYZ"), "gear": [["Stone"]] * 3,
         "schools": {"Hexing": ["Hexing", "Twirling", "Sidestep", "Paddle", "Perching",
                                "Fibbing", "Tiptoe"]}},
    ],
    "weapons": {"Blade": {"grip": "1h", "damage": "D8"}, "Club": {"grip": "1h", "damage": "D8"}},
    "aliases": {}, "helmets": {}, "trinkets": [], "mounts": [],
    "armor": {"Mail": {"name": "Mail", "rating": 2, "bane_on": ["Tiptoe"]}},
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


def _gen(tmp_path, data=INVENTED, ruleset=TEMPLATE):
    world = tmp_path / "world-state"
    campaign = world / "campaigns" / "dragonbane"
    campaign.mkdir(parents=True)
    (world / "active-campaign.txt").write_text("dragonbane", encoding="utf-8")
    shutil.copy(ruleset, campaign / "ruleset.json")
    (campaign / "campaign-overview.json").write_text("{}", encoding="utf-8")
    tables = tmp_path / "tables.json"
    tables.write_text(json.dumps(data), encoding="utf-8")
    gen = CharGen(str(world), tables)
    gen.start()
    return gen


def _rolled(gen, faces, values=((6, 6, 6, 1),) * 6):
    faces.extend(face for four in values for face in four)
    return gen.attributes()


@pytest.mark.parametrize("value,result", [(1, "a"), (5, "a"), (6, "b"), (9, "b"), (30, "b")])
def test_table_lookup_takes_the_first_row_that_holds_the_value(value, result):
    assert lookup([[5, "a"], [9, "b"]], value) == result


# --- steps ------------------------------------------------------------------------

def test_attributes_are_rolled_in_order_and_only_once(tmp_path, faces):
    gen = _gen(tmp_path)
    values = [(n, n, n, 1) for n in (6, 5, 4, 3, 2, 6)]
    assert _rolled(gen, faces, values)['attributes'] == {
        "STR": 18, "CON": 15, "AGL": 12, "INT": 9, "WIL": 6, "CHA": 18}
    with pytest.raises(ValueError, match="already rolled"):
        gen.attributes()


def test_rolled_appearance_is_three_rolls_without_duplicates(tmp_path, faces):
    gen = _gen(tmp_path, {**INVENTED, "appearances": [f"u{n}" for n in range(1, 21)]})
    faces.extend([7, 2, 7])
    assert gen.detail('appearance', roll=True) == {'appearance': "u7, u2"}
    faces.extend([1, 2, 3])
    assert gen.roll_appearance() == "u1, u2, u3"
    assert gen.draft()['appearance'] == "u7, u2"      # a bare roll saves nothing


def test_two_values_may_swap_once(tmp_path, faces):
    gen = _gen(tmp_path)
    _rolled(gen, faces, [(n, n, n, 1) for n in (6, 5, 4, 3, 2, 6)])
    assert gen.swap("str", "wil")['attributes']["WIL"] == 18
    with pytest.raises(ValueError, match="already been swapped"):
        gen.swap("CON", "AGL")


def test_age_adjusts_attributes_but_never_above_18(tmp_path, faces):
    gen = _gen(tmp_path)
    _rolled(gen, faces)
    gen.age("gnarled")
    assert gen.stats(gen.draft()) == {
        "STR": 16, "CON": 16, "AGL": 16, "INT": 18, "WIL": 18, "CHA": 18}
    gen.age("Sprout")
    assert gen.stats(gen.draft())["AGL"] == 18


@pytest.mark.parametrize("roll,kin", [(4, "Mossfolk"), (5, "Reedling"), (12, "Burrower")])
def test_kin_table(tmp_path, faces, roll, kin):
    faces.append(roll)
    assert _gen(tmp_path).kin(roll=True)['kin'] == kin


@pytest.mark.parametrize("step", [
    lambda g: g.kin(), lambda g: g.profession(), lambda g: g.age(), lambda g: g.name(),
    lambda g: g.gear(), lambda g: g.detail('weakness'),
    lambda g: g.kin("Glimmer", roll=True),
])
def test_a_table_is_only_used_when_asked_for(tmp_path, faces, step):
    with pytest.raises(ValueError, match="--roll"):
        step(_gen(tmp_path))


def test_own_name_and_kin_are_kept_without_rolling(tmp_path, faces):
    gen = _gen(tmp_path)
    gen.name("My Own")
    gen.kin("glimmer")
    assert gen.draft() == {"name": "My Own", "race": "Glimmer"} and not faces


def _ready(gen, faces, profession="Trier", **kw):
    gen.kin("Quillfolk")
    gen.profession(profession, **kw)
    gen.age("Sprout")
    _rolled(gen, faces)


EIGHT = ["Tiptoe", "Paddle", "Whittling", "Chopping", "Pokery", "Fibbing"]


@pytest.mark.parametrize("skills,reason", [
    (EIGHT + ["Perching"], "exactly 8"),
    (EIGHT[:5] + ["Foraging", "Tinkering", "Haggling"], "at least 6"),
    (["Tiptoe"] * 8, "exactly 8"),
])
def test_trained_skills_are_checked(tmp_path, faces, skills, reason):
    gen = _gen(tmp_path)
    _ready(gen, faces)
    with pytest.raises(ValueError, match=reason):
        gen.skills(skills)


def test_a_finished_character_is_a_valid_sheet(tmp_path, faces):
    gen = _gen(tmp_path)
    _ready(gen, faces)
    gen.name("Wibbet", "Blackfoot")
    gen.skills(EIGHT + ["Haggling", "Tinkering"])
    with pytest.raises(ValueError, match="Blade / Club"):
        gen.gear(1)
    faces.extend([4, 3])              # rations D6, silver D6
    gen.gear(1, ["club"])
    gen.detail('appearance', "Tall")
    sheet = gen.finish()
    assert validate_character(sheet, gen.kit) == (True, [])
    assert sheet["name"] == "Wibbet Blackfoot" and sheet["features"] == ["Quillfolk knack", "Knack"]
    assert sheet["weapons"][0]["name"] == "Club" and sheet["armor"]["rating"] == 2
    assert sheet["equipment"] == ["Stone", "4 rations"] and sheet["silver"] == 3
    assert sheet["skills"]["Tiptoe"] == 14 and sheet["skills"]["Foraging"] == 7
    assert sheet["hp"]["max"] == sheet["stats"]["CON"]
    assert sheet["wp"]["max"] == sheet["stats"]["WIL"]
    assert not (gen.players.campaign_dir / "chargen.json").exists()


def test_a_magician_gets_a_school_and_free_text_spells(tmp_path, faces):
    gen = _gen(tmp_path)
    _ready(gen, faces, "Hexer", school="hexing")
    gen.name("Zubbin")
    untrained = ["Twirling", "Sidestep", "Paddle", "Perching", "Fibbing", "Tiptoe",
                 "Whittling", "Chopping"]
    with pytest.raises(ValueError, match="must be one of the trained"):
        gen.skills(untrained)
    gen.skills(["Hexing"] + untrained[:7])
    with pytest.raises(ValueError, match="3 spells"):
        gen.spells(["a"], ["b"])
    gen.spells(["a", "b", "c"], ["d", "e", "f"])
    faces.append(2)
    gen.gear(3)
    gen.detail('appearance', "Small")
    sheet = gen.finish()
    assert sheet["secondary_skills"] == {"Hexing": {"value": 14, "attribute": "INT"}}
    assert sheet["features"] == ["Quillfolk knack", "Magic"]
    assert sheet["magic"] == {"known": ["a", "b", "c"], "prepared": ["a", "b", "c"],
                              "tricks": ["d", "e", "f"]}


def _spellbook(gen):
    """Invented spells: three of the school, a general one, one too high, tricks."""
    def spell(name, school="Hexing", level=1, trick=False):
        return {"name": name, "school": school, "level": level, "trick": trick}

    spells = [spell("Mud eye"), spell("Soot veil"), spell("Wet socks", "Anything"),
              spell("Great doom", level=3), spell("Elsewhere", "Humming"),
              *[spell(n, level=0, trick=True) for n in ("Blink", "Squeak", "Sneeze")]]
    gen.players.json_ops.save_json("spells.json", {"spells": spells})
    gen.kit.ruleset.setdefault("layout", {}).setdefault("spells", {})["any_school"] = "Anything"


def test_spells_are_checked_against_the_book(tmp_path, faces):
    gen = _gen(tmp_path)
    _ready(gen, faces, "Hexer", school="hexing")
    _spellbook(gen)
    tricks = ["blink", "squeak", "sneeze"]
    for wrong in ("Great doom", "Elsewhere", "Blink", "No such"):
        with pytest.raises(ValueError, match="not a first-level spell"):
            gen.spells(["mud eye", "soot veil", wrong], tricks)
    with pytest.raises(ValueError, match="chosen twice"):
        gen.spells(["mud eye", "Mud eye", "soot veil"], tricks)
    assert gen.spells(["mud eye", "soot veil", "wet socks"], tricks) == {
        "spells": ["Mud eye", "Soot veil", "Wet socks"],
        "tricks": ["Blink", "Squeak", "Sneeze"], "checked": True}


def test_old_sheets_get_a_magic_block(tmp_path):
    gen = _gen(tmp_path)
    _spellbook(gen)
    old = {"name": "Zubbin", "stats": {"INT": 10},
           "features": ["Quillfolk knack", "Magic", "mud eye", "Blink", "Home made"]}
    gen.players.json_ops.save_json("character.json", old)
    assert list(gen.migrate_magic()["moved"]) == ["Zubbin"]
    sheet = gen.players.json_ops.load_json("character.json")
    assert sheet["features"] == ["Quillfolk knack", "Magic", "Home made"]
    assert sheet["magic"] == {"known": ["Mud eye"], "prepared": ["Mud eye"], "tricks": ["Blink"]}
    assert gen.migrate_magic() == {"moved": {}}


def test_finish_names_the_missing_step_and_protects_an_existing_sheet(tmp_path):
    gen = _gen(tmp_path)
    with pytest.raises(ValueError, match="`kin` first"):
        gen.finish()
    with pytest.raises(ValueError, match="already being created"):
        gen.start()


def test_missing_tables_are_explained(tmp_path):
    _gen(tmp_path)
    with pytest.raises(ValueError, match="creation tables are missing"):
        CharGen(str(tmp_path / "world-state"), tmp_path / "nowhere.json")


@pytest.mark.skipif(not (DATA_FILE.is_file() and LOCAL_RULES.is_file()),
                    reason="the book tables are not in the repo")
def test_every_profession_builds_from_the_real_tables(tmp_path):
    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    for number, profession in enumerate(data["professions"]):
        for gear_roll in (1, 3, 5):
            gen = _gen(tmp_path / f"{number}-{gear_roll}", data, LOCAL_RULES)
            gen.kin(roll=True)
            school = next(iter(profession.get("schools", {})), None)
            gen.profession(profession["name"], school)
            if len(profession["abilities"]) > 1:
                gen.ability(profession["abilities"][0])
            gen.age(gen.rules["ages"][1]["name"])
            gen.attributes()
            gen.name(roll=True, roll_surname=True)
            listed = profession["schools"][school] if school else profession["skills"]
            extra = [s for s in gen.kit.skills() if s not in listed]
            gen.skills(listed + extra[:10 - len(listed)])
            if school:
                gen.spells(["a", "b", "c"], ["d", "e", "f"])
            gear = profession["gear"][(gear_roll - 1) // 2]
            gen.gear(gear_roll, [item.split("/")[0] for item in gear if "/" in item])
            gen.detail('appearance', roll=True)
            sheet = gen.finish()
            assert validate_character(sheet, gen.kit) == (True, []), profession["name"]
            # Every weapon and armour in the tables must be recognised, not packed.
            known = set(data["weapons"]) | set(data["armor"]) | set(data["helmets"])
            stray = [i for i in sheet["equipment"] if data["aliases"].get(i, i) in known]
            assert not stray or len(sheet["weapons"]) == 3, (profession["name"], stray)
