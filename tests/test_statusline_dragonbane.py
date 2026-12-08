"""The roll-under branch of tools/gm-statusline.sh, run against made-up sheets."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "tools/gm-statusline.sh"
SHEET = {"name": "Berimund", "race": "Mossfolk", "class": "Tester",
         "hp": {"current": 13, "max": 13}, "wp": {"current": 14, "max": 14},
         "armor": {"rating": 1}, "helmet": None,
         "gold": 0, "silver": 3, "copper": 5, "conditions": [],
         "death_rolls": {"successes": 1, "failures": 2}}


def render(tmp_path, sheet, model="d20-roll-under", party=None, focus=None):
    (tmp_path / "tools").mkdir()
    shutil.copy(SCRIPT, tmp_path / "tools")
    camp = tmp_path / "world-state/campaigns/dod"
    camp.mkdir(parents=True)
    (tmp_path / "world-state/active-campaign.txt").write_text("dod")
    (camp / "ruleset.json").write_text(json.dumps({"resolution": {"model": model}}))
    text = sheet if isinstance(sheet, str) else json.dumps(sheet, ensure_ascii=False)
    (camp / "character.json").write_text(text)
    (camp / "campaign-overview.json").write_text(json.dumps(
        {"current_date": "Day 2", "time_of_day": "Morning",
         "player_position": {"current_location": "The Three Pots"},
         "preferences": {"status_focus": focus}}))
    (camp / "npcs.json").write_text(json.dumps(party or {}))
    done = subprocess.run(["bash", str(tmp_path / "tools/gm-statusline.sh")],
                          input="{}", capture_output=True, text=True, check=True)
    assert done.stderr == ""
    return re.sub(r"\x1b\[[0-9;]*m", "", done.stdout)


def test_full_sheet_has_no_level_ac_xp_or_gp(tmp_path):
    out = render(tmp_path, SHEET)
    assert "⚔ Berimund  Mossfolk Tester  ·  The Three Pots" in out
    assert "HP ██████████ 13/13 │ WP 14/14 │ Armor 1 │ 0 gc 3 sc 5 cc │ Unhurt" in out
    assert "Day 2 · Morning" in out
    for gone in ("Lv", "AC", "XP", "gp"):
        assert gone not in out


@pytest.mark.parametrize("kp,word", [(15, "Unhurt"), (14, "Wounded"), (6, "Wounded"),
                                     (5, "Badly wounded"), (1, "Badly wounded")])
def test_status_word_by_hp(tmp_path, kp, word):
    out = render(tmp_path, {**SHEET, "hp": {"current": kp, "max": 20}})
    assert f"cc │ {word}\n" in out


def test_dying_helmet_and_conditions(tmp_path):
    out = render(tmp_path, {**SHEET, "hp": {"current": 0, "max": 13},
                            "helmet": {"rating": 2}, "conditions": ["angry", "scared"]})
    assert "Armor 3 (helmet 2)" in out
    assert "Dying · death rolls 1 successes / 2 failures · angry, scared" in out


def test_helmet_without_armour_is_the_whole_value(tmp_path):
    out = render(tmp_path, {**SHEET, "armor": None, "helmet": {"rating": 2}})
    assert "Armor 2 (helmet 2)" in out


def test_dead(tmp_path):
    out = render(tmp_path, {**SHEET, "status": "dead", "hp": {"current": 0, "max": 13}})
    assert "cc │ Dead\n" in out


@pytest.mark.parametrize("sheet", [{}, "not json"])
def test_missing_or_broken_sheet_shows_dashes(tmp_path, sheet):
    out = render(tmp_path, sheet)
    assert "HP ░░░░░░░░░░ –/– │ WP –/– │ Armor – │ – gc – sc – cc │ –" in out


def test_other_campaigns_keep_the_old_layout(tmp_path):
    out = render(tmp_path, {**SHEET, "level": 3}, model="d20-vs-dc")
    assert "Lv3" in out and "XP" in out


PARTY = {"Urd": {"is_party_member": True, "character_sheet": {
             "race": "Stonefolk", "class": "Brawler", "hp": {"current": 4, "max": 13},
             "wp": {"current": 9, "max": 9}, "conditions": ["angry"],
             "weapons": [{"name": "Pan"}]}},
         "Barman": {"description": "no sheet"}}


def test_weapons_at_hand_and_the_held_one_is_marked(tmp_path):
    sheet = {**SHEET, "weapons": [{"name": "Knife"}, {"name": "Bow"}], "holding": ["Bow"]}
    out = render(tmp_path, sheet)
    assert "At hand Knife · Bow\n" in out


def test_companions_are_listed_to_the_right(tmp_path):
    out = render(tmp_path, SHEET, party=PARTY)
    first = next(line for line in out.splitlines() if line.startswith("⚔"))
    rule = out.splitlines()[0]
    assert first.endswith("   Urd 4/13 angry") and "Barman" not in out
    assert len(first) == len(rule)
    assert not any(line.startswith(" ") for line in out.splitlines())


def test_focus_swaps_the_main_panel(tmp_path):
    out = render(tmp_path, SHEET, party=PARTY, focus="Urd")
    assert "⚔ Urd  Stonefolk Brawler" in out and "HP ███░░░░░░░ 4/13" in out
    assert "At hand Pan" in out and "   Berimund 13/13" in out


def test_an_unknown_focus_shows_the_player_character(tmp_path):
    assert "⚔ Berimund" in render(tmp_path, SHEET, party=PARTY, focus="Gone")
