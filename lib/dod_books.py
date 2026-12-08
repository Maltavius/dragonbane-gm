#!/usr/bin/env python3
"""
Read abilities and monsters out of the Drakar och Demoner PDFs.

No LLM and no RAG: the books set headings, stat blocks and attack tables in their
own typefaces, so position and font are enough. The parsers are pure functions
over `Line`s; only `read_lines` touches a PDF.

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

FOOTER_TOP = 735
TITLE_SIZE = 20


class Line(NamedTuple):
    page: int
    column: int        # 0 left, 1 right, -1 a page-wide title
    top: float
    x0: float
    size: float
    font: str
    text: str


def read_lines(path: str) -> List[Line]:
    """Every line of a two-column book in reading order, titles first per page."""
    import pdfplumber

    lines: List[Line] = []
    with pdfplumber.open(path) as pdf:
        for number, page in enumerate(pdf.pages, 1):
            big = page.filter(lambda o: o.get("object_type") == "char" and o["size"] >= TITLE_SIZE)
            parts = [(-1, big)]
            middle = page.width / 2
            for column, box in enumerate(((0, 0, middle, page.height),
                                          (middle, 0, page.width, page.height))):
                body = page.crop(box).filter(
                    lambda o: o.get("object_type") != "char" or o["size"] < TITLE_SIZE)
                parts.append((column, body))
            for column, part in parts:
                for raw in part.extract_text_lines(return_chars=True):
                    if raw["top"] >= FOOTER_TOP:
                        continue
                    char = raw["chars"][0]
                    lines.append(Line(number, column, raw["top"], raw["x0"], char["size"],
                                      char["fontname"].split("+")[-1], raw["text"].strip()))
    return lines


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

def parse_abilities(lines: List[Line]) -> List[Dict[str, Any]]:
    """Hero abilities (heading, `✦ Krav`, `✦ Viljepoäng`) and kin abilities
    (`FÖRMÅGA: X`, `✦ Viljepoäng`)."""
    found = []
    body = [l for l in lines if l.column >= 0]
    for i, line in enumerate(body):
        if line.text.startswith("FÖRMÅGA:"):
            entry = _ability(body, i, line.text.split(":", 1)[1], "släkte", "Hideout")
        elif ("Hideout" in line.font and i + 1 < len(body)
              and body[i + 1].text.startswith("✦ Krav:")):
            entry = _ability(body, i, line.text, "hjälte", "Minion")
        else:
            continue
        if entry:
            found.append(entry)
    return found


def _ability(lines: List[Line], start: int, name: str, kind: str, body_font: str):
    entry = {"namn": name.strip().capitalize(), "typ": kind, "krav": None,
             "vp": None, "beskrivning": "", "sida": lines[start].page}
    i = start + 1
    while i < len(lines) and lines[i].text.startswith("✦"):
        key, _, value = lines[i].text.lstrip("✦ ").partition(":")
        value = value.strip()
        if key == "Krav":
            entry["krav"] = None if value in ("—", "–", "-") else value
        elif key == "Viljepoäng":
            entry["vp"] = (int(value) if value.isdigit()
                           else None if value in ("—", "–", "-") else value)
        else:
            return None       # a spell block, not an ability
        i += 1
    text = []
    # SemiBold is the small-caps skill name, which may start a wrapped line.
    while i < len(lines) and (body_font in lines[i].font or "SemiBold" in lines[i].font) \
            and lines[i].font not in ("Hideout-Bold", "Hideout-Black"):
        if lines[i].text.startswith("✦"):
            break
        text.append(lines[i].text)
        i += 1
    entry["beskrivning"] = _join(text)
    return entry


# ---------------------------------------------------------------- monsters

ATTACK_ROW = re.compile(r"^([1-6])\s+(\S.*)$")


def parse_monsters(lines: List[Line]):
    """(monsters, problems). A monster is a stat block plus its T6 attack table,
    named by the latest page title. `problems` lists pages that did not add up."""
    titles: Dict[int, str] = {}
    for line in lines:
        if line.column == -1:
            titles[line.page] = _join([titles.get(line.page, ""), line.text])

    blocks = _stat_blocks(lines)
    tables = _attack_tables(lines)
    # Same page first, for every block, before anyone borrows a neighbouring
    # page: otherwise one unreadable table shifts all the following ones.
    pairs: Dict[int, int] = {}
    for offset in (0, 1, -1):
        for b, block in enumerate(blocks):
            if b in pairs:
                continue
            match = next((t for t, table in enumerate(tables)
                          if t not in pairs.values()
                          and table["sida"] - block["sida"] == offset), None)
            if match is not None:
                pairs[b] = match

    monsters, problems = [], []
    for b, block in enumerate(blocks):
        page = block["sida"]
        name_page = max((p for p in titles if p <= page and page - p <= 2), default=None)
        if name_page is None or b not in pairs:
            problems.append({"sida": page, "problem": "namn saknas" if name_page is None
                             else "attacktabell saknas"})
            continue
        monsters.append({"namn": titles[name_page].title(), **block,
                         "attacker": tables[pairs[b]]["attacker"]})
    problems += [{"sida": table["sida"], "problem": "attacktabell utan statblock"}
                 for t, table in enumerate(tables) if t not in pairs.values()]
    return monsters, problems


def _stat_blocks(lines: List[Line]) -> List[Dict[str, Any]]:
    blocks = []
    for i, line in enumerate(lines):
        if "Handlingskraft:" not in line.text or line.column < 0:
            continue
        box, previous = [], line
        for other in lines[i:]:
            if (other.page, other.column) != (line.page, line.column):
                break
            if "Hideout" not in other.font and "Zapf" not in other.font:
                break
            if other.top - previous.top > 30 or ATTACK_ROW.match(other.text):
                break
            box.append(other)
            previous = other
        text = " ".join(l.text for l in box)
        values = {
            "handlingskraft": re.search(r"Handlingskraft:\s*(\d+)", text),
            "storlek": re.search(r"Storlek:\s*(\S+)", text),
            "forflyttning": re.search(r"Förfl(?:yttning)?:\s*(.+?)\s*(?=Skydd:|KP:|$)", text),
            "skydd": re.search(r"Skydd:\s*(.+?)\s*(?=KP:|$)", text),
            "kp": re.search(r"KP:\s*(\d+)", text),
        }
        if not (values["handlingskraft"] and values["kp"]):
            continue
        block = {k: (m.group(1) if m else None) for k, m in values.items()}
        block["handlingskraft"] = int(block["handlingskraft"])
        block["kp"] = int(block["kp"])
        skydd = block["skydd"] or ""
        block["skydd"] = int(skydd) if skydd.isdigit() else (None if skydd in ("—", "–", "") else skydd)
        after = next((n for n, l in enumerate(box) if "KP:" in l.text), len(box) - 1)
        block["formagor"] = _join([l.text for l in box[after + 1:]])
        block["sida"] = line.page
        blocks.append(block)
    return blocks


def _attack_tables(lines: List[Line]) -> List[Dict[str, Any]]:
    """Runs of rows numbered 1..6 whose first row names an attack with '!'."""
    tables, rows, number_x = [], [], 0.0

    def close():
        nonlocal rows
        if len(rows) == 6 and "!" in _join(rows[0]["text"]):
            attacks = []
            for row in rows:
                text = _join(row["text"])
                name, mark, rest = text.partition("!")
                attacks.append({"t6": row["t6"], "namn": name.strip() if mark else "",
                                "text": (rest if mark else text).strip()})
            tables.append({"sida": rows[0]["page"], "attacker": attacks})
        rows = []

    for line in lines:
        if line.column < 0 or "Hideout" not in line.font:
            continue
        row = ATTACK_ROW.match(line.text)
        if row and int(row.group(1)) == 1:
            close()
            rows = [{"t6": 1, "page": line.page, "text": [row.group(2)]}]
            number_x = line.x0
        elif row and rows and int(row.group(1)) == len(rows) + 1:
            rows.append({"t6": len(rows) + 1, "page": line.page, "text": [row.group(2)]})
            number_x = line.x0
        elif rows and line.x0 > number_x + 5 and line.page - rows[-1]["page"] <= 1 \
                and "Bold" not in line.font:
            rows[-1]["text"].append(line.text)
    close()
    return tables


# ---------------------------------------------------------------- writing

def merge_by_name(sources: List[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """Earlier sources win when two books describe the same name."""
    merged: Dict[str, Dict[str, Any]] = {}
    for entries in sources:
        for entry in entries:
            # Letter-spaced titles can gain a stray space: compare without them.
            merged.setdefault("".join(entry["namn"].split()).casefold(), entry)
    return list(merged.values())


def write(kind: str, pdfs: List[str], world_state_dir: str = None) -> Dict[str, Any]:
    """Parse `pdfs` into the active campaign's abilities.json or monsters.json.

    The report holds counts and page numbers only, never names or text, so
    reading an adventure book in does not spoil it.
    """
    campaign = CampaignManager(world_state_dir or "world-state").get_active_campaign_dir()
    if campaign is None:
        raise ValueError("no active campaign")
    parsed, report = [], []
    for pdf in pdfs:
        if not Path(pdf).is_file():
            raise ValueError(f"no such file: {pdf}")
        lines = read_lines(pdf)
        if kind == "monsters":
            entries, problems = parse_monsters(lines)
        else:
            entries, problems = parse_abilities(lines), []
        for entry in entries:
            entry["kalla"] = Path(pdf).name
        parsed.append(entries)
        report.append({"kalla": Path(pdf).name, "antal": len(entries), "problem": problems})
    merged = merge_by_name(parsed)
    if not merged:
        raise ValueError(f"found no {kind} in the given files")
    if not JsonOperations(str(campaign)).save_json(f"{kind}.json", merged):
        raise ValueError(f"could not save {kind}.json")
    return {"fil": f"{kind}.json", "totalt": len(merged), "kallor": report}


def main():
    json_mode = wants_json()
    parser = argparse.ArgumentParser(description="Read DoD abilities or monsters from PDFs")
    parser.add_argument("kind", choices=["abilities", "monsters"])
    parser.add_argument("pdfs", nargs="+", help="Earlier files win on duplicate names")
    args = parser.parse_args(strip_json_flag(sys.argv[1:]))
    try:
        result = write(args.kind, args.pdfs)
    except ValueError as e:
        sys.exit(emit_error(e, json_mode))
    lines = [f"{result['totalt']} i {result['fil']}"]
    for source in result["kallor"]:
        pages = ", ".join(f"s.{p['sida']} ({p['problem']})" for p in source["problem"])
        lines.append(f"  {source['kalla']}: {source['antal']}"
                     + (f" · ej tolkade: {pages}" if pages else ""))
    emit(result, "\n".join(lines), json_mode)


if __name__ == "__main__":
    main()
