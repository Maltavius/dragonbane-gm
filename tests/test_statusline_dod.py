"""The Drakar och Demoner branch of tools/gm-statusline.sh, run against made-up sheets."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "tools/gm-statusline.sh"
SHEET = {"name": "Berimund", "race": "Människa", "class": "Jägare",
         "hp": {"current": 13, "max": 13}, "vp": {"current": 14, "max": 14},
         "rustning": {"skyddsvarde": 1}, "hjalm": None,
         "gold": 0, "silver": 3, "koppar": 5, "conditions": [],
         "dodsslag": {"lyckade": 1, "misslyckade": 2}}


def render(tmp_path, sheet, model="d20-roll-under"):
    (tmp_path / "tools").mkdir()
    shutil.copy(SCRIPT, tmp_path / "tools")
    camp = tmp_path / "world-state/campaigns/dod"
    camp.mkdir(parents=True)
    (tmp_path / "world-state/active-campaign.txt").write_text("dod")
    (camp / "ruleset.json").write_text(json.dumps({"resolution": {"model": model}}))
    text = sheet if isinstance(sheet, str) else json.dumps(sheet, ensure_ascii=False)
    (camp / "character.json").write_text(text)
    (camp / "campaign-overview.json").write_text(json.dumps(
        {"current_date": "2:a dagen", "time_of_day": "Morgon",
         "player_position": {"current_location": "Tre hjortar"}}))
    done = subprocess.run(["bash", str(tmp_path / "tools/gm-statusline.sh")],
                          input="{}", capture_output=True, text=True, check=True)
    assert done.stderr == ""
    return re.sub(r"\x1b\[[0-9;]*m", "", done.stdout)


def test_full_sheet_has_no_level_ac_xp_or_gp(tmp_path):
    out = render(tmp_path, SHEET)
    assert "⚔ Berimund  Människa Jägare  ·  Tre hjortar" in out
    assert "KP ██████████ 13/13 │ VP 14/14 │ Rustning 1 │ 0 gm 3 sm 5 km │ Oskadd" in out
    assert "2:a dagen · Morgon" in out
    for gone in ("Lv", "AC", "XP", "gp"):
        assert gone not in out


@pytest.mark.parametrize("kp,word", [(15, "Oskadd"), (14, "Sårad"), (6, "Sårad"),
                                     (5, "Svårt sårad"), (1, "Svårt sårad")])
def test_status_word_by_kp(tmp_path, kp, word):
    out = render(tmp_path, {**SHEET, "hp": {"current": kp, "max": 20}})
    assert f"km │ {word}\n" in out


def test_dying_helmet_and_conditions(tmp_path):
    out = render(tmp_path, {**SHEET, "hp": {"current": 0, "max": 13},
                            "hjalm": {"skyddsvarde": 2}, "conditions": ["Arg", "Rädd"]})
    assert "Rustning 3 (varav hjälm 2)" in out
    assert "Döende · dödsslag 1 lyckade / 2 misslyckade · Arg, Rädd" in out


def test_helmet_without_armour_is_the_whole_value(tmp_path):
    out = render(tmp_path, {**SHEET, "rustning": None, "hjalm": {"skyddsvarde": 2}})
    assert "Rustning 2 (varav hjälm 2)" in out


def test_dead(tmp_path):
    out = render(tmp_path, {**SHEET, "status": "dead", "hp": {"current": 0, "max": 13}})
    assert "km │ Död\n" in out


@pytest.mark.parametrize("sheet", [{}, "not json"])
def test_missing_or_broken_sheet_shows_dashes(tmp_path, sheet):
    out = render(tmp_path, sheet)
    assert "KP ░░░░░░░░░░ –/– │ VP –/– │ Rustning – │ – gm – sm – km │ –" in out


def test_other_campaigns_keep_the_old_layout(tmp_path):
    out = render(tmp_path, {**SHEET, "level": 3}, model="d20-vs-dc")
    assert "Lv3" in out and "XP" in out
