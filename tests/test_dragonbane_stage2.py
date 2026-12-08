"""Tests for Dragonbane combat, encumbrance, death-roll bookkeeping and
the book parsers. The parser tests use invented text in the books' layout.
"""

import json
import random
import shutil
from pathlib import Path

import pytest

from lib import dragonbane_books as books
from lib.game_core import carry_load
from lib.player_manager import PlayerManager

ROOT = Path(__file__).parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "dragonbane"
TEMPLATE = FIXTURES / "ruleset.json"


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


MONSTER = {"name": "Testbeast", "ferocity": 2, "size": "Large", "movement": "10",
           "armor": None, "hp": 20, "abilities": "",
           "attacks": [{"d6": n, "name": f"Attack {n}", "text": "Invented."} for n in range(1, 7)]}


def _world(tmp_path, **changes):
    world = tmp_path / "world-state"
    campaign = world / "campaigns" / "dod"
    campaign.mkdir(parents=True)
    (world / "active-campaign.txt").write_text("dod", encoding="utf-8")
    shutil.copy(TEMPLATE, campaign / "ruleset.json")
    sheet = json.loads((FIXTURES / "pip.json").read_text(encoding="utf-8"))
    (campaign / "character.json").write_text(json.dumps({**sheet, **changes}), encoding="utf-8")
    (campaign / "monsters.json").write_text(json.dumps([MONSTER]), encoding="utf-8")
    return str(world)


def _combat(tmp_path, monkeypatch):
    # dragonbane_combat is imported the way the CLI imports it: with lib/ on the path.
    monkeypatch.syspath_prepend(str(ROOT / "lib"))
    from dragonbane_combat import DragonbaneCombat
    combat = DragonbaneCombat(_world(tmp_path))
    combat.start()
    return combat


# --- initiative -------------------------------------------------------------------

def test_everyone_draws_and_a_monster_draws_per_ferocity(tmp_path, monkeypatch, faces):
    combat = _combat(tmp_path, monkeypatch)
    combat.add_pc()
    combat.add_enemy("Bandit", 10)
    combat.add_monster("testbeast")
    faces.extend([5, 1, 1, 1])
    turns = combat.initiative()['turns']
    assert [(t['card'], t['names'][0]) for t in turns] == [
        (1, "Bandit"), (2, "Testbeast"), (3, "Testbeast"), (5, "Pip Larkspur")]


def test_a_group_shares_one_card(tmp_path, monkeypatch, faces):
    combat = _combat(tmp_path, monkeypatch)
    for _ in range(3):
        combat.add_enemy("Goon", 8, group="goons")
    faces.append(4)
    assert combat.initiative()['turns'] == [
        {'card': 4, 'names': ["Goon", "Goon 2", "Goon 3"]}]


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
    turns = combat.initiative({"Pip Larkspur": [1]})['turns']
    assert [(t['card'], t['names'][0]) for t in turns] == [(1, "Pip Larkspur"), (2, "Bandit")]


def test_a_new_round_redraws_and_skips_the_fallen(tmp_path, monkeypatch, faces):
    combat = _combat(tmp_path, monkeypatch)
    combat.add_pc()
    combat.add_enemy("Bandit", 5)
    faces.extend([1, 1])
    combat.initiative()
    combat.modify_hp("Bandit", -5)
    faces.append(7)
    data = combat.next_turn()
    assert data['round'] == 2 and data['turns'] == [{'card': 7, 'names': ["Pip Larkspur"]}]


def test_pc_damage_belongs_on_the_sheet(tmp_path, monkeypatch):
    combat = _combat(tmp_path, monkeypatch)
    combat.add_pc()
    with pytest.raises(ValueError, match="gm-player"):
        combat.modify_hp("Pip Larkspur", -3)
    assert "15/15 HP" in combat.header()


# --- monster attacks --------------------------------------------------------------

def test_a_repeated_roll_moves_to_the_next_attack(tmp_path, monkeypatch, faces):
    combat = _combat(tmp_path, monkeypatch)
    combat.add_monster("Testbeast")
    faces.extend([6, 6])
    assert combat.attack("Testbeast")['d6'] == 6
    assert combat.attack("Testbeast")['d6'] == 1


def test_a_chosen_repeat_is_refused(tmp_path, monkeypatch):
    combat = _combat(tmp_path, monkeypatch)
    combat.add_monster("Testbeast")
    combat.attack("Testbeast", choose=3)
    with pytest.raises(ValueError, match="never repeats"):
        combat.attack("Testbeast", choose=3)


def test_two_of_a_kind_are_tracked_separately(tmp_path, monkeypatch, faces):
    combat = _combat(tmp_path, monkeypatch)
    combat.add_monster("Testbeast")
    second = combat.add_monster("Testbeast", ferocity=3, hp=30)
    assert second['name'] == "Testbeast 2" and second['hp_max'] == 30
    faces.extend([2, 2])
    assert combat.attack("Testbeast")['d6'] == 2
    assert combat.attack("Testbeast 2")['d6'] == 2


def test_unknown_monster_is_an_error(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="no monster"):
        _combat(tmp_path, monkeypatch).add_monster("Nessie")


# --- death-roll bookkeeping -------------------------------------------------------

def _sheet(world):
    return json.loads((Path(world) / "campaigns/dod/character.json").read_text(encoding="utf-8"))


def test_damage_at_zero_hp_is_a_failed_death_roll(tmp_path):
    world = _world(tmp_path, hp={"current": 0, "max": 15}, status="dying")
    PlayerManager(world).modify_hp("Pip Larkspur", -4)
    assert _sheet(world)["death_rolls"] == {"successes": 0, "failures": 1}


def test_healing_above_zero_clears_the_death_rolls(tmp_path):
    world = _world(tmp_path, hp={"current": 0, "max": 15}, status="dying",
                   death_rolls={"successes": 1, "failures": 2})
    PlayerManager(world).modify_hp("Pip Larkspur", 3)
    assert _sheet(world)["death_rolls"] == {"successes": 0, "failures": 0}


# --- encumbrance ------------------------------------------------------------------

def test_capacity_is_half_strength_rounded_up_plus_a_backpack():
    assert carry_load({"stats": {"STR": 13}})['capacity'] == 7
    load = carry_load({"stats": {"STR": 13}, "equipment": ["Backpack", "Rope"]})
    assert load == {'used': 1, 'capacity': 9, 'overloaded': False}


def test_weights_rations_and_coins():
    load = carry_load({"stats": {"STR": 8}, "equipment": ["Tent", "5 rations", "Torch"],
                       "weights": {"Tent": 2}, "gold": 40, "silver": 70, "copper": 99})
    assert load == {'used': 7, 'capacity': 4, 'overloaded': True}


@pytest.mark.parametrize("strength,capacity", [(8, 4), (13, 7), (16, 8), (17, 9)])
def test_capacity_rounds_half_strength_up(strength, capacity):
    assert carry_load({"stats": {"STR": strength}})['capacity'] == capacity


# --- book parsers -----------------------------------------------------------------

LAYOUT = {"kin_ability": "KNACK", "requirement": "Needs", "wp": "Willpower",
          "ferocity": "Ferocity", "size": "Size", "movement": "Mov", "armor": "Armor",
          "hp": "HP",
          "fonts": {"heading": "Hideout", "symbol": "Zapf", "body": "Minion",
                    "emphasis": "SemiBold"}}

def _line(text, font="MinionPro-Regular", column=0, page=1, top=100.0, x0=62.0):
    return books.Line(page, column, top, x0, 10.0, font, text)


def test_hero_and_kin_abilities():
    found = books.parse_abilities([
        _line("MADE-UP KNACK", "Hideout-Bold"),
        _line("✦ Needs: Paddle 12", "ZapfDingbatsStd"),
        _line("✦ Willpower: 3", "ZapfDingbatsStd"),
        _line("An invented de-"), _line("scription."),
        _line("KNACK: SPLASH", "Hideout-Bold"),
        _line("✦ Willpower: —", "ZapfDingbatsStd"),
        _line("A boon to", "Hideout-Regular"),
        _line("PADDLE always.", "Hideout-SemiBold"),
        _line("NEXT HEADING", "Hideout-Bold"),
    ], LAYOUT)
    assert [(a['name'], a['kind'], a['requirement'], a['wp'], a['description']) for a in found] == [
        ("Made-up knack", "hero", "Paddle 12", 3, "An invented description."),
        ("Splash", "kin", None, None, "A boon to PADDLE always.")]


def test_ability_text_continues_past_the_text_above_a_chapter_title():
    # Read column by column: the heading ends the left column below the title, and
    # its text tops the right one, after the right column from above the title.
    found = books.parse_abilities([
        books.Line(1, -1, 400, 150, 40, "Hideout-Black", "INVENTED KNACKS"),
        _line("MADE-UP KNACK", "Hideout-Bold", top=600),
        _line("✦ Needs: Paddle 12", "ZapfDingbatsStd", top=612),
        _line("✦ Willpower: 3", "ZapfDingbatsStd", top=624),
        _line("Text of something else.", column=1, top=100),
        _line("An invented description.", column=1, top=450),
    ], LAYOUT)
    assert [a['description'] for a in found] == ["An invented description."]


def test_ability_text_stops_at_a_chapter_page():
    found = books.parse_abilities([
        _line("MADE-UP KNACK", "Hideout-Bold"),
        _line("✦ Needs: Paddle 12", "ZapfDingbatsStd"),
        _line("✦ Willpower: 3", "ZapfDingbatsStd"),
        _line("An invented description."),
        _line("The next chapter opens.", page=3),   # page 2 holds only its title
    ], LAYOUT)
    assert [a['description'] for a in found] == ["An invented description."]


def test_text_cut_by_a_narrow_font_is_pointed_out():
    start = "A sentence that does not end on this"
    lines = [_line(start, top=100), _line("INVENTED line.", "Other-Italic", top=112)]
    cut = books.cut_texts(lines, [("Knack", start)], LAYOUT, ("MinionPro",))
    assert cut == {"Other-Italic": ["Knack"]}
    whole = f"{start} INVENTED line."
    assert books.cut_texts(lines, [("Knack", whole)], LAYOUT, ("MinionPro",)) == {}
    # A face the parser reads was left out on purpose, and a finished sentence may end.
    assert books.cut_texts(lines, [("Knack", start)], LAYOUT, ("MinionPro", "Italic")) == {}
    done = [_line(f"{start}.", top=100), _line("Something else.", "Other-Italic", top=112)]
    assert books.cut_texts(done, [("Knack", f"{start}.")], LAYOUT, ("MinionPro",)) == {}


def _monster_page(page, title, table=True):
    lines = [books.Line(page, -1, 80, 200, 34, "Hideout-Black", title),
             _line("Ferocity: 2 Size: Large", "Hideout-Bold", 0, page, 500, 85),
             _line("Movement: 12 Armor: — HP: 30", "Hideout-Bold", 0, page, 515, 85),
             _line("Wings: invented.", "Hideout-Bold", 0, page, 530, 85)]
    if table:
        for n in range(1, 7):
            lines.append(_line(f"{n} {title} bite {n}! Text", "Hideout-Regular", 1, page,
                               100 + n * 20, 325))
            lines.append(_line("goes on here.", "Hideout-Regular", 1, page, 110 + n * 20, 337))
    return lines


def test_text_elsewhere_on_the_page_is_not_part_of_the_last_attack():
    # Indented like a continuation and after a finished sentence, but far below.
    lines = _monster_page(1, "BEAST") + [
        _line("An unrelated box.", "Hideout-Regular", 1, 1, 600, 337)]
    attacks = books.parse_monsters(lines, LAYOUT)[0][0]["attacks"]
    assert attacks[-1]["text"] == "Text goes on here."


def test_monster_stat_block_and_attack_table():
    monsters, problems = books.parse_monsters(_monster_page(1, "BEAST"), LAYOUT)
    assert problems == []
    m = monsters[0]
    assert (m['name'], m['ferocity'], m['size'], m['movement'], m['armor'],
            m['hp']) == ("Beast", 2, "Large", "12", None, 30)
    assert m['abilities'] == "Wings: invented."
    assert len(m['attacks']) == 6 and m['attacks'][0]['text'] == "Text goes on here."


def test_an_unreadable_table_does_not_shift_the_others():
    lines = _monster_page(1, "ONE", table=False) + _monster_page(2, "TWO") + _monster_page(3, "SIX")
    monsters, problems = books.parse_monsters(lines, LAYOUT)
    assert [(m['name'], m['attacks'][0]['name']) for m in monsters] == [
        ("Two", "TWO bite 1"), ("Six", "SIX bite 1")]
    assert problems == [{"page": 1, "problem": "no attack table"}]


def _table_page(*rows):
    """A stat block with an invented attack table given as (text, x0) rows."""
    return _monster_page(1, "BEAST", table=False) + [
        _line(text, "Hideout-Regular", 1, 1, 100 + n * 12, x0)
        for n, (text, x0) in enumerate(rows)]


def test_a_range_of_faces_shares_one_attack():
    monsters, problems = books.parse_monsters(
        _table_page(("1–2 Swirl! One.", 325), ("3-4 Dive! Two.", 325), ("5–6 Nip! Three.", 325)),
        LAYOUT)
    assert problems == []
    assert [(a['d6'], a['name']) for a in monsters[0]['attacks']] == [
        (1, "Swirl"), (2, "Swirl"), (3, "Dive"), (4, "Dive"), (5, "Nip"), (6, "Nip")]


def test_a_table_inside_an_attack_is_its_text():
    rows = [("1 Roar! A.", 325), ("2 Curse! Roll:", 325)]
    rows += [(f"{n} Inner {n}.", 349) for n in range(1, 7)]
    rows += [(f"{n} Hit {n}! B.", 325) for n in range(3, 7)]
    monsters, _ = books.parse_monsters(_table_page(*rows), LAYOUT)
    attacks = monsters[0]['attacks']
    assert len(attacks) == 6 and attacks[1]['text'].endswith("Inner 6.")


def test_a_line_starting_with_small_caps_stays_in_the_attack():
    lines = _table_page(*[(f"{n} Hit {n}! Until", 325) for n in range(1, 7)])
    lines.append(_line("HP is gone.", "Hideout-SemiBold", 1, 1, 500, 337))
    monsters, _ = books.parse_monsters(lines, LAYOUT)
    assert monsters[0]['attacks'][5]['text'] == "Until HP is gone."


def test_a_page_wide_table_is_read_whole():
    halves = _table_page(*[(f"{n} Hit {n}! Left half", 72) for n in range(1, 7)])
    whole = [books.Line(1, 0, 100 + n * 12, 72, 9.0, "Hideout-Regular",
                        f"{n} Hit {n}! Left half right half", True) for n in range(1, 7)]
    monsters, _ = books.parse_monsters(halves, LAYOUT, whole)
    assert monsters[0]['attacks'][0]['text'] == "Left half right half"


def test_a_hyphenated_title_is_one_word_and_a_later_title_is_ignored():
    lines = _monster_page(1, "BEAST")[1:] + [
        books.Line(1, -1, 40, 100, 34, "Hideout-Black", "CAVE\xad"),
        books.Line(1, -1, 76, 100, 34, "Hideout-Black", "WORM"),
        books.Line(1, -1, 470, 100, 34, "Hideout-Black", "OTHER THINGS")]
    monsters, _ = books.parse_monsters(lines, LAYOUT)
    assert monsters[0]['name'] == "Caveworm"


def test_the_first_source_wins_on_duplicate_names():
    first, second = {"name": "Giantspider", "hp": 1}, {"name": "Giants Pider", "hp": 2}
    assert books.merge_by_name([[first], [second]]) == [first]


def test_unread_pages_are_named_by_the_printed_number():
    assert books.page_list([{"page": 101, "printed": 99, "problem": "no name"},
                            {"page": 2, "printed": None, "problem": "no name"}]) == (
        "p.99 [pdf 101] (no name), pdf page 2 (no name)")


def test_a_boxed_monster_without_a_page_title_is_local():
    lines = [books.Line(1, 0, 400, 100, 10.0, "Hideout-Bold", "THE HOUNDS")]
    lines += _monster_page(1, "X")[1:]
    monsters, problems = books.parse_monsters(lines, LAYOUT)
    assert problems == [] and (monsters[0]["name"], monsters[0]["local"]) == ("The Hounds", True)


def test_a_wide_box_with_a_ferocity_rule_and_text_beside_it():
    layout = {**LAYOUT, "ferocity_short": "Fer"}
    lines = [_line("Fer: one per hero (min. 1) Size: Large", "Hideout-Bold", 0, 1, 500, 85),
             _line("Movement: 12 Armor: 6 HP: 48", "Hideout-Bold", 0, 1, 515, 85),
             books.Line(1, 1, 495, 450, 9.0, "Hideout-Bold", "Fear: of hens.")]
    lines += [_line(f"{n} Hit {n}! Text.", "Hideout-Regular", 0, 1, 600 + n * 12) for n in range(1, 7)]
    whole = [books.Line(1, 0, 460, 300, 10.0, "Hideout-Bold", "THE ROOSTER", True)]
    monsters, problems = books.parse_monsters(lines, layout, whole)
    m = monsters[0]
    assert problems == [] and (m["name"], m["hp"], m["ferocity"]) == ("The Rooster", 48, 1)
    assert m["ferocity_note"] == "one per hero (min. 1)" and m["abilities"] == "Fear: of hens."


def test_a_table_on_a_d4():
    lines = [_line("D4 ATTACK", "Hideout-Bold", 0)]
    lines += [_line(f"{n} Hit {n}! Text.", "Hideout-Regular", 0) for n in range(1, 5)]
    tables = books._attack_tables(lines, LAYOUT)
    assert [a["d6"] for a in tables[0]["attacks"]] == [1, 2, 3, 4]


@pytest.mark.parametrize("rows", [
    ["1–6 Nothing happens. Walk on!"],
    ["1 They attack! Fight."] + [f"{n} Something quiet. Text." for n in range(2, 7)],
])
def test_an_event_table_is_not_an_attack_table(rows):
    assert books._attack_tables([_line(r, "Hideout-Regular", 0) for r in rows], LAYOUT) == []


def test_a_table_on_a_d8_keeps_its_last_rows():
    lines = [_line("D8 ATTACK", "Hideout-Bold", 0)]
    lines += [_line(f"{n} Hit {n}! Text.", "Hideout-Regular", 0) for n in range(1, 7)]
    lines.append(_line("7–8 Last! Text.", "Hideout-Regular", 0))
    attacks = books._attack_tables(lines, LAYOUT)[0]["attacks"]
    assert [a["d6"] for a in attacks] == list(range(1, 9)) and attacks[7]["name"] == "Last"


def test_a_boxed_block_is_not_named_after_an_earlier_page():
    boxed = [books.Line(2, 0, 400, 100, 10.0, "Hideout-Bold", "THE HOUNDS")]
    boxed += _monster_page(2, "X")[1:]
    monsters, _ = books.parse_monsters(_monster_page(1, "BEAST") + boxed, LAYOUT)
    assert [m["name"] for m in monsters] == ["Beast", "The Hounds"]


def test_a_boxed_block_without_a_table_keeps_its_text():
    lines = [books.Line(1, 0, 460, 100, 10.0, "Hideout-Bold", "THE MATRON"),
             books.Line(1, 0, 480, 100, 9.0, "Hideout-Regular", "Bites like a beast.")]
    lines += _monster_page(1, "X", table=False)[1:]
    monsters, problems = books.parse_monsters(lines, LAYOUT)
    assert problems == [] and monsters[0]["attacks"] == []
    assert monsters[0]["description"] == "Bites like a beast."


def test_attacks_can_be_borrowed(tmp_path, monkeypatch):
    combat = _combat(tmp_path, monkeypatch)
    path = Path(combat.json_ops.world_state_dir) / "monsters.json"
    monsters = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps(monsters + [{**monsters[0], "name": "Matron", "attacks": []}]),
                    encoding="utf-8")
    with pytest.raises(ValueError, match="attacks-from"):
        combat.add_monster("Matron")
    combat.add_monster("Matron", attacks_from=monsters[0]["name"])
    assert combat.attack("Matron")["name"]


# --- waiting and reactions --------------------------------------------------------

def _three(tmp_path, monkeypatch, faces):
    combat = _combat(tmp_path, monkeypatch)
    combat.add_pc()
    combat.add_enemy("Bandit", 5)
    combat.add_enemy("Crook", 5)
    faces.extend([1, 1, 1])            # cards 1, 2, 3 in the order added
    combat.initiative()
    return combat


def _order(data):
    return [(t['card'], t['names'][0]) for t in data['turns']]


def test_waiting_swaps_places_with_someone_later(tmp_path, monkeypatch, faces):
    combat = _three(tmp_path, monkeypatch, faces)
    data = combat.wait("crook")
    assert _order(data) == [(1, "Crook"), (2, "Bandit"), (3, "Pip Larkspur")]
    # The one brought forward may wait too, but not with someone who has waited.
    with pytest.raises(ValueError, match="has waited"):
        combat.wait("Pip Larkspur")
    assert _order(combat.wait("Bandit"))[0] == (1, "Bandit")


def test_no_swap_with_a_used_turn(tmp_path, monkeypatch, faces):
    combat = _three(tmp_path, monkeypatch, faces)
    combat.react("Bandit")
    with pytest.raises(ValueError, match="no turn left"):
        combat.wait("Bandit")
    data = combat.next_turn()          # the used turn is passed over
    assert data['turns'][data['turn_index']]['names'] == ["Crook"]
    with pytest.raises(ValueError, match="no turn left"):
        combat.wait("Pip Larkspur")    # theirs is over
    with pytest.raises(ValueError, match="Crook's turn"):
        combat.react("Crook")


def test_a_monster_never_waits_and_its_card_is_chosen(tmp_path, monkeypatch, faces):
    combat = _combat(tmp_path, monkeypatch)
    combat.add_pc()
    combat.add_monster("Testbeast")
    faces.extend([1, 1, 1])
    combat.initiative()
    with pytest.raises(ValueError, match="--card 2, 3"):
        combat.wait("Testbeast")
    data = combat.wait("Testbeast", card=3)
    assert [(t['card'], t['names'][0]) for t in data['turns']] == [
        (1, "Testbeast"), (2, "Testbeast"), (3, "Pip Larkspur")]
    with pytest.raises(ValueError, match="never waits"):
        combat.wait("Pip Larkspur")


def test_a_kept_card_is_paid_for_and_survives_the_new_draw(tmp_path, monkeypatch, faces):
    combat = _three(tmp_path, monkeypatch, faces)      # Pip 1, Bandit 2, Crook 3
    sheet = combat._sheet()
    combat.json_ops.save_json('character.json', {**sheet, "wp": {"current": 1, "max": 4}})
    combat.wait("Crook")                               # Pip now holds card 3
    assert combat.keep("Pip Larkspur") == {"name": "Pip Larkspur", "card": 3, "wp": "0/4"}
    with pytest.raises(ValueError, match="already keeping"):
        combat.keep("Pip Larkspur")
    faces.extend([1, 1])
    combat.initiative({"Pip Larkspur": [3]})           # a redraw in the same round
    assert combat._load()['keep']['cards'] == {"Pip Larkspur": 3}
    faces.extend([1, 1])                               # only the other two draw
    for _ in range(3):
        data = combat.next_turn()
    assert data['round'] == 2 and 'keep' not in data
    assert {t['names'][0]: t['card'] for t in data['turns']}["Pip Larkspur"] == 3
    with pytest.raises(ValueError, match="no WP left"):
        combat.keep("Pip Larkspur")


def test_a_kept_card_is_not_drawn_by_anyone_else(tmp_path, monkeypatch, faces):
    combat = _three(tmp_path, monkeypatch, faces)
    sheet = combat._sheet()
    combat.json_ops.save_json('character.json', {**sheet, "wp": {"current": 2, "max": 4}})
    combat.keep("Bandit")                              # no sheet: nothing to pay
    for _ in range(2):
        combat.next_turn()
    faces.extend([2, 1])                               # the others draw from what is left
    data = combat.next_turn()
    cards = {t['names'][0]: t['card'] for t in data['turns']}
    assert cards["Bandit"] == 2 and cards["Pip Larkspur"] == 3 and cards["Crook"] == 1
