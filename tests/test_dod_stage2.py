"""Tests for Drakar och Demoner combat, encumbrance, death-roll bookkeeping and
the book parsers. The parser tests use invented text in the books' layout.
"""

import json
import random
import shutil
from pathlib import Path

import pytest

from lib import dod_books as books
from lib.game_core import carry_load
from lib.player_manager import PlayerManager

ROOT = Path(__file__).parent.parent
TEMPLATE = ROOT / "world-kits" / "drakar-och-demoner" / "ruleset.json"
FIXTURES = ROOT / "tests" / "fixtures" / "dod"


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


MONSTER = {"namn": "Testodjur", "handlingskraft": 2, "storlek": "Stor", "forflyttning": "10",
           "skydd": None, "kp": 20, "formagor": "",
           "attacker": [{"t6": n, "namn": f"Attack {n}", "text": "Påhittad."} for n in range(1, 7)]}


def _world(tmp_path, **changes):
    world = tmp_path / "world-state"
    campaign = world / "campaigns" / "dod"
    campaign.mkdir(parents=True)
    (world / "active-campaign.txt").write_text("dod", encoding="utf-8")
    shutil.copy(TEMPLATE, campaign / "ruleset.json")
    sheet = json.loads((FIXTURES / "orla.json").read_text(encoding="utf-8"))
    (campaign / "character.json").write_text(json.dumps({**sheet, **changes}), encoding="utf-8")
    (campaign / "monsters.json").write_text(json.dumps([MONSTER]), encoding="utf-8")
    return str(world)


def _combat(tmp_path, monkeypatch):
    # dod_combat is imported the way the CLI imports it: with lib/ on the path.
    monkeypatch.syspath_prepend(str(ROOT / "lib"))
    from dod_combat import DodCombat
    combat = DodCombat(_world(tmp_path))
    combat.start()
    return combat


# --- initiative -------------------------------------------------------------------

def test_everyone_draws_and_a_monster_draws_per_handlingskraft(tmp_path, monkeypatch, faces):
    combat = _combat(tmp_path, monkeypatch)
    combat.add_pc()
    combat.add_enemy("Bandit", 10)
    combat.add_monster("testodjur")
    faces.extend([5, 1, 1, 1])
    turns = combat.initiative()['turns']
    assert [(t['card'], t['names'][0]) for t in turns] == [
        (1, "Bandit"), (2, "Testodjur"), (3, "Testodjur"), (5, "Orla Månsilver")]


def test_a_group_shares_one_card(tmp_path, monkeypatch, faces):
    combat = _combat(tmp_path, monkeypatch)
    for _ in range(3):
        combat.add_enemy("Svartalf", 8, group="alfer")
    faces.append(4)
    assert combat.initiative()['turns'] == [
        {'card': 4, 'names': ["Svartalf", "Svartalf 2", "Svartalf 3"]}]


def test_more_than_ten_cards_is_refused(tmp_path, monkeypatch):
    combat = _combat(tmp_path, monkeypatch)
    for _ in range(11):
        combat.add_enemy("Bandit", 5)
    with pytest.raises(ValueError, match="only 10"):
        combat.initiative()


def test_a_surprise_attacker_chooses_the_card(tmp_path, monkeypatch, faces):
    combat = _combat(tmp_path, monkeypatch)
    combat.add_pc()
    combat.add_enemy("Bandit", 5)
    faces.append(1)
    turns = combat.initiative({"Orla Månsilver": [1]})['turns']
    assert [(t['card'], t['names'][0]) for t in turns] == [(1, "Orla Månsilver"), (2, "Bandit")]


def test_a_new_round_redraws_and_skips_the_fallen(tmp_path, monkeypatch, faces):
    combat = _combat(tmp_path, monkeypatch)
    combat.add_pc()
    combat.add_enemy("Bandit", 5)
    faces.extend([1, 1])
    combat.initiative()
    combat.modify_hp("Bandit", -5)
    faces.append(7)
    data = combat.next_turn()
    assert data['round'] == 2 and data['turns'] == [{'card': 7, 'names': ["Orla Månsilver"]}]


def test_pc_damage_belongs_on_the_sheet(tmp_path, monkeypatch):
    combat = _combat(tmp_path, monkeypatch)
    combat.add_pc()
    with pytest.raises(ValueError, match="gm-player"):
        combat.modify_hp("Orla Månsilver", -3)
    assert "15/15 KP" in combat.header()


# --- monster attacks --------------------------------------------------------------

def test_a_repeated_roll_moves_to_the_next_attack(tmp_path, monkeypatch, faces):
    combat = _combat(tmp_path, monkeypatch)
    combat.add_monster("Testodjur")
    faces.extend([6, 6])
    assert combat.attack("Testodjur")['t6'] == 6
    assert combat.attack("Testodjur")['t6'] == 1


def test_a_chosen_repeat_is_refused(tmp_path, monkeypatch):
    combat = _combat(tmp_path, monkeypatch)
    combat.add_monster("Testodjur")
    combat.attack("Testodjur", choose=3)
    with pytest.raises(ValueError, match="never repeats"):
        combat.attack("Testodjur", choose=3)


def test_two_of_a_kind_are_tracked_separately(tmp_path, monkeypatch, faces):
    combat = _combat(tmp_path, monkeypatch)
    combat.add_monster("Testodjur")
    second = combat.add_monster("Testodjur", handlingskraft=3, kp=30)
    assert second['name'] == "Testodjur 2" and second['hp_max'] == 30
    faces.extend([2, 2])
    assert combat.attack("Testodjur")['t6'] == 2
    assert combat.attack("Testodjur 2")['t6'] == 2


def test_unknown_monster_is_an_error(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="no monster"):
        _combat(tmp_path, monkeypatch).add_monster("Nessie")


# --- death-roll bookkeeping -------------------------------------------------------

def _sheet(world):
    return json.loads((Path(world) / "campaigns/dod/character.json").read_text(encoding="utf-8"))


def test_damage_at_zero_kp_is_a_failed_death_roll(tmp_path):
    world = _world(tmp_path, hp={"current": 0, "max": 15}, status="dying")
    PlayerManager(world).modify_hp("Orla Månsilver", -4)
    assert _sheet(world)["dodsslag"] == {"lyckade": 0, "misslyckade": 1}


def test_healing_above_zero_clears_the_death_rolls(tmp_path):
    world = _world(tmp_path, hp={"current": 0, "max": 15}, status="dying",
                   dodsslag={"lyckade": 1, "misslyckade": 2})
    PlayerManager(world).modify_hp("Orla Månsilver", 3)
    assert _sheet(world)["dodsslag"] == {"lyckade": 0, "misslyckade": 0}


# --- encumbrance ------------------------------------------------------------------

def test_capacity_is_half_strength_rounded_up_plus_a_backpack():
    assert carry_load({"stats": {"STY": 13}})['capacity'] == 7
    load = carry_load({"stats": {"STY": 13}, "equipment": ["Ryggsäck", "Rep"]})
    assert load == {'used': 1, 'capacity': 9, 'overloaded': False}


def test_weights_rations_and_coins():
    load = carry_load({"stats": {"STY": 8}, "equipment": ["Tält", "5 ransoner mat", "Fackla"],
                       "vikter": {"Tält": 2}, "gold": 40, "silver": 70, "koppar": 99})
    assert load == {'used': 7, 'capacity': 4, 'overloaded': True}


@pytest.mark.parametrize("sty,capacity", [(8, 4), (13, 7), (16, 8), (17, 9)])
def test_capacity_rounds_half_strength_up(sty, capacity):
    assert carry_load({"stats": {"STY": sty}})['capacity'] == capacity


# --- book parsers -----------------------------------------------------------------

def _line(text, font="MinionPro-Regular", column=0, page=1, top=100.0, x0=62.0):
    return books.Line(page, column, top, x0, 10.0, font, text)


def test_hero_and_kin_abilities():
    found = books.parse_abilities([
        _line("PÅHITTAD KONST", "Hideout-Bold"),
        _line("✦ Krav: Simma FV 12", "ZapfDingbatsStd"),
        _line("✦ Viljepoäng: 3", "ZapfDingbatsStd"),
        _line("En påhittad be-"), _line("skrivning."),
        _line("FÖRMÅGA: PLASK", "Hideout-Bold"),
        _line("✦ Viljepoäng: —", "ZapfDingbatsStd"),
        _line("Fördel i", "Hideout-Regular"),
        _line("SIMMA alltid.", "Hideout-SemiBold"),
        _line("NÄSTA RUBRIK", "Hideout-Bold"),
    ])
    assert [(a['namn'], a['typ'], a['krav'], a['vp'], a['beskrivning']) for a in found] == [
        ("Påhittad konst", "hjälte", "Simma FV 12", 3, "En påhittad beskrivning."),
        ("Plask", "släkte", None, None, "Fördel i SIMMA alltid.")]


def _monster_page(page, title, table=True):
    lines = [books.Line(page, -1, 80, 200, 34, "Hideout-Black", title),
             _line("Handlingskraft: 2 Storlek: Stor", "Hideout-Bold", 0, page, 500, 85),
             _line("Förfl: 12 Skydd: — KP: 30", "Hideout-Bold", 0, page, 515, 85),
             _line("Vingar: påhittade.", "Hideout-Bold", 0, page, 530, 85)]
    if table:
        for n in range(1, 7):
            lines.append(_line(f"{n} {title} hugg {n}! Text", "Hideout-Regular", 1, page,
                               100 + n * 20, 325))
            lines.append(_line("fortsätter här.", "Hideout-Regular", 1, page, 110 + n * 20, 337))
    return lines


def test_monster_stat_block_and_attack_table():
    monsters, problems = books.parse_monsters(_monster_page(1, "ODJUR"))
    assert problems == []
    m = monsters[0]
    assert (m['namn'], m['handlingskraft'], m['storlek'], m['forflyttning'], m['skydd'],
            m['kp']) == ("Odjur", 2, "Stor", "12", None, 30)
    assert m['formagor'] == "Vingar: påhittade."
    assert len(m['attacker']) == 6 and m['attacker'][0]['text'] == "Text fortsätter här."


def test_an_unreadable_table_does_not_shift_the_others():
    lines = _monster_page(1, "ETT", table=False) + _monster_page(2, "TVÅ") + _monster_page(3, "TRE")
    monsters, problems = books.parse_monsters(lines)
    assert [(m['namn'], m['attacker'][0]['namn']) for m in monsters] == [
        ("Två", "TVÅ hugg 1"), ("Tre", "TRE hugg 1")]
    assert problems == [{"sida": 1, "problem": "attacktabell saknas"}]


def test_the_first_source_wins_on_duplicate_names():
    first, second = {"namn": "Jättespindel", "kp": 1}, {"namn": "Jättes Pindel", "kp": 2}
    assert books.merge_by_name([[first], [second]]) == [first]
