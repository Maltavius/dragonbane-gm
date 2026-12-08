#!/usr/bin/env python3
"""
Read abilities and monsters out of the Dragonbane PDFs.

No LLM and no RAG: the books set headings, stat blocks and attack tables in their
own typefaces, so position and font are enough. The parsers are pure functions
over `Line`s; only `read_lines` touches a PDF. What the headings say and which
typefaces they use differ by edition and language: that is the campaign's
`ruleset.json` -> `layout` (see dragonbane_tables.py).

The result goes into the campaign folder. Book text never belongs in the repo.
"""

import argparse
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, NamedTuple

sys.path.insert(0, str(Path(__file__).parent))

from campaign_manager import CampaignManager
from cli_output import emit, emit_error, strip_json_flag, wants_json
from json_ops import JsonOperations
from world_kit import WorldKit

FOOTER_TOP = 735
TITLE_SIZE = 20
GUTTER = 12            # a wider gap in a line is the space between the columns
BANNER_SIZE = 9.8      # the heading of a boxed stat block is this large
NAME_LENGTH = 40       # an attack's name, up to its '!'


class Line(NamedTuple):
    page: int
    column: int        # 0 left, 1 right, -1 a page-wide title
    top: float
    x0: float
    size: float
    font: str
    text: str
    wide: bool = False  # whole-page reading: runs unbroken across both columns


def read_lines(path: str, pages: List[int] = None, columns: bool = True) -> List[Line]:
    """Every line of a two-column book in reading order, titles first per page.
    With `columns` off the page is read whole, for tables spanning both."""
    import pdfplumber

    lines: List[Line] = []
    with pdfplumber.open(path) as pdf:
        for number, page in enumerate(pdf.pages, 1):
            if pages and number not in pages:
                continue
            # A hidden hyphenation point can leave a space under the next letter.
            starts = [(c["x0"], c["top"]) for c in page.chars
                      if c["size"] >= TITLE_SIZE and c["text"].strip()]
            big = page.filter(lambda o: o.get("object_type") == "char" and o["size"] >= TITLE_SIZE
                              and (o["text"].strip() or not any(
                                  abs(x - o["x0"]) < 1 and abs(top - o["top"]) < 1
                                  for x, top in starts)))
            parts = [(-1, big)]
            middle = page.width / 2
            boxes = (((0, 0, middle, page.height), (middle, 0, page.width, page.height))
                     if columns else ((0, 0, page.width, page.height),))
            for column, box in enumerate(boxes):
                body = page.crop(box).filter(
                    lambda o: o.get("object_type") != "char" or o["size"] < TITLE_SIZE)
                parts.append((column, body))
            for column, part in parts:
                for raw in part.extract_text_lines(return_chars=True):
                    if raw["top"] >= FOOTER_TOP:
                        continue
                    char = raw["chars"][0]
                    chars = raw["chars"]
                    wide = (not columns and column >= 0
                            and raw["x0"] < middle < raw["x1"]
                            and all(b["x0"] - a["x1"] < GUTTER for a, b in zip(chars, chars[1:])))
                    lines.append(Line(number, column, raw["top"], raw["x0"], char["size"],
                                      char["fontname"].split("+")[-1], raw["text"].strip(), wide))
    return lines


def printed_numbers(path: str, pages) -> Dict[int, int]:
    """PDF page -> the number printed in its footer, where there is one."""
    import pdfplumber

    found: Dict[int, int] = {}
    with pdfplumber.open(path) as pdf:
        for number in sorted(set(pages)):
            words = pdf.pages[number - 1].extract_words()
            footer = [w["text"] for w in words
                      if w["top"] >= FOOTER_TOP and w["text"].isdigit()]
            if footer:
                found[number] = int(footer[-1])
    return found


def footers(path: str, pages) -> Dict[int, str]:
    """PDF page -> its footer line in capitals, the chapter. Other lines down there
    (a shop's watermark with the buyer's name, say) are never taken."""
    import pdfplumber

    found: Dict[int, str] = {}
    with pdfplumber.open(path) as pdf:
        for number in sorted(set(pages)):
            # A full-page box hides the footer: the pages just before share the chapter.
            for page in range(number, max(number - 4, 0), -1):
                lines = [l["text"] for l in pdf.pages[page - 1].extract_text_lines()
                         if l["top"] >= FOOTER_TOP]
                found[number] = next((t for t in lines if t.isupper()), None)
                if found[number]:
                    break
    return found


def page_list(problems: List[Dict[str, Any]]) -> str:
    """The book's own page numbers first: the PDF counts the cover too."""
    def where(p):
        printed = p.get("printed")
        return f"p.{printed} [pdf {p['page']}]" if printed else f"pdf page {p['page']}"
    return ", ".join(f"{where(p)} ({p['problem']})" for p in problems)


def _join(parts: List[str]) -> str:
    """Join wrapped lines, healing words hyphenated at the line break."""
    text = ""
    for part in parts:
        if text.endswith(("-", "­")) and part[:1].islower():
            text = text[:-1] + part
        else:
            text = f"{text} {part}" if text else part
    return text.replace("­", "").strip()


# ---------------------------------------------------------------- abilities

def parse_abilities(lines: List[Line], layout: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Hero abilities (heading, `✦ requirement`, `✦ wp`) and kin abilities
    (`kin_ability: X`, `✦ wp`)."""
    fonts = layout["fonts"]
    found = []
    body = _by_title_region(lines)
    for i, line in enumerate(body):
        if line.text.startswith(f"{layout['kin_ability']}:"):
            entry = _ability(body, i, line.text.split(":", 1)[1], "kin",
                             fonts["heading"], layout)
        elif (fonts["heading"] in line.font and i + 1 < len(body)
              and body[i + 1].text.startswith(f"✦ {layout['requirement']}:")):
            entry = _ability(body, i, line.text, "hero", fonts["body"], layout)
        else:
            continue
        if entry:
            found.append(entry)
    return found


def _ability(lines: List[Line], start: int, name: str, kind: str, body_font: str,
             layout: Dict[str, Any]):
    fonts = layout["fonts"]
    headings = (f"{fonts['heading']}-Bold", f"{fonts['heading']}-Black")
    entry = {"name": name.strip().capitalize(), "kind": kind, "requirement": None,
             "wp": None, "description": "", "page": lines[start].page}
    i = start + 1
    while i < len(lines) and lines[i].text.startswith("✦"):
        key, _, value = lines[i].text.lstrip("✦ ").partition(":")
        value = value.strip()
        if key == layout["requirement"]:
            entry["requirement"] = None if value in ("—", "–", "-") else value
        elif key == layout["wp"]:
            entry["wp"] = (int(value) if value.isdigit()
                           else None if value in ("—", "–", "-") else value)
        else:
            return None       # a spell block, not an ability
        i += 1
    text = []
    # `emphasis` is the small-caps skill name, which may start a wrapped line.
    while i < len(lines) and (body_font in lines[i].font
                              or fonts["emphasis"] in lines[i].font) \
            and lines[i].font not in headings:
        # A page without text between two lines opens a new chapter.
        if lines[i].text.startswith("✦") or lines[i].page > lines[i - 1].page + 1:
            break
        text.append(lines[i].text)
        i += 1
    entry["description"] = _join(text)
    return entry


# ---------------------------------------------------------------- cut texts

SENTENCE_END = (".", "!", "?", ":", ")", "”")


def cut_texts(lines: List[Line], texts: List, layout: Dict[str, Any],
              covered: tuple) -> Dict[str, List[str]]:
    """{font: [names]} for texts that lost lines to a too narrow `layout.fonts`.
    `texts` is [(name, text)]. A text is cut when it has a line that stops inside a
    sentence but not the line right under it, set in a face none of `covered` (what
    the parser of these texts reads) names."""
    fonts = layout["fonts"]
    heads = (f"{fonts['heading']}-Bold", f"{fonts['heading']}-Black")

    def key(text: str) -> str:
        return "".join(text.replace("­", "").replace("-", "").split()).casefold()

    columns: Dict[tuple, List[Line]] = {}
    for line in lines:
        if line.column >= 0:
            columns.setdefault((line.page, line.column), []).append(line)
    follows: Dict[str, List[tuple]] = {}
    for column in columns.values():
        for a, b in zip(column, column[1:]):
            # A short line is too common a phrase to tell where it came from.
            if 0 < b.top - a.top <= 14 and len(key(a.text)) >= 20 \
                    and not a.text.endswith(SENTENCE_END):
                follows.setdefault(key(a.text), []).append((key(b.text)[:8], a.font, b.font))
    found: Dict[str, List[str]] = {}
    for name, text in texts:
        whole = key(text)
        for start, options in follows.items():
            # The same line may stand in several places: one of them must fit.
            if start not in whole or any(start + next_ in whole for next_, _, _ in options):
                continue
            for _, before, font in options:
                if (font != before and font not in heads and fonts["symbol"] not in font
                        and not any(word in font for word in covered)
                        and name not in found.get(font, [])):
                    found.setdefault(font, []).append(name)
    return found


# ---------------------------------------------------------------- monsters

# One face, or a range of them ("3–4") that share an attack.
ATTACK_ROW = re.compile(r"^([1-9]|1[0-2])(?:\s*[–-]\s*([1-9]|1[0-2]))?\s+(\S.*)$")


def parse_monsters(lines: List[Line], layout: Dict[str, Any], whole: List[Line] = ()):
    """(monsters, problems). A monster is a stat block plus its D6 attack table,
    named by the latest page title. `problems` lists pages that did not add up.
    `whole` is the same book read without columns, for tables as wide as the page."""
    titles, last = {}, {}
    for line in lines:
        if line.column != -1:
            continue
        # Only the page's first title names the monster; a title may wrap, but one
        # further down heads something else.
        if line.page in last and line.top - last[line.page] > 2 * line.size:
            continue
        before = titles.get(line.page, "")
        titles[line.page] = (before[:-1] + line.text.replace("\xad", "") if before.endswith("\xad")
                             else _join_title(before, line.text))
        last[line.page] = line.top
    titles = {page: text.replace("\xad", "").strip() for page, text in titles.items()}

    blocks = _stat_blocks(lines, layout)
    tables = _attack_tables(lines, layout)
    # A page-wide table is cut in half by the column reading: take the whole one.
    wide = [t for t in _attack_tables(whole, layout) if t["wide"]]
    pages = {t["page"] for t in wide}
    tables = sorted([t for t in tables if t["page"] not in pages] + wide,
                    key=lambda t: t["page"])
    # Same page first, for every block, before anyone borrows a neighbouring
    # page: otherwise one unreadable table shifts all the following ones.
    pairs: Dict[int, int] = {}
    for offset in (0, 1, -1):
        for b, block in enumerate(blocks):
            if b in pairs:
                continue
            match = next((t for t, table in enumerate(tables)
                          if t not in pairs.values()
                          and table["page"] - block["page"] == offset), None)
            if match is not None:
                pairs[b] = match

    monsters, problems = [], []
    for b, block in enumerate(blocks):
        page = block["page"]
        name_page = max((p for p in titles if p <= page and page - p <= 2), default=None)
        banner = block.pop("banner", None)
        top, column = block.pop("top"), block.pop("column")
        intro = block.pop("intro")
        centred = _centred_banner(whole, layout, page, top)
        if centred:
            banner = centred.text
            beside = _beside(lines, layout, page, centred.top, top) if column == 0 else ""
            block["abilities"] = " ".join(x for x in (block["abilities"], beside) if x)
        if banner and name_page != page:
            name_page = None
        borrows = b not in pairs and banner and name_page is None
        if (name_page is None and not banner) or (b not in pairs and not borrows):
            problems.append({"page": page, "problem": "no attack table" if b not in pairs
                             else "no name"})
            continue
        # Without a page title the box's own heading names it. Such a stat block
        # belongs to that place only, not to the creature in general.
        local = name_page is None
        if local and intro:
            block["description"] = intro
        monsters.append({"name": (banner if local else titles[name_page]).title(), **block,
                         "attacks": tables[pairs[b]]["attacks"] if b in pairs else [],
                         **({"local": True} if local else {})})
    problems += [{"page": table["page"], "problem": "attack table without stat block"}
                 for t, table in enumerate(tables) if t not in pairs.values()]
    return monsters, problems


def _centred_banner(whole, layout: Dict[str, Any], page: int, below: float):
    """The heading of a box as wide as the page, above the stat block at `below`."""
    found = [l for l in whole
             if l.page == page and l.wide and l.top < below and l.size >= BANNER_SIZE
             and layout["fonts"]["heading"] in l.font and "Bold" in l.font and l.text.isupper()]
    return found[-1] if found else None


def _beside(lines, layout: Dict[str, Any], page: int, start: float, block_top: float) -> str:
    """In a page-wide box: the right column's text next to the stat block, which
    ends where the attack table's banner begins."""
    fonts = layout["fonts"]
    # Down to the attack table's heading, however long the column is.
    end = min((l.top for l in lines if l.page == page and l.top > block_top
               and TABLE_HEAD.match(l.text) and l.text.isupper()), default=block_top + 80)
    right = []
    for l in lines:
        if l.page != page or l.column != 1 or not start < l.top < end:
            continue
        if fonts["heading"] not in l.font or l.size >= BANNER_SIZE or l.size < 7 or l.text.isupper():
            continue
        if ATTACK_ROW.match(l.text) or (right and l.top - right[-1].top > 20):
            break
        right.append(l)
    return _join([l.text for l in right])


def _intro(before, layout: Dict[str, Any], block: Line) -> str:
    """The text of a box between its heading and its stat block."""
    fonts, found, top = layout["fonts"], [], block.top
    for l in reversed(before):
        if (l.page, l.column) != (block.page, block.column) or top - l.top > 30 \
                or fonts["heading"] not in l.font or l.size >= BANNER_SIZE:
            break
        found.append(l.text)
        top = l.top
    return _join(found[::-1])


def _join_title(before: str, text: str) -> str:
    # Keep a trailing soft hyphen so the next line can close the word.
    return f"{before} {text}" if before else text


def _stat_blocks(lines: List[Line], layout: Dict[str, Any]) -> List[Dict[str, Any]]:
    fonts = layout["fonts"]
    # The words are plain text in the profile, never patterns.
    word = {k: re.escape(layout[k]) for k in ("size", "movement", "armor", "hp")}
    # Boxed stat blocks may abbreviate the ferocity word (`layout.ferocity_short`).
    names = [layout["ferocity"], layout.get("ferocity_short")]
    ferocity = "|".join(re.escape(n) for n in names if n)
    blocks = []
    for i, line in enumerate(lines):
        if line.column < 0 or not any(n and f"{n}:" in line.text for n in names):
            continue
        box, previous = [], line
        for other in lines[i:]:
            if (other.page, other.column) != (line.page, line.column):
                break
            if fonts["heading"] not in other.font and fonts["symbol"] not in other.font:
                break
            if other.top - previous.top > 30 or ATTACK_ROW.match(other.text):
                break
            box.append(other)
            previous = other
        text = " ".join(l.text for l in box)
        values = {
            "ferocity": re.search(rf"(?:{ferocity}):\s*(.+?)\s*"
                                  rf"(?={word['size']}:|{word['movement']}\w*:|{word['hp']}:|$)", text),
            "size": re.search(rf"{word['size']}:\s*(\S+)", text),
            # The movement heading may be abbreviated: `movement` is its start.
            "movement": re.search(rf"{word['movement']}\w*:\s*(.+?)\s*"
                                  rf"(?={word['armor']}:|{word['hp']}:|$)", text),
            "armor": re.search(rf"{word['armor']}:\s*(.+?)\s*(?={word['hp']}:|$)", text),
            "hp": re.search(rf"{word['hp']}:\s*(\d+)", text),
        }
        if not (values["ferocity"] and values["hp"]):
            continue
        block = {k: (m.group(1) if m else None) for k, m in values.items()}
        if block["ferocity"].isdigit():
            block["ferocity"] = int(block["ferocity"])
        else:
            # A rule such as "one less than the characters": the GM sets the number.
            block["ferocity_note"], block["ferocity"] = block["ferocity"], 1
        block["hp"] = int(block["hp"])
        armor = block["armor"] or ""
        block["armor"] = int(armor) if armor.isdigit() else (None if armor in ("—", "–", "") else armor)
        after = next((n for n, l in enumerate(box) if f"{layout['hp']}:" in l.text),
                     len(box) - 1)
        extra = []
        for l in box[after + 1:]:
            # The attack table's banner and heading are not abilities.
            if l.text.isupper():
                break
            extra.append(l.text)
        block["abilities"] = _join(extra)
        block["page"], block["top"], block["column"] = line.page, line.top, line.column
        block["intro"] = _intro(lines[:i], layout, line)
        block["banner"] = next(
            (l.text for l in reversed(lines[:i])
             if (l.page, l.column) == (line.page, line.column)
             and fonts["heading"] in l.font and "Bold" in l.font
             and l.size >= BANNER_SIZE and ":" not in l.text and l.text.isupper()), None)
        blocks.append(block)
    return blocks


def _continues(row: Dict[str, Any], line: Line) -> bool:
    """A sentence may run on anywhere; after a finished one the attack only goes on
    right below, not in a stat block or table elsewhere on the page."""
    last = row["last"]
    return (not row["text"][-1].endswith(SENTENCE_END)
            or ((line.page, line.column) == (last.page, last.column)
                and 0 < line.top - last.top <= 30))


TABLE_HEAD = re.compile(r"^[TD](4|6|8|10|12)\b")


def _attack_tables(lines: List[Line], layout: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Runs of rows covering 1..6 (or the die in the table's heading) whose first row names an attack with '!'.
    A row indented under another row (a table inside an attack) is its text."""
    emphasis = layout["fonts"]["emphasis"]
    tables, rows, number_x, column, sides = [], [], 0.0, 0, 6

    def faces() -> int:
        return rows[-1]["faces"][-1] if rows else 0

    def close():
        nonlocal rows
        # Event tables are numbered too. An attack table names its attacks with
        # '!' from the first row on, with at most one row that does not.
        named = [0 <= _join(row["text"]).find("!") <= NAME_LENGTH for row in rows]
        if len(rows) > 1 and faces() == sides and named[0] and named.count(False) <= 1:
            attacks = []
            for row in rows:
                text = _join(row["text"])
                name, mark, rest = text.partition("!")
                attacks += [{"d6": face, "name": name.strip() if mark else "",
                             "text": (rest if mark else text).strip()}
                            for face in row["faces"]]
            tables.append({"page": rows[0]["page"], "attacks": attacks,
                           "wide": any(row["wide"] for row in rows)})
        rows = []

    for line in lines:
        if line.column < 0 or layout["fonts"]["heading"] not in line.font:
            continue
        head = TABLE_HEAD.match(line.text)
        if head and "Bold" in line.font and line.text.isupper():
            close()
            sides = int(head.group(1))
            continue
        row = ATTACK_ROW.match(line.text)
        if rows and (line.page, line.column) == (rows[-1]["page"], column) \
                and number_x + 10 < line.x0 < number_x + 60:
            if (row or "Bold" not in line.font or emphasis in line.font) \
                    and _continues(rows[-1], line):
                rows[-1]["text"].append(line.text)
                rows[-1]["last"] = line
            continue
        first = int(row.group(1)) if row else 0
        if row and (first == 1 or (rows and first == faces() + 1)):
            if first == 1:
                close()
            rows.append({"faces": list(range(first, int(row.group(2) or first) + 1)),
                         "page": line.page, "text": [row.group(3)], "wide": line.wide,
                         "last": line})
            number_x, column = line.x0, line.column
        elif rows and line.x0 > number_x + 5 and line.page - rows[-1]["page"] <= 1 \
                and ("Bold" not in line.font or emphasis in line.font) \
                and _continues(rows[-1], line):
            rows[-1]["text"].append(line.text)
            rows[-1]["last"] = line
            rows[-1]["wide"] = rows[-1]["wide"] or line.wide
    close()
    return tables


# ---------------------------------------------------------------- magic

SPELL_FIELDS = ("level", "requirement", "components", "time", "range", "duration")
SPELL_WORDS = SPELL_FIELDS + ("tricks", "grade", "any_school", "mishaps")
HEADING_SIZE = 9.9     # smaller bold lines are lead-ins inside a text
TEXT_SIZE = 10.5       # larger body type is a quotation, not rules
CHAPTER_SIZE = 30      # smaller titles head one column, not the whole page


def _squash(text: str) -> str:
    """For comparing headings: letter spacing leaves stray spaces and hyphens."""
    return "".join(text.replace("\u00ad", "").split()).casefold()


def _by_title_region(lines: List[Line]) -> List[Line]:
    """Text without the titles, in the order it is read: a chapter title splits
    the page, and both columns above it come before both columns below it."""
    titles: Dict[int, List[float]] = {}
    for line in lines:
        if line.column == -1 and line.size >= CHAPTER_SIZE:
            titles.setdefault(line.page, []).append(line.top)
    return sorted((l for l in lines if l.column >= 0), key=lambda l: (
        l.page, sum(top < l.top for top in titles.get(l.page, ())), l.column))


def parse_spells(lines: List[Line], layout: Dict[str, Any]):
    """(spells and tricks, problems). A spell is a heading over `✦ level:` and the
    other fields; a trick is a `Name: text` paragraph under the tricks heading."""
    words, fonts = layout["spells"], layout["fonts"]
    body = _by_title_region(lines)
    starts = [i for i in range(len(body) - 1)
              if fonts["heading"] in body[i].font
              and body[i + 1].text.startswith(f"✦ {words['level']}:")]
    spells, problems = [], []
    for i in starts:
        entry, problem = _spell(body, i, words, fonts)
        if problem:
            problems.append({"page": body[i].page, "problem": problem})
        elif entry:
            spells.append((i, entry))
    tricks = _tricks(body, spells, words, fonts)
    return [entry for _, entry in spells] + tricks, problems


def _spell(lines: List[Line], start: int, words: Dict[str, str], fonts: Dict[str, str]):
    head = lines[start]
    name, i = [head.text], start - 1
    while (i >= 0 and lines[i].font == head.font and lines[i].size == head.size
           and lines[i].column == head.column and 0 < head.top - lines[i].top < 16 * len(name)):
        name.insert(0, lines[i].text)
        i -= 1
    labels = {words[k]: k for k in SPELL_FIELDS}
    values: Dict[str, List[str]] = {}
    i, key, last = start + 1, None, None
    # A boxed list may sit between the fields, so skip until all are found.
    while i < len(lines) and lines[i].page <= head.page + 1:
        line = lines[i]
        if line.text.startswith("✦"):
            label, colon, value = line.text.lstrip("✦ ").partition(":")
            if not colon or label not in labels or labels[label] in values:
                break
            key, last = labels[label], line
            indent = line.x0
            values[key] = [value.strip()]
        elif (key and (line.page, line.column) == (last.page, last.column)
              and 0 < line.top - last.top <= 14 and line.x0 > indent + 8):
            values[key].append(line.text)
            last = line
        elif len(values) == len(SPELL_FIELDS) or (
                i + 1 < len(lines) and lines[i + 1].text.startswith(f"✦ {words['level']}:")):
            break
        i += 1
    # Recipes and items share the heading and level, but are not cast.
    if not any(k in values for k in ("components", "time", "range", "duration")):
        return None, None
    missing = [words[k] for k in SPELL_FIELDS if k not in values]
    if missing:
        return None, f"spell without {', '.join(missing)}"
    entry = {k: _join(v) for k, v in values.items()}
    if not entry["level"].isdigit():
        return None, "level is not a number"
    entry["level"] = int(entry["level"])

    text = []
    while i < len(lines):
        line = lines[i]
        heading = fonts["heading"] in line.font
        if line.page > head.page + 1 or (i + 1 < len(lines) and
                                         lines[i + 1].text.startswith(f"✦ {words['level']}:")):
            break
        # A box may sit before the text or inside a sentence: a heading ends the
        # text only after a finished one.
        if (text and heading and line.size >= HEADING_SIZE
                and text[-1].endswith((".", "!", "?", ")", "”"))):
            break
        # A bold body face signs a quotation.
        prose = ((fonts["body"] in line.font and "-Bold" not in line.font)
                 or fonts["symbol"] in line.font)
        # A lead-in opens a paragraph: inside a sentence it belongs to a box beside it.
        lead_in = (bool(text) and text[-1].endswith(SENTENCE_END) and heading
                   and "Bold" in line.font and ":" in line.text
                   and 8.5 <= line.size < HEADING_SIZE)
        if line.size <= TEXT_SIZE and (prose or lead_in):
            text.append(line.text)
        i += 1
    description = _join(text)
    return {"name": _join(name).capitalize(), "trick": False, **entry,
            "graded": words["grade"].casefold() in description.casefold(),
            "description": description, "page": head.page}, None


def _tricks(lines: List[Line], spells: List, words: Dict[str, str],
            fonts: Dict[str, str]) -> List[Dict[str, Any]]:
    """A trick list runs down both columns from its heading to the next spell, and
    belongs to that spell's school. A heading with no spell within two pages is
    rules text about tricks, not a list."""
    starts = {i for i, _ in spells}
    found = []
    for h, head in enumerate(lines):
        if not (fonts["heading"] in head.font and head.size >= HEADING_SIZE
                and _squash(head.text) == _squash(words["tricks"])):
            continue

        def above(line):
            return line.page == head.page and line.top < head.top - 2

        after = next(((i, s) for i, s in spells if i > h and not above(lines[i])), None)
        if after is None or lines[after[0]].page > head.page + 2:
            continue
        spell = after[1]
        current, previous, closed = None, None, set()
        for i, line in enumerate(lines):
            if line.page < head.page or above(line) or (line.page == head.page and i == h):
                continue
            if line.page > head.page + 2 or (line.page > head.page and closed):
                break
            if i in starts:
                closed.add((line.page, line.column))
            if (line.page, line.column) in closed:
                continue
            if (fonts["heading"] in line.font and "Bold" in line.font
                    and 8.5 <= line.size < HEADING_SIZE and ":" in line.text
                    and not line.text.startswith(words["level"])):
                name, _, text = line.text.partition(":")
                current = {"name": name.strip(), "trick": True, "level": 0,
                           "school_of": spell["name"], "description": [text.strip()],
                           "page": line.page}
                found.append(current)
                previous = line
            elif (current and fonts["body"] in line.font
                  and (line.page, line.column) == (previous.page, previous.column)
                  and 0 < line.top - previous.top <= 14):
                current["description"].append(line.text)
                previous = line
            else:
                current = None
    for trick in found:
        trick["description"] = _join(trick["description"])
    return found


def resolve_schools(entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Give every spell and trick its `school`: the requirement, or when that
    names another spell, that spell's school."""
    spells = {_squash(e["name"]): e for e in entries if not e["trick"]}

    def plain(text):
        return " ".join(text.replace("\u00ad", "").split()).casefold()

    def school(spell, seen):
        wanted = plain(spell["requirement"])
        # Whole words only: a spell name may be the start of a school's name.
        named = sorted((k for k, other in spells.items() if k not in seen and re.search(
            rf"(?<![\w-]){re.escape(plain(other['name']))}(?![\w-])", wanted)),
            key=len, reverse=True)
        if named:
            return school(spells[named[0]], seen | {named[0]})
        return spell["requirement"]

    for entry in entries:
        if not entry["trick"]:
            entry["school"] = school(entry, {_squash(entry["name"])})
    for entry in entries:
        if entry["trick"]:
            source = spells.get(_squash(entry.pop("school_of", "")))
            entry["school"] = source["school"] if source else None
    return entries


def parse_mishaps(lines: List[Line], layout: Dict[str, Any]) -> List[str]:
    """The D20 table under `D20 <mishaps>`, read from whole-width lines."""
    title = _squash(layout["spells"]["mishaps"])
    rows: List[List[str]] = []
    page, number_x = None, 0.0
    for line in lines:
        if page is None:
            if _squash(line.text).endswith("20" + title):
                page = line.page
            continue
        if line.page != page or len(rows) > 20:
            break
        if layout["fonts"]["heading"] not in line.font:
            continue
        row = re.match(r"^(\d{1,2})\s+(\S.*)$", line.text)
        if row and int(row.group(1)) == len(rows) + 1:
            rows.append([row.group(2)])
            number_x = line.x0
        elif rows and line.x0 > number_x + 5:
            rows[-1].append(line.text)
    return [_join(r) for r in rows] if len(rows) == 20 else []


def write_spells(pdfs: List[str], world_state_dir: str = None) -> Dict[str, Any]:
    """Spells, tricks and the mishap table from `pdfs` into the active campaign's
    spells.json. Only the books given are used; earlier files win."""
    campaign, layout = _campaign_layout(world_state_dir)
    if not (layout.get("spells") or {}).get("level"):
        raise ValueError("ruleset.json has no `layout.spells` words - see "
                         "`gm-extract.sh tables-schema`")
    parsed, mishaps, report = [], [], []
    for pdf in pdfs:
        if not Path(pdf).is_file():
            raise ValueError(f"no such file: {pdf}")
        entries, problems = parse_spells(read_lines(pdf), layout)
        for entry in entries:
            entry["source"] = Path(pdf).name
        parsed.append(entries)
        mishaps = mishaps or parse_mishaps(read_lines(pdf, columns=False), layout)
        report.append({"source": Path(pdf).name, "problems": problems,
                       "count": sum(not e["trick"] for e in entries),
                       "tricks": sum(e["trick"] for e in entries)})
    merged = resolve_schools(merge_by_name(parsed))
    if not merged:
        raise ValueError("found no spells in the given files")
    data = {"spells": merged, "mishaps": mishaps,
            "sources": [Path(p).name for p in pdfs]}
    if not JsonOperations(str(campaign)).save_json("spells.json", data):
        raise ValueError("could not save spells.json")
    schools: Dict[str, List[int]] = {}
    for entry in merged:
        schools.setdefault(str(entry["school"]), [0, 0])[entry["trick"]] += 1
    return {"file": "spells.json", "total": len(merged), "mishaps": len(mishaps),
            "schools": schools, "sources": report}


# ---------------------------------------------------------------- writing

def _campaign_layout(world_state_dir: str = None):
    campaign = CampaignManager(world_state_dir or "world-state").get_active_campaign_dir()
    if campaign is None:
        raise ValueError("no active campaign")
    layout = WorldKit(world_state_dir).ruleset.get("layout")
    if not layout:
        raise ValueError("ruleset.json has no `layout` profile - see "
                         "`gm-extract.sh tables-schema`")
    return campaign, layout


def merge_by_name(sources: List[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """Earlier sources win when two books describe the same name."""
    merged: Dict[str, Dict[str, Any]] = {}
    for entries in sources:
        for entry in entries:
            # Letter-spaced titles can gain a stray space: compare without them.
            merged.setdefault("".join(entry["name"].split()).casefold(), entry)
    return list(merged.values())


def write(kind: str, pdfs: List[str], world_state_dir: str = None) -> Dict[str, Any]:
    """Parse `pdfs` into the active campaign's abilities.json or monsters.json.

    The report holds counts and page numbers only, never names or text, so
    reading an adventure book in does not spoil it.
    """
    campaign, layout = _campaign_layout(world_state_dir)
    parsed, report = [], []
    for pdf in pdfs:
        if not Path(pdf).is_file():
            raise ValueError(f"no such file: {pdf}")
        lines = read_lines(pdf)
        if kind == "monsters":
            entries, problems = parse_monsters(lines, layout, read_lines(pdf, columns=False))
        else:
            entries, problems = parse_abilities(lines, layout), []
        numbers = printed_numbers(pdf, [p["page"] for p in problems])
        problems = [{**p, "printed": numbers.get(p["page"])} for p in problems]
        chapters = footers(pdf, [e["page"] for e in entries if e.get("local")])
        for entry in entries:
            entry["source"] = Path(pdf).name
            if entry.get("local"):
                entry["chapter"] = chapters.get(entry["page"])
        parsed.append(entries)
        report.append({"source": Path(pdf).name, "count": len(entries), "problems": problems})
    merged = merge_by_name(parsed)
    if not merged:
        raise ValueError(f"found no {kind} in the given files")
    if not JsonOperations(str(campaign)).save_json(f"{kind}.json", merged):
        raise ValueError(f"could not save {kind}.json")
    return {"file": f"{kind}.json", "total": len(merged), "sources": report}


def main():
    json_mode = wants_json()
    parser = argparse.ArgumentParser(description="Read Dragonbane abilities, monsters or spells from PDFs")
    parser.add_argument("kind", choices=["abilities", "monsters", "spells"])
    parser.add_argument("pdfs", nargs="+", help="Earlier files win on duplicate names")
    args = parser.parse_args(strip_json_flag(sys.argv[1:]))
    try:
        result = (write_spells(args.pdfs) if args.kind == "spells"
                  else write(args.kind, args.pdfs))
    except ValueError as e:
        sys.exit(emit_error(e, json_mode))
    lines = [f"{result['total']} in {result['file']}"]
    if args.kind == "spells":
        lines.append(f"  mishap table: {result['mishaps']} rows")
        lines += [f"  {school}: {n[0]} spells, {n[1]} tricks"
                  for school, n in result["schools"].items()]
    for source in result["sources"]:
        pages = page_list(source["problems"])
        lines.append(f"  {source['source']}: {source['count']}"
                     + (f" · not parsed: {pages}" if pages else ""))
    emit(result, "\n".join(lines), json_mode)


if __name__ == "__main__":
    main()
