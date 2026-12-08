"""The table generator: a draft is checked strictly before anything is written.
Every name and number here is invented.
"""

import copy
import json
import subprocess
import random
from pathlib import Path

import pytest

from lib.dragonbane_chargen import CharGen
from lib.dragonbane_tables import (SCHEMA, layout_errors, load_draft, merge, validate,
                                   mark_metal, write, write_gear, write_pages, write_words)
from lib.schemas import validate_character

from test_dragonbane_chargen import INVENTED, TEMPLATE

RULES = json.loads(TEMPLATE.read_text(encoding="utf-8"))
NESTED = ("fonts", "spells", "treasure")
LAYOUT = {**{k: "Word" for k in SCHEMA["ruleset"]["layout"] if k not in NESTED},
          **{part: {k: "Font" for k in SCHEMA["ruleset"]["layout"][part]} for part in NESTED}}


def draft():
    return copy.deepcopy({
        "ruleset": {"skills": RULES["skills"], "creation": RULES["creation"],
                    "ability_effects": RULES["ability_effects"], "layout": LAYOUT,
                    "terms": {"session_questions": ["Did you turn up?"]}},
        "tables": INVENTED,
    })


def test_a_complete_draft_is_valid_and_lists_the_plain_gear():
    errors, notes = validate(draft())
    assert errors == []
    assert any("Stone" in n and "ordinary equipment" in n for n in notes)


def _broken(path, value):
    data = draft()
    target = data
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return data


@pytest.mark.parametrize("path,value,error", [
    (("ruleset", "skills"), [{"name": "Tiptoe", "attribute": "SMI"}], "attribute must be one of"),
    (("ruleset", "creation", "base_chance"), [[5, 3]], "reach 18"),
    (("ruleset", "creation", "kin"), [{"name": "Mossfolk", "max_roll": 4}], "movement"),
    (("ruleset", "creation", "attribute_roll"), "4T6", "dice such as"),
    (("ruleset", "terms"), {"conditions": {"tired": "x"}, "session_questions": ["q"]},
     "unknown"),
    (("ruleset", "terms"), {"ui": {"survives": "{hp} back"}, "session_questions": ["q"]},
     "unknown placeholder"),
    (("ruleset", "terms"), {"coins": {"gold": "m", "silver": "M"}, "session_questions": ["q"]},
     "listed twice"),
    (("ruleset", "terms"), {}, "session_questions"),
    (("ruleset", "layout"), {"hp": "HP"}, "layout.ferocity"),
    (("ruleset", "push_rolls"), False, "come from the book"),
    (("tables", "kin"), {}, "tables.kin is missing"),
    (("tables", "aliases"), {"Shiv": "Nothing"}, "not a weapon"),
    (("tables", "armor"), {"Mail": {"name": "Mail", "rating": 2, "bane_on": ["Lurking"]}},
     "not a skill"),
    (("tables", "professions"), [{**INVENTED["professions"][0], "skills": ["Lurking"]}],
     "not a listed skill"),
    (("tables", "professions"), [{**INVENTED["professions"][0], "gear": [["Stone"]]}],
     "three lists"),
    (("tables", "weaknesses"), [], "tables.weaknesses"),
    (("tables", "mementos"), ["A but\u00adton"], "soft hyphens"),
    (("tables", "professions"), [{**INVENTED["professions"][0],
                                  "gear": [["D8 silver"], ["Stone"], ["Stone"]]}],
     "money belongs"),
])
def test_what_is_wrong_is_named(path, value, error):
    errors, _ = validate(_broken(path, value))
    assert any(error in e for e in errors), errors


@pytest.mark.parametrize("path,value,error", [
    (("ruleset", "layout"), {**LAYOUT, "treasure": {"gold": "m"}}, "layout.treasure"),
    (("ruleset", "layout"), {**LAYOUT, "ferocity_short": ""}, "layout.ferocity_short"),
    (("ruleset", "layout"), {**LAYOUT, "spells": {**LAYOUT["spells"], "reactive": 1}},
     "layout.spells.reactive"),
    (("ruleset", "terms"), {"items": {"ration": "ration"}, "session_questions": ["q"]},
     "right after the number"),
    (("ruleset", "terms"), {"items": {"ration": "trail biscuit"}, "session_questions": ["q"]},
     "right after the number"),
])
def test_a_wrong_optional_or_item_word_is_named(path, value, error):
    data = _broken(path, value)
    data["tables"] = copy.deepcopy(data["tables"])
    data["tables"]["professions"][0]["gear"][0] = ["D6 trail rations"]
    errors, _ = validate(data)
    assert any(error in e for e in errors), errors


def test_optional_words_may_be_left_out_and_missing_item_words_are_noted():
    data = draft()
    layout = data["ruleset"]["layout"]
    del layout["treasure"], layout["ferocity_short"], layout["spells"]["reactive"]
    data["ruleset"]["terms"]["items"] = {"ration": "trail"}
    data["tables"]["professions"][0]["gear"][0] = ["D6 trail rations"]
    errors, notes = validate(data)
    assert errors == []
    assert any("bandage" in n for n in notes) and any("reactive" in n for n in notes)


def test_a_ration_word_no_gear_line_counts_is_noted():
    data = draft()
    data["tables"] = copy.deepcopy(data["tables"])
    data["tables"]["professions"][0]["gear"][0] = ["D6 trail rations"]
    data["ruleset"]["terms"]["items"] = {"ration": "supper"}
    assert any("supper" in n for n in validate(data)[1])


def test_the_schema_skeleton_shows_every_part_a_draft_needs():
    assert set(draft()["ruleset"]) == set(SCHEMA["ruleset"])
    assert set(INVENTED) == set(SCHEMA["tables"])


def test_draft_files_add_to_each_other(tmp_path):
    assert merge({"a": [1], "b": {"c": 1}}, {"a": [2], "b": {"d": 2}}) == {
        "a": [1, 2], "b": {"c": 1, "d": 2}}
    first, second = tmp_path / "a.json", tmp_path / "b.json"
    first.write_text(json.dumps({"tables": {"trinkets": ["x"]}}))
    second.write_text(json.dumps({"tables": {"trinkets": ["y"]}}))
    assert load_draft([str(first), str(second)])["tables"]["trinkets"] == ["x", "y"]
    first.write_text(json.dumps({"skills": []}))
    with pytest.raises(ValueError, match="top keys"):
        load_draft([str(first)])


def _campaign(tmp_path):
    world = tmp_path / "world-state"
    campaign = world / "campaigns" / "dragonbane"
    campaign.mkdir(parents=True)
    (world / "active-campaign.txt").write_text("dragonbane")
    (campaign / "campaign-overview.json").write_text("{}")
    (campaign / "ruleset.json").write_text(json.dumps(
        {"name": "My table", "resolution": "d20-roll-under", "push_rolls": False,
         "progression": {"model": "skill-marks"}, "skills": []}))
    return world, campaign


def test_written_tables_are_enough_to_create_a_character(tmp_path, monkeypatch):
    world, campaign = _campaign(tmp_path)
    private = tmp_path / "private"
    write(draft(), campaign, private)
    saved = json.loads((campaign / "ruleset.json").read_text())
    assert saved["name"] == "My table" and saved["push_rolls"] is False
    assert saved["skills"] == RULES["skills"]

    monkeypatch.setattr(random, "randint", lambda low, high: high)
    gen = CharGen(str(world), private / "chargen.json")
    gen.start()
    gen.kin(roll=True)
    gen.profession("Trier")
    gen.age("Sprout")
    gen.attributes()
    gen.name(roll=True)
    gen.skills(["Tiptoe", "Paddle", "Whittling", "Chopping", "Pokery", "Fibbing",
                "Haggling", "Tinkering"])
    gen.gear(1, ["club"])
    gen.detail('appearance', roll=True)
    sheet = gen.finish()
    assert validate_character(sheet, gen.kit) == (True, [])


def test_nothing_is_written_from_a_bad_draft_or_over_old_files(tmp_path):
    _, campaign = _campaign(tmp_path)
    private = tmp_path / "private"
    with pytest.raises(ValueError, match="not valid"):
        write(_broken(("tables", "kin"), {}), campaign, private)
    assert not private.exists()
    write(draft(), campaign, private)
    with pytest.raises(ValueError, match="would overwrite"):
        write(draft(), campaign, private)
    write(draft(), campaign, private, replace=True)
    assert list(private.glob("chargen.json.bak-*"))
    assert list(campaign.glob("ruleset.json.bak-*"))


def test_updating_the_gear_leaves_everything_else(tmp_path):
    _, campaign = _campaign(tmp_path)
    private = tmp_path / "private"
    with pytest.raises(ValueError, match="no tables"):
        write_gear(draft(), private)
    write(draft(), campaign, private)
    rules = (campaign / "ruleset.json").read_text(encoding="utf-8")
    changed = draft()
    changed["tables"]["weapons"]["Invented pike"] = {"grip": "2h", "damage": "D12"}
    changed["tables"]["mementos"] = ["something else"] * 20
    write_gear(changed, private)
    saved = json.loads((private / "chargen.json").read_text(encoding="utf-8"))
    assert "Invented pike" in saved["weapons"]
    assert saved["mementos"] == INVENTED["mementos"]
    assert (campaign / "ruleset.json").read_text(encoding="utf-8") == rules
    assert list(private.glob("chargen.json.bak-*"))


def test_adding_layout_words_leaves_everything_else(tmp_path):
    _, campaign = _campaign(tmp_path)
    private = tmp_path / "private"
    write(draft(), campaign, private)
    before = json.loads((campaign / "ruleset.json").read_text(encoding="utf-8"))
    with pytest.raises(ValueError, match="layout.spells.level"):
        write_words("layout", {"ruleset": {"layout": {"spells": {"level": ""}}}}, campaign, private)
    write_words("layout", {"ruleset": {"layout": {"spells": {"level": "Rank"}}}}, campaign, private)
    after = json.loads((campaign / "ruleset.json").read_text(encoding="utf-8"))
    assert after["layout"]["spells"]["level"] == "Rank"
    before["layout"]["spells"]["level"] = "Rank"
    assert after == before


def test_a_layout_must_read_every_ability_the_tables_name():
    data = draft()
    named = {a for k in data["tables"]["kin"].values() for a in k["abilities"]}
    named |= {a for p in data["tables"]["professions"] for a in p["abilities"]}
    named |= {e["ability"] for e in data["ruleset"]["ability_effects"]}
    read = [{"name": a.capitalize(), "description": "Text."} for a in named]
    monster = {"size": "Big", "movement": "8", "armor": None}
    errors = layout_errors(data, read[1:], [monster])
    assert any("not read from the PDF" in e for e in errors)
    assert any("layout.armor" in e for e in errors)
    assert layout_errors(data, read, [{**monster, "armor": 2}]) == []
    assert any("no monster" in e for e in layout_errors(data, read, []))


def test_a_partly_translated_ui_is_pointed_out():
    data = _broken(("ruleset", "terms"),
                   {"ui": {"hp": "Vigour"}, "session_questions": ["q"]})
    errors, notes = validate(data)
    assert errors == [] and any("still English" in n for n in notes)


def test_page_text_has_no_soft_hyphens(tmp_path, monkeypatch):
    import lib.dragonbane_tables as tables

    book = tmp_path / "book.pdf"
    book.write_bytes(b"")
    monkeypatch.setattr(tables, "read_pages", lambda pdf: ["ra\u00adtions"])
    write_pages(str(book), tmp_path / "out")
    assert (tmp_path / "out" / "001.txt").read_text(encoding="utf-8") == "rations"


def test_gear_matches_the_tables_whatever_its_case(tmp_path, monkeypatch):
    world, campaign = _campaign(tmp_path)
    private = tmp_path / "private"
    data = draft()
    data["tables"]["weapons"]["Prod Stick"] = {"grip": "1h", "damage": "D6", "features": []}
    data["tables"]["professions"][0]["gear"][0] = ["prod stick", "stone"]
    write(data, campaign, private)

    monkeypatch.setattr(random, "randint", lambda low, high: high)
    gen = CharGen(str(world), private / "chargen.json")
    gen.start()
    gen.kin(roll=True)
    gen.profession(data["tables"]["professions"][0]["name"])
    gen.age("Sprout")
    gen.attributes()
    gen.name(roll=True)
    gen.skills(["Tiptoe", "Paddle", "Whittling", "Chopping", "Pokery", "Fibbing",
                "Haggling", "Tinkering"])
    assert gen.gear(1)["items"] == ["Prod stick", "Stone"]
    gen.detail('appearance', roll=True)
    sheet = gen.finish()
    assert [w["name"] for w in sheet["weapons"]] == ["Prod Stick"]
    assert sheet["equipment"] == ["Stone"]


def test_metal_marks_are_set_and_survive_a_gear_update(tmp_path):
    private = tmp_path / "private"
    write(draft(), private=private)
    tables = json.loads((private / "chargen.json").read_text(encoding="utf-8"))
    first, *_ = tables["weapons"]
    result = mark_metal([first], [], private)
    assert result["marked"] == 1 and first not in result["unmarked"]
    with pytest.raises(ValueError, match="not in the gear tables"):
        mark_metal(["No such"], [], private)
    write_gear(draft(), private)
    tables = json.loads((private / "chargen.json").read_text(encoding="utf-8"))
    assert tables["weapons"][first]["metal"] is True


@pytest.mark.parametrize("flag", [["--into", "tried"], ["--into=tried"]])
def test_a_relative_into_folder_is_the_callers(tmp_path, flag):
    (tmp_path / "draft.json").write_text(json.dumps(draft()), encoding="utf-8")
    script = Path(__file__).parent.parent / "tools" / "gm-extract.sh"
    done = subprocess.run(["bash", str(script), "tables-write", "draft.json", *flag],
                          cwd=tmp_path, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert (tmp_path / "tried" / "chargen.json").is_file()


def test_copies_made_in_the_same_second_do_not_replace_each_other(tmp_path, monkeypatch):
    import lib.dragonbane_tables as module

    class Frozen(module.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2000, 1, 1)

    monkeypatch.setattr(module, "datetime", Frozen)
    _, campaign = _campaign(tmp_path)
    private = tmp_path / "private"
    write(draft(), campaign, private)
    for word in ("One", "Two", "Three"):
        write_words("layout", {"ruleset": {"layout": {"hp": word}}}, campaign, private)
    copies = sorted(private.glob("ruleset.json.bak-*"))
    kept = {json.loads(c.read_text(encoding="utf-8"))["layout"]["hp"] for c in copies}
    assert len(copies) == 3 and kept == {"Word", "One", "Two"}
