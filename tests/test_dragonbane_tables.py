"""The table generator: a draft is checked strictly before anything is written.
Every name and number here is invented.
"""

import copy
import json
import random
from pathlib import Path

import pytest

from lib.dragonbane_chargen import CharGen
from lib.dragonbane_tables import SCHEMA, load_draft, merge, validate, write
from lib.schemas import validate_character

from test_dragonbane_chargen import INVENTED, TEMPLATE

RULES = json.loads(TEMPLATE.read_text(encoding="utf-8"))
LAYOUT = {**{k: "Word" for k in SCHEMA["ruleset"]["layout"] if k != "fonts"},
          "fonts": {k: "Font" for k in SCHEMA["ruleset"]["layout"]["fonts"]}}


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
])
def test_what_is_wrong_is_named(path, value, error):
    errors, _ = validate(_broken(path, value))
    assert any(error in e for e in errors), errors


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
