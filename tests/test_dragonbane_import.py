"""Tests for importing ready-made characters. Everything in them is invented."""

import copy
import json

import pytest

from lib.dragonbane_import import import_characters
from tests.test_dragonbane_chargen import _gen

SPELLS = {"spells": [{"name": "Fizzle", "trick": False, "level": 1},
                     {"name": "Blink", "trick": True, "level": 0}]}


def _entry(name, **extra):
    return {
        "name": name, "kin": "Mossfolk", "age": "Sprout", "profession": "Trier",
        "attributes": {a: 12 for a in ("STR", "CON", "AGL", "INT", "WIL", "CHA")},
        "damage_bonus": {"STR": None, "AGL": "D4"}, "movement": 10, "hp": 12, "wp": 12,
        "abilities": ["Knack"], "skills": {"Tiptoe": 12}, "weapon_skills": {"Chopping": 10},
        "weapons": [{"name": "Blade", "grip": "1h", "range": 2, "damage": "D8",
                     "durability": 9, "features": "sharp, thin"}],
        "coins": {"silver": 3}, "background": "You walked to Elsewhere.", **extra}


def _write(tmp_path, name, data):
    path = tmp_path / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


@pytest.fixture
def gen(tmp_path):
    made = _gen(tmp_path)
    made.players.json_ops.save_json("spells.json", SPELLS)
    return made


def _file(tmp_path, *entries):
    return _write(tmp_path, "ready.json", {"characters": list(entries)})


def test_one_is_the_player_and_the_rest_are_companions(tmp_path, gen):
    path = _file(tmp_path, _entry("Ada", spells=["blink", "Fizzle"]), _entry("Bo"))
    edits = _write(tmp_path, "edits.json", {"Bo": {"Elsewhere": "Here"}})
    result = import_characters(gen, path, "Ada", edits=edits)
    assert result == {"player_character": "Ada", "companions": ["Bo"]}
    pc = gen.players.json_ops.load_json("character.json")
    assert pc["magic"] == {"known": ["Fizzle"], "prepared": ["Fizzle"], "tricks": ["Blink"]}
    assert pc["skills"] == {"Tiptoe": 12, "Chopping": 10}
    assert pc["weapons"][0]["features"] == ["Sharp", "Thin"]
    assert (pc["silver"], pc["gold"]) == (3, 0)
    bo = gen.players.json_ops.load_json("npcs.json")["Bo"]
    assert bo["is_party_member"]
    assert bo["character_sheet"]["background"] == "You walked to Here."


def test_a_key_map_reads_a_file_in_another_language(tmp_path, gen):
    keys = {"gestalter": "characters", "namn": "name"}
    entry = _entry("Ada")
    entry["namn"] = entry.pop("name")
    path = _write(tmp_path, "ready.json", {"gestalter": [entry]})
    import_characters(gen, path, "Ada", keys=_write(tmp_path, "keys.json", keys))
    assert gen.players.json_ops.load_json("character.json")["name"] == "Ada"


@pytest.mark.parametrize("change,message", [
    ({"skills": {"Juggling": 5}}, "does not have"),
    ({"spells": ["Boom"]}, "not in spells.json"),
])
def test_nothing_is_saved_when_one_character_is_wrong(tmp_path, gen, change, message):
    bad = {**copy.deepcopy(_entry("Bo")), **change}
    with pytest.raises(ValueError, match=message):
        import_characters(gen, _file(tmp_path, _entry("Ada"), bad), "Ada")
    assert not gen.players.character_file.exists()
    assert not gen.players.json_ops.load_json("npcs.json")


def test_an_existing_character_is_kept_without_replace(tmp_path, gen):
    path = _file(tmp_path, _entry("Ada"))
    import_characters(gen, path, "Ada")
    with pytest.raises(ValueError, match="--replace"):
        import_characters(gen, path, "Ada")
    import_characters(gen, path, "Ada", replace=True)
