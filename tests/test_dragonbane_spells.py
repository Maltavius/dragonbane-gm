"""Reading spells and tricks out of a two-column book. Every spell here is invented."""
from lib import dragonbane_books as books

LAYOUT = {"fonts": {"heading": "Head", "symbol": "Zapf", "body": "Body", "emphasis": "Semi"},
          "spells": {"level": "Rank", "requirement": "Needs", "components": "Uses",
                     "time": "Takes", "range": "Reach", "duration": "Lasts",
                     "tricks": "Cantrips", "grade": "power", "any_school": "Any school",
                     "mishaps": "Mishap"}}


class Page:
    """Lines laid out down one column of a page."""

    def __init__(self):
        self.lines, self.tops = [], {}

    def add(self, text, font="Body", size=10.0, column=0, page=1, indent=0, top=None):
        top = self.tops.get((page, column), 70) + 12 if top is None else top
        self.tops[(page, column)] = top
        x0 = 62 + column * 252 + indent
        self.lines.append(books.Line(page, column, top, x0, size, font, text))
        return self

    def spell(self, name, needs, column=0, page=1, text="Invented effect."):
        self.add(name, "Head-Bold", 11.5, column, page)
        for field, value in (("Rank", "1"), ("Needs", needs), ("Uses", "Word"),
                             ("Takes", "Action"), ("Reach", "Self"), ("Lasts", "Shift")):
            self.add(f"✦ {field}: {value}", "Zapf", 10.0, column, page, indent=1)
        return self.add(text, "Body", 10.0, column, page)

    def sorted(self):
        return sorted(self.lines, key=lambda l: (l.page, l.column, l.top))


def parse(page):
    entries, problems = books.parse_spells(page.sorted(), LAYOUT)
    return {e["name"]: e for e in books.resolve_schools(entries)}, problems


def test_fields_school_and_power_level():
    page = Page()
    page.spell("PUDDLE", "Wetcraft", text="More water for each power level.")
    page.spell("FLOOD", "PUDDLE")
    page.spell("WET", "Wetcraftery")       # a longer word that starts with no spell
    found, problems = parse(page)
    assert problems == []
    assert found["Puddle"]["graded"] and not found["Flood"]["graded"]
    assert found["Flood"]["school"] == "Wetcraft"
    assert found["Wet"]["school"] == "Wetcraftery"


def test_a_spell_continues_in_the_next_column():
    page = Page()
    page.add("SPLIT", "Head-Bold", 11.5)
    page.add("✦ Rank: 2", "Zapf", indent=1).add("✦ Needs: Wetcraft", "Zapf", indent=1)
    page.add("A BOXED HEADING", "Head-Bold", 11.5)
    for field in ("Uses", "Takes", "Reach", "Lasts"):
        page.add(f"✦ {field}: x", "Zapf", column=1, indent=1)
    page.add("The text.", column=1)
    found, problems = parse(page)
    assert problems == []
    assert (found["Split"]["level"], found["Split"]["description"]) == (2, "The text.")


def test_a_chapter_title_splits_the_columns():
    page = Page()
    page.spell("EARLIER", "Wetcraft", column=1)
    page.add("A CHAPTER", "Head-Black", 34, column=-1, top=400)
    page.add("LOW", "Head-Bold", 11.5, top=420)
    for field in ("Rank", "Needs", "Uses", "Takes", "Reach", "Lasts"):
        page.add(f"✦ {field}: 1", "Zapf", indent=1)
    page.add("The end of it.", column=1, top=430)
    found, _ = parse(page)
    assert found["Low"]["description"] == "The end of it."
    assert found["Earlier"]["description"] == "Invented effect."


def test_a_box_inside_a_sentence_stays_out_of_the_spell():
    page = Page()
    page.spell("PUDDLE", "Wetcraft", text="The water then")
    page.add("Beast: A boxed", "Head-Bold", 9.0).add("note.", "Head-Regular", 9.0)
    page.add("rises.").add("Lasting: until dusk.", "Head-Bold", 9.0)
    found, _ = parse(page)
    assert found["Puddle"]["description"] == "The water then rises. Lasting: until dusk."


def test_tricks_run_down_both_columns_and_recipes_are_not_spells():
    page = Page()
    page.add("CANTRIPS", "Head-Bold", 11.5)
    page.add("Drip: A drop", "Head-Bold", 9.0).add("falls.")
    page.spell("PUDDLE", "Wetcraft")
    page.add("Damp: Slightly.", "Head-Bold", 9.0, column=1)
    page.add("SOUP", "Head-Bold", 11.5, page=2)
    page.add("✦ Rank: 1", "Zapf", page=2).add("✦ Needs: Pot", "Zapf", page=2)
    page.add("✦ Price: 2", "Zapf", page=2)
    found, problems = parse(page)
    assert problems == [] and "Soup" not in found
    assert found["Drip"]["description"] == "A drop falls."
    assert [found[n]["school"] for n in ("Drip", "Damp")] == ["Wetcraft", "Wetcraft"]


def test_the_mishap_table_needs_all_twenty_rows():
    page = Page().add("D20 MISHAP", "Head-Bold", 7.6)
    for n in range(1, 21):
        page.add(f"{n} Trouble {n}", "Head-Regular", 9.0)
    assert books.parse_mishaps(page.sorted(), LAYOUT)[19] == "Trouble 20"
    assert books.parse_mishaps(page.sorted()[:10], LAYOUT) == []
