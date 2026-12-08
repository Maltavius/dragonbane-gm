#!/usr/bin/env python3
"""
Skills, terms and creation tables from the user's own rulebook.

The reading is done by the model, which works in any language and edition: `pages`
turns the PDF into text, the model fills a JSON draft shaped as `schema` prints it,
and this module checks the draft and writes it. Given the PDF it also tries the
draft's `layout` on it, since a wrong word there only shows as missing entries. Nothing from a book enters the
repo: pages, drafts and tables stay in world-kits/dragonbane/private/.

A draft is one or more JSON files with the top keys `ruleset` and `tables`; later
files add to earlier ones, so each chapter can have its own file.
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from string import Formatter
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).parent))

from campaign_manager import CampaignManager
from cli_output import emit, emit_error, strip_json_flag, wants_json
from dragonbane_books import SPELL_WORDS
from game_core import ROLL_UNDER_CONDITIONS, ROLL_UNDER_MODEL
from terms import ATTRIBUTE_IDS, COIN_IDS, DEFAULTS, REST_IDS, SHIFT_IDS, UI

ROOT = Path(__file__).parent.parent
KIT_DIR = ROOT / "world-kits" / "dragonbane"
PRIVATE = KIT_DIR / "private"
DICE = re.compile(r"^\d+d\d+(k[hl]\d+)?([+-]\d+)?$")

RULESET_KEYS = ("skills", "ability_effects", "terms", "creation", "layout")
GEAR_KEYS = ("weapons", "armor", "helmets", "aliases")
LAYOUT_WORDS = ("kin_ability", "requirement", "wp", "ferocity", "size", "movement",
                "armor", "hp")
LAYOUT_FONTS = ("heading", "symbol", "body", "emphasis")
TREASURE_WORDS = ("value", *COIN_IDS)     # on the treasure cards

SCHEMA = {
    "ruleset": {
        "skills": [{"name": "<skill, as the book spells it>", "attribute": "AGL"},
                   {"name": "<a ranged weapon skill>", "attribute": "AGL", "ranged": True}],
        "ability_effects": [{"ability": "<ability with a permanent boon or bane>",
                             "skill": "<skill>", "effect": "boon"}],
        "terms": {
            "attributes": {a: "<book's abbreviation>" for a in ATTRIBUTE_IDS},
            "conditions": {c: "<book's word>" for c in ROLL_UNDER_CONDITIONS},
            "coins": {c: "<short coin name>" for c in COIN_IDS},
            "dice": {"letter": "<die letter, as in 'D6'>", "dragon": "<book's word for rolling 1>",
                     "demon": "<book's word for rolling 20>"},
            "items": {"backpack": "<word in the gear lists>", "ration": "<word after a ration count>",
                      "magic": "<book's word for magic, written among a mage's abilities>",
                      "bandage": "<word for bandages in the gear lists>"},
            "session_questions": ["<one end-of-session question>"],
            "time": {i: "<book's word>" for i in REST_IDS + SHIFT_IDS},
            "ui": dict(UI),
        },
        "creation": {
            "attribute_roll": "4d6kh3",
            "kin": [{"name": "<kin>", "max_roll": 4, "movement": 0}],
            "ages": [{"name": "<age>", "max_roll": 3, "trained": 0, "modifiers": {"AGL": 0}}],
            "profession_skills_required": 0,
            "base_chance": [["<upper attribute value>", "<chance>"]],
            "movement_by_agl": [["<upper AGL>", "<change>"]],
            "damage_bonus": [["<upper value>", "<die or null>"]],
            "secondary_skill_attribute": "INT",
        },
        "layout": {
            **{k: "<heading word in the PDF>" for k in LAYOUT_WORDS},
            "fonts": {k: "<part of a font name, see `fonts`>" for k in LAYOUT_FONTS},
            "spells": {**{k: "<word in the PDF, for spells>" for k in SPELL_WORDS},
                       "reactive": "<casting time of a reactive spell, as printed>"},
            "ferocity_short": "<ferocity heading as boxed stat blocks abbreviate it>",
            "treasure": {"value": "<label before a card's value>",
                         **{c: "<coin word on the cards>" for c in COIN_IDS}},
        },
    },
    "tables": {
        "kin": {"<kin>": {"abilities": ["<ability>"], "names": ["<name>"]}},
        "professions": [{
            "name": "<profession>", "skills": ["<skill>"], "abilities": ["<heroic ability>"],
            "silver": "1d6", "surnames": ["<byname>"],
            "gear": [["<set for 1-2: items; A/B means a choice; 'D6 rations' is rolled>"],
                     ["<set for 3-4>"], ["<set for 5-6>"]],
        }, {
            "name": "<a magic profession>", "schools": {"<school>": ["<skill>", "<school>"]},
            "skills": [], "abilities": [], "silver": "1d6", "surnames": ["<byname>"],
            "gear": [["..."], ["..."], ["..."]],
        }],
        "weapons": {"<weapon>": {"grip": "1h", "strength": None, "range": "2", "damage": "D8",
                                 "durability": 9, "price": "<as printed>", "features": [],
                                 "metal": True}},
        "armor": {"<armor>": {"name": "<armor>", "rating": 0, "bane_on": ["<skill>"]}},
        "helmets": {"<helmet>": {"name": "<helmet>", "rating": 0,
                                 "bane_on": ["<skill>", "ranged_attacks"]}},
        "aliases": {"<name used in a gear list>": "<name in weapons/armor/helmets>"},
        "trinkets": ["<gear item that counts as a trinket>"],
        "mounts": ["<gear item that is a mount>"],
        "weaknesses": ["<D20 table>"], "mementos": ["<D20 table>"],
        "appearances": ["<D20 table>"],
    },
}


# What the placeholders cannot say. Printed after the schema.
NOTES = """Notes on the fields:
- creation.ages.trained: ALL trained skills at that age, not only the free choices.
- creation.damage_bonus: the die as printed, without '+'; null for none.
- terms.coins: what the book writes after an amount.
- terms.ui: translate every key. Where the book has a word for it, use that word.
- terms.items.ration: the one word right after the number in the gear lists, even when it
  is not the word for a ration: in '8 trail biscuits' it is `trail`.
- terms.items.bandage: any part of the gear line that identifies bandages.
- professions.abilities: several entries mean the player chooses one.
- professions.schools: keyed by the school's skill name (not the mage's title); each list
  holds that school too. Schools are not listed in `skills`.
- gear: one item per entry; 'two daggers' is two entries. Money goes in `silver`, not here.
- weapons, armor, helmets: every row of the book's tables, not only starting gear.
  Rows that modify a weapon (such as a quality) are not weapons.
- metal (optional, weapons/armor/helmets): true when the piece is wholly or partly metal
  (it stops magic), false when not; leave it out when the book does not tell.
- aliases: only where a gear list's name differs from the table's. Case does not matter.
- trinkets: gear items the book calls small or gives no weight.
- mounts: animals and vehicles in the gear lists; they are not carried.
- layout words are matched case-sensitively: copy them from `tables-fonts` output, not
  from your own spelling. `kin_ability` is the word before the colon on a kin page.
- layout.fonts: `heading` is the family of ability headings and stat blocks (no weight
  suffix), `symbol` the font of the bullet lines, `body` the running text, `emphasis`
  the font of skill names inside running text.
- Give `body` and `emphasis` as widely as they hold: `Minion` also covers its italic,
  `SemiBold` every family's. A full font name cuts texts short.
- layout.spells.mishaps: the column heading of the mishap table, the words after 'D20',
  not the chapter heading.
- Optional, leave out what the books do not have: layout.spells.reactive (without it a
  reactive spell is not stopped from being cast straight from the spellbook),
  layout.ferocity_short (adventures with boxed stat blocks), layout.treasure (a sheet of
  treasure cards: `value` starts the text of a card worth coins)."""


# ---------------------------------------------------------------- reading the PDF

def read_pages(pdf: str) -> List[str]:
    """The text of every page, columns kept side by side."""
    if shutil.which("pdftotext"):
        out = subprocess.run(["pdftotext", "-layout", pdf, "-"], capture_output=True,
                             text=True, check=True).stdout.split("\f")
        return out[:-1] if out and not out[-1] else out
    import pdfplumber

    with pdfplumber.open(pdf) as book:
        return [page.extract_text(layout=True) or "" for page in book.pages]


def write_pages(pdf: str, out_dir: Path = None) -> Dict[str, Any]:
    """One text file per page, plus an index of each page's first line."""
    if not Path(pdf).is_file():
        raise ValueError(f"no such file: {pdf}")
    target = Path(out_dir or PRIVATE / "pages" / Path(pdf).stem)
    target.mkdir(parents=True, exist_ok=True)
    index = []
    for number, text in enumerate(read_pages(pdf), 1):
        text = text.replace("\u00ad", "")     # soft hyphens would end up in names
        (target / f"{number:03d}.txt").write_text(text, encoding="utf-8")
        first = next((l.strip() for l in text.splitlines() if l.strip()), "")
        index.append(f"{number:03d}  {' '.join(first.split())[:60]}")
    (target / "index.txt").write_text("\n".join(index) + "\n", encoding="utf-8")
    return {"pages": len(index), "folder": str(target)}


def fonts(pdf: str, page: int) -> List[str]:
    """`font | text` for each line of one page, for filling in `layout`."""
    from dragonbane_books import read_lines

    return [f"{l.font} | {l.text[:60]}" for l in read_lines(pdf, [page])]


# ---------------------------------------------------------------- the draft

def merge(base: Any, more: Any) -> Any:
    """Objects merge key by key, lists are joined, anything else is replaced."""
    if isinstance(base, dict) and isinstance(more, dict):
        return {**base, **{k: merge(base[k], v) if k in base else v for k, v in more.items()}}
    if isinstance(base, list) and isinstance(more, list):
        return base + more
    return more


def load_draft(paths: List[str]) -> Dict[str, Any]:
    draft: Dict[str, Any] = {}
    for path in paths:
        try:
            part = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            raise ValueError(f"cannot read {path}: {e}")
        if not isinstance(part, dict) or set(part) - {"ruleset", "tables"}:
            raise ValueError(f"{path}: the top keys are `ruleset` and `tables`")
        draft = merge(draft, part)
    return draft


class _Check:
    def __init__(self):
        self.errors: List[str] = []
        self.notes: List[str] = []

    def need(self, condition: Any, message: str) -> bool:
        if not condition:
            self.errors.append(message)
        return bool(condition)

    def words(self, value: Any, where: str, empty: bool = False) -> List[str]:
        ok = isinstance(value, list) and (empty or value) and all(
            isinstance(v, str) and v.strip() for v in value)
        self.need(ok, f"{where}: a {'' if empty else 'non-empty '}list of texts")
        return value if ok else []

    def unique(self, names: List[str], where: str) -> None:
        seen = [n.casefold() for n in names]
        twice = sorted({n for n in seen if seen.count(n) > 1})
        self.need(not twice, f"{where}: listed twice: {', '.join(twice)}")


def _rows(check: _Check, creation: Dict, key: str, extra: Tuple[str, ...]) -> List[Dict]:
    """The kin and age tables: named rows with a rising `max_roll`."""
    rows = creation.get(key)
    if not check.need(isinstance(rows, list) and rows and all(isinstance(r, dict) for r in rows),
                      f"creation.{key}: a non-empty list of rows"):
        return []
    for row in rows:
        where = f"creation.{key} '{row.get('name')}'"
        check.need(isinstance(row.get("name"), str) and row.get("name"), f"{where}: name")
        for field in ("max_roll",) + extra:
            check.need(type(row.get(field)) is int, f"{where}: {field} must be a number")
    bounds = [r.get("max_roll") for r in rows]
    if all(type(b) is int for b in bounds):
        check.need(bounds == sorted(set(bounds)), f"creation.{key}: max_roll must rise")
    check.unique([str(r.get("name")) for r in rows], f"creation.{key}")
    return rows


def _creation(check: _Check, creation: Any) -> None:
    if not check.need(isinstance(creation, dict), "ruleset.creation is missing"):
        return
    check.need(DICE.match(str(creation.get("attribute_roll"))),
               "creation.attribute_roll: dice such as 4d6kh3")
    _rows(check, creation, "kin", ("movement",))
    for row in _rows(check, creation, "ages", ("trained",)):
        modifiers = row.get("modifiers")
        check.need(isinstance(modifiers, dict) and set(modifiers) <= set(ATTRIBUTE_IDS)
                   and all(type(v) is int for v in modifiers.values()),
                   f"creation.ages '{row.get('name')}': modifiers are {{attribute id: number}}")
    for key in ("base_chance", "movement_by_agl", "damage_bonus"):
        table = creation.get(key)
        if not check.need(isinstance(table, list) and table and all(
                isinstance(r, list) and len(r) == 2 and type(r[0]) is int for r in table),
                f"creation.{key}: [upper bound, result] rows"):
            continue
        bounds = [r[0] for r in table]
        check.need(bounds == sorted(set(bounds)) and bounds[-1] >= 18,
                   f"creation.{key}: bounds must rise and reach 18")
        if key != "damage_bonus":
            check.need(all(type(r[1]) is int for r in table), f"creation.{key}: results are numbers")
    check.need(type(creation.get("profession_skills_required")) is int,
               "creation.profession_skills_required: a number")
    check.need(creation.get("secondary_skill_attribute") in ATTRIBUTE_IDS,
               "creation.secondary_skill_attribute: an attribute id")


def _placeholders(text: str) -> set:
    return {name for _, name, _, _ in Formatter().parse(text) if name}


def _terms(check: _Check, terms: Any) -> None:
    if not check.need(isinstance(terms, dict), "ruleset.terms is missing"):
        return
    known = {"attributes": ATTRIBUTE_IDS, "conditions": tuple(ROLL_UNDER_CONDITIONS),
             "coins": COIN_IDS, "dice": tuple(DEFAULTS["dice"]),
             "items": tuple(DEFAULTS["items"]), "time": REST_IDS + SHIFT_IDS, "ui": tuple(UI)}
    check.need(not set(terms) - set(known) - {"session_questions"},
               f"terms: unknown part(s) {sorted(set(terms) - set(known) - {'session_questions'})}")
    for part, ids in known.items():
        group = terms.get(part) or {}
        if not check.need(isinstance(group, dict), f"terms.{part}: an object"):
            continue
        check.need(set(group) <= set(ids), f"terms.{part}: unknown {sorted(set(group) - set(ids))}")
        check.need(all(isinstance(v, str) and v.strip() for v in group.values()),
                   f"terms.{part}: every word is a text")
    for key, text in (terms.get("ui") or {}).items():
        if key not in UI or not isinstance(text, str):
            continue
        try:
            extra = _placeholders(text) - _placeholders(UI[key])
        except ValueError:
            check.need(False, f"terms.ui.{key}: unbalanced braces")
            continue
        check.need(not extra, f"terms.ui.{key}: unknown placeholder(s) {sorted(extra)}")
    # Words typed by the player must not mean two things.
    for part in ("attributes", "conditions", "coins", "time"):
        check.unique([str(v) for v in (terms.get(part) or {}).values()], f"terms.{part}")
    check.words(terms.get("session_questions"), "terms.session_questions")
    ui = terms.get("ui") or {}
    missing = [k for k in UI if k not in ui]
    if ui and missing:
        check.notes.append(f"terms.ui is partly translated; still English: {', '.join(missing)}")


def _layout(check: _Check, layout: Any) -> None:
    if layout is None:
        check.notes.append("no layout: abilities and monsters cannot be read from the PDFs")
        return
    if not check.need(isinstance(layout, dict), "ruleset.layout: an object"):
        return
    for key in LAYOUT_WORDS:
        check.need(isinstance(layout.get(key), str) and layout.get(key), f"layout.{key}: a text")
    used = layout.get("fonts") if isinstance(layout.get("fonts"), dict) else {}
    for key in LAYOUT_FONTS:
        check.need(isinstance(used.get(key), str) and used.get(key), f"layout.fonts.{key}: a text")
    short = layout.get("ferocity_short")
    check.need(short is None or isinstance(short, str) and short, "layout.ferocity_short: a text")
    cards = layout.get("treasure")
    check.need(cards is None or isinstance(cards, dict) and cards.get("value")
               and set(cards) <= set(TREASURE_WORDS)
               and all(isinstance(v, str) and v for v in cards.values()),
               f"layout.treasure: texts for {', '.join(TREASURE_WORDS)} (`value` is needed)")
    if "spells" not in layout:
        check.notes.append("no layout.spells: spells cannot be read from the PDFs")
        return
    words = layout["spells"] if isinstance(layout["spells"], dict) else {}
    for key in SPELL_WORDS:
        check.need(isinstance(words.get(key), str) and words.get(key),
                   f"layout.spells.{key}: a text")
    if "reactive" not in words:
        check.notes.append("no layout.spells.reactive: reactive spells can be cast from "
                           "the spellbook")
    else:
        check.need(isinstance(words["reactive"], str) and words["reactive"],
                   "layout.spells.reactive: a text")


def _texts(value: Any):
    """Every key and text in a draft."""
    if isinstance(value, dict):
        for key, entry in value.items():
            yield key
            yield from _texts(entry)
    elif isinstance(value, list):
        for entry in value:
            yield from _texts(entry)
    elif isinstance(value, str):
        yield value


def validate(draft: Dict[str, Any]) -> Tuple[List[str], List[str]]:
    """(errors, notes). Nothing is written while there are errors."""
    check = _Check()
    ruleset = draft.get("ruleset") or {}
    tables = draft.get("tables") or {}
    check.need(not set(ruleset) - set(RULESET_KEYS),
               f"ruleset: only {', '.join(RULESET_KEYS)} come from the book")

    hyphened = sorted({t.replace("\u00ad", "|") for t in _texts(draft) if "\u00ad" in t})
    check.need(not hyphened, f"soft hyphens (shown as |) copied from the PDF: {hyphened}")

    skills = ruleset.get("skills")
    names: List[str] = []
    if check.need(isinstance(skills, list) and skills, "ruleset.skills is missing"):
        for entry in skills:
            ok = isinstance(entry, dict) and isinstance(entry.get("name"), str) and entry["name"]
            if not check.need(ok, "skills: every entry needs a name"):
                continue
            names.append(entry["name"])
            check.need(entry.get("attribute") in ATTRIBUTE_IDS,
                       f"skills '{entry['name']}': attribute must be one of {', '.join(ATTRIBUTE_IDS)}")
        check.unique(names, "skills")
    for effect in ruleset.get("ability_effects") or []:
        check.need(isinstance(effect, dict) and effect.get("ability")
                   and effect.get("skill") in names and effect.get("effect") in ("boon", "bane"),
                   f"ability_effects: {effect} needs ability, a listed skill, and boon or bane")
    _terms(check, ruleset.get("terms"))
    _creation(check, ruleset.get("creation"))
    _layout(check, ruleset.get("layout"))
    coins = (ruleset.get("terms") or {}).get("coins") or {}
    _tables(check, tables, names, ruleset.get("creation"), [*COIN_IDS, *coins.values()])
    _item_words(check, ruleset.get("terms"), tables)
    return check.errors, check.notes


def _tables(check: _Check, tables: Dict, skills: List[str], creation: Any,
            coins: List[str]) -> None:
    kin = tables.get("kin")
    wanted = [r.get("name") for r in (creation or {}).get("kin") or [] if isinstance(r, dict)]
    if check.need(isinstance(kin, dict) and kin, "tables.kin is missing"):
        check.need(set(kin) == set(wanted),
                   f"tables.kin must hold the same kin as creation.kin; differs: "
                   f"{sorted(map(str, set(kin) ^ set(wanted)))}")
        for name, entry in kin.items():
            check.words((entry or {}).get("abilities"), f"kin '{name}'.abilities")
            check.words((entry or {}).get("names"), f"kin '{name}'.names")

    gear: List[str] = []
    for key in ("weapons", "armor", "helmets", "aliases"):
        check.need(isinstance(tables.get(key), dict), f"tables.{key}: an object (may be empty)")
    for name, weapon in (tables.get("weapons") or {}).items():
        check.need(isinstance(weapon, dict) and weapon.get("grip") and weapon.get("damage")
                   and isinstance(weapon.get("features", []), list),
                   f"weapons '{name}': grip, damage and a features list")
    for key in ("armor", "helmets"):
        for name, worn in (tables.get(key) or {}).items():
            ok = (isinstance(worn, dict) and worn.get("name") and type(worn.get("rating")) is int
                  and isinstance(worn.get("bane_on"), list))
            if check.need(ok, f"{key} '{name}': name, a numeric rating and a bane_on list"):
                unknown = [s for s in worn["bane_on"] if s != "ranged_attacks" and s not in skills]
                check.need(not unknown, f"{key} '{name}': bane_on is not a skill: {unknown}")
    for key in ("weapons", "armor", "helmets"):
        for name, row in (tables.get(key) or {}).items():
            check.need(not isinstance(row, dict) or type(row.get("metal", False)) is bool,
                       f"{key} '{name}': metal is true or false")
    for key in ("trinkets", "mounts"):
        check.words(tables.get(key), f"tables.{key}", empty=True)
    for key in ("weaknesses", "mementos", "appearances"):
        rows = check.words(tables.get(key), f"tables.{key}")
        if rows and len(rows) != 20:
            check.notes.append(f"tables.{key} has {len(rows)} rows, not 20")
    known = {n for key in ("weapons", "armor", "helmets") for n in (tables.get(key) or {})}
    for alias, target in (tables.get("aliases") or {}).items():
        check.need(target in known, f"aliases '{alias}': '{target}' is not a weapon or armor")

    professions = tables.get("professions")
    if not check.need(isinstance(professions, list) and professions
                      and all(isinstance(p, dict) and p.get("name") for p in professions),
                      "tables.professions: a non-empty list of named entries"):
        return
    check.unique([p["name"] for p in professions], "professions")
    for p in professions:
        where = f"profession '{p['name']}'"
        schools = p.get("schools") or {}
        allowed = set(skills) | set(schools)
        lists = list(schools.values()) if schools else [p.get("skills")]
        for listed in lists:
            unknown = [s for s in check.words(listed, f"{where}.skills") if s not in allowed]
            check.need(not unknown, f"{where}: not a listed skill: {unknown}")
        check.words(p.get("abilities"), f"{where}.abilities", empty=bool(schools))
        check.words(p.get("surnames"), f"{where}.surnames")
        check.need(DICE.match(str(p.get("silver"))), f"{where}.silver: dice such as 1d6")
        sets = p.get("gear")
        if check.need(isinstance(sets, list) and len(sets) == 3,
                      f"{where}.gear: three lists (rolls 1-2, 3-4, 5-6)"):
            for items in sets:
                gear += check.words(items, f"{where}.gear")

    money = re.compile(r"^(\d*[^\W\d_]?\d+)\s+(" + "|".join(re.escape(str(c)) for c in coins)
                       + r")\b", re.IGNORECASE)
    paid = sorted({item for item in gear if money.match(item)})
    check.need(not paid, f"money belongs in `silver`, not in gear: {paid}")

    # Not an error: most gear is ordinary equipment. A misspelled weapon shows here.
    aliases = {a.casefold(): t for a, t in (tables.get("aliases") or {}).items()}
    special = {n.casefold() for n in
               [*known, *(tables.get("trinkets") or []), *(tables.get("mounts") or [])]}
    plain = sorted({o for item in gear for o in item.split("/")
                    if aliases.get(o.casefold(), o).casefold() not in special})
    if plain:
        check.notes.append(f"packed as ordinary equipment - check no weapon or armor is among "
                           f"them: {', '.join(plain)}")


def _item_words(check: _Check, terms: Any, tables: Dict) -> None:
    """The words the tools look for on a sheet's gear lines."""
    terms = terms if isinstance(terms, dict) else {}
    items = terms.get("items") if isinstance(terms.get("items"), dict) else {}
    missing = [k for k in DEFAULTS["items"] if k not in items]
    if items and missing:
        check.notes.append(f"terms.items lacks {', '.join(missing)}: the English word is used")
    ration = str(items.get("ration") or DEFAULTS["items"]["ration"]).casefold()
    letter = str((terms.get("dice") or {}).get("letter") or DEFAULTS["dice"]["letter"])
    counted = re.compile(rf"^(?:\d*[d{re.escape(letter)}])?\d+\s+(.+)$", re.IGNORECASE)
    lines = [str(item) for p in tables.get("professions") or [] if isinstance(p, dict)
             for part in p.get("gear") or [] if isinstance(part, list) for item in part]
    # Encumbrance and meals read the word that follows the count, and no other.
    later = sorted({line for line in lines for found in [counted.match(line)]
                    if found and ration in found.group(1).casefold()
                    and not found.group(1).casefold().startswith(ration)})
    check.need(not later and " " not in ration,
               f"terms.items.ration must be the one word right after the number: {later or ration}")
    after = [found.group(1) for found in map(counted.match, lines) if found]
    if after and not any(text.casefold().startswith(ration) for text in after):
        check.notes.append(f"no counted gear line starts with terms.items.ration '{ration}' "
                           f"after its number: {', '.join(sorted(set(after)))}")


# ---------------------------------------------------------------- trying the layout

def try_layout(draft: Dict[str, Any], pdfs: List[str]) -> Tuple[List[str], List[str]]:
    """(errors, notes) from reading abilities and monsters with the draft's layout.
    Every ability the tables name must be found, which shows a wrong word or font."""
    from dragonbane_books import (cut_texts, parse_abilities, parse_mishaps, parse_monsters,
                                  parse_spells, read_lines)

    layout = (draft.get("ruleset") or {}).get("layout")
    if not layout:
        return [], []
    abilities, monsters, spells, mishaps, pages = [], [], [], [], []
    cut: Dict[str, List[str]] = {}
    for pdf in pdfs:
        if not Path(pdf).is_file():
            raise ValueError(f"no such file: {pdf}")
        lines, whole = read_lines(pdf), read_lines(pdf, columns=False)
        read_abilities = parse_abilities(lines, layout)
        found, problems = parse_monsters(lines, layout, whole)
        read_spells = []
        if layout.get("spells"):
            read_spells, unread = parse_spells(lines, layout)
            problems += unread
            mishaps = mishaps or parse_mishaps(whole, layout)
        fonts = layout["fonts"]
        # Each kind of text with the faces its parser reads.
        kinds = (
            ([(a["name"], a["description"]) for a in read_abilities],
             (fonts["body"], fonts["emphasis"])),
            ([(s["name"], s["description"]) for s in read_spells], (fonts["body"],)),
            ([(m["name"], text) for m in found
              for text in [m.get("abilities") or ""] + [a["text"] for a in m["attacks"]]],
             (f"{fonts['heading']}-Regular", fonts["emphasis"])))
        for texts, covered in kinds:
            for font, names in cut_texts(lines, texts, layout, covered).items():
                cut.setdefault(font, []).extend(names)
        abilities += read_abilities
        monsters += found
        spells += read_spells
        pages += [f"{Path(pdf).name} p.{p['page']} ({p['problem']})" for p in problems]
    notes = [f"layout read {len(abilities)} abilities and {len(monsters)} monsters"]
    # Not errors: a boxed list in a book can lose lines with any layout.
    notes += [f"TEXT CUT OFF: lines in {font} were left out - if that face is running text, "
              f"widen layout.fonts.body or emphasis: {', '.join(sorted(set(names)))}"
              for font, names in sorted(cut.items())]
    if layout.get("spells"):
        notes.append(f"layout read {len(spells)} spells and tricks, {len(mishaps)} mishaps")
        if not spells:
            notes.append("no spells read: check layout.spells unless these books have none")
        elif not mishaps:
            notes.append("no mishap table read: layout.spells.mishaps is the table's column "
                         "heading, the words after 'D20'")
    return layout_errors(draft, abilities, monsters), (
        notes + ([f"not parsed: {', '.join(pages)}"] if pages else []))


def layout_errors(draft: Dict[str, Any], abilities: List[Dict], monsters: List[Dict]) -> List[str]:
    tables = draft.get("tables") or {}
    named = {a for kin in (tables.get("kin") or {}).values() for a in kin.get("abilities") or []}
    named |= {a for p in tables.get("professions") or [] for a in p.get("abilities") or []}
    named |= {e.get("ability") for e in (draft.get("ruleset") or {}).get("ability_effects") or []}
    read = {a["name"].casefold() for a in abilities}
    errors = []
    unread = sorted(a for a in named if a and a.casefold() not in read)
    if unread:
        errors.append(f"layout: abilities in the tables but not read from the PDF: {unread} "
                      f"(check kin_ability, requirement, wp and fonts, or the spelling)")
    empty = sorted(a["name"] for a in abilities if not a["description"])
    if empty:
        errors.append(f"layout: abilities read without text (fonts.body): {empty}")
    if not monsters:
        errors.append("layout: no monster read (ferocity, hp, fonts.heading, fonts.symbol)")
    for field in ("size", "movement", "armor"):
        if monsters and all(m.get(field) is None for m in monsters):
            errors.append(f"layout.{field}: no monster has it")
    return errors


# ---------------------------------------------------------------- writing

def _save(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _keep_copy(path: Path) -> Path:
    """Copy `path` to `.bak-<time>`, numbered when that second already has one: an
    earlier copy is never written over."""
    stamp = f"{datetime.now():%Y%m%d-%H%M%S}"
    copy, number = path.with_name(f"{path.name}.bak-{stamp}"), 2
    while copy.exists():
        copy, number = path.with_name(f"{path.name}.bak-{stamp}-{number}"), number + 1
    shutil.copy2(path, copy)
    return copy


def _checked(draft: Dict[str, Any], pdfs: List[str] = ()) -> List[str]:
    """The notes for a valid draft; ValueError for any other."""
    errors, notes = validate(draft)
    if not errors and pdfs:
        errors, tried = try_layout(draft, list(pdfs))
        notes += tried
    elif not pdfs and (draft.get("ruleset") or {}).get("layout"):
        notes.append("layout not tried: add --pdf <book.pdf>")
    if errors:
        raise ValueError("the draft is not valid:\n  " + "\n  ".join(errors))
    return notes


def write(draft: Dict[str, Any], campaign: Optional[Path] = None, private: Path = None,
          replace: bool = False, pdfs: List[str] = ()) -> Dict[str, Any]:
    """Save a valid draft as the private tables and ruleset, and merge the ruleset
    part into `campaign`. Existing files are only replaced with `replace`, and are
    then kept as `.bak-<time>`."""
    notes = _checked(draft, pdfs)
    private = Path(private or PRIVATE)
    tables_file, ruleset_file = private / "chargen.json", private / "ruleset.json"
    campaign_file = Path(campaign) / "ruleset.json" if campaign else None
    current = {}
    if campaign_file and campaign_file.is_file():
        current = json.loads(campaign_file.read_text(encoding="utf-8"))
        resolution = current.get("resolution")
        model = resolution.get("model") if isinstance(resolution, dict) else resolution
        if model != ROLL_UNDER_MODEL:
            campaign_file, current = None, {}
    existing = [f for f in (tables_file, ruleset_file) if f.is_file()]
    if current.get("skills"):
        existing.append(campaign_file)
    if existing and not replace:
        raise ValueError("would overwrite " + ", ".join(str(f) for f in existing)
                         + " (--replace keeps a copy and writes anyway)")
    for path in existing:
        _keep_copy(path)

    template = json.loads((KIT_DIR / "ruleset.json").read_text(encoding="utf-8"))
    ruleset = {**template, **draft["ruleset"]}
    _save(tables_file, draft["tables"])
    _save(ruleset_file, ruleset)
    written = [str(tables_file), str(ruleset_file)]
    if campaign_file:
        # The campaign keeps its own choices (name, push_rolls, signature systems).
        _save(campaign_file, {**(current or template), **draft["ruleset"]})
        written.append(str(campaign_file))
    return {"written": written, "notes": notes}


def write_gear(draft: Dict[str, Any], private: Path = None) -> Dict[str, Any]:
    """Replace only the weapons, armor, helmets and aliases in the private tables
    with the draft's. Nothing else changes, and the old file is kept."""
    notes = _checked(draft)
    tables_file = Path(private or PRIVATE) / "chargen.json"
    if not tables_file.is_file():
        raise ValueError(f"no tables to update: {tables_file} (use `write` first)")
    tables = json.loads(tables_file.read_text(encoding="utf-8"))
    backup = _keep_copy(tables_file)
    new = {key: draft["tables"][key] for key in GEAR_KEYS}
    # A draft that says nothing about metal keeps the marks already made.
    for key in ("weapons", "armor", "helmets"):
        for name, row in new[key].items():
            old = (tables.get(key) or {}).get(name) or {}
            if "metal" in old and "metal" not in row:
                new[key] = {**new[key], name: {**row, "metal": old["metal"]}}
    _save(tables_file, {**tables, **new})
    counts = ", ".join(f"{len(new[k])} {k}" for k in GEAR_KEYS)
    return {"written": [str(tables_file)], "backup": str(backup), "notes": [counts] + notes}


def mark_metal(metal: List[str], not_metal: List[str], private: Path = None) -> Dict[str, Any]:
    """Say which pieces in the private gear tables are metal. The old file is kept."""
    tables_file = Path(private or PRIVATE) / "chargen.json"
    if not tables_file.is_file():
        raise ValueError(f"no tables to update: {tables_file} (use `write` first)")
    tables = json.loads(tables_file.read_text(encoding="utf-8"))
    index = {name.casefold(): (key, name) for key in ("weapons", "armor", "helmets")
             for name in tables.get(key) or {}}
    wanted = [(name, True) for name in metal] + [(name, False) for name in not_metal]
    unknown = [name for name, _ in wanted if name.casefold() not in index]
    if unknown or not wanted:
        raise ValueError(f"not in the gear tables: {', '.join(unknown)}" if unknown
                         else "name pieces with --yes and/or --no")
    backup = _keep_copy(tables_file)
    for name, flag in wanted:
        key, found = index[name.casefold()]
        tables[key][found]["metal"] = flag
    _save(tables_file, tables)
    unmarked = [name for key, name in index.values() if "metal" not in tables[key][name]]
    return {"written": [str(tables_file)], "backup": str(backup), "marked": len(wanted),
            "unmarked": unmarked}


def write_words(part: str, draft: Dict[str, Any], campaign: Optional[Path],
                private: Path = None) -> Dict[str, Any]:
    """Add the draft's `ruleset.layout` or `ruleset.terms` words to the campaign's
    and the private ruleset. Nothing else changes, and the old files are kept."""
    new = (draft.get("ruleset") or {}).get(part)
    if not isinstance(new, dict) or not new:
        raise ValueError(f"the draft has no ruleset.{part}")
    files = [f for f in (Path(private or PRIVATE) / "ruleset.json",
                         Path(campaign) / "ruleset.json" if campaign else None)
             if f and f.is_file()]
    updates = []
    for path in files:
        ruleset = json.loads(path.read_text(encoding="utf-8"))
        ruleset[part] = merge(ruleset.get(part) or {}, new)
        check = _Check()
        {"layout": _layout, "terms": _terms}[part](check, ruleset[part])
        if check.errors:
            raise ValueError(f"the {part} would not be valid:\n  " + "\n  ".join(check.errors))
        updates.append((path, ruleset))
    if not updates:
        raise ValueError("no ruleset.json to update")
    for path, ruleset in updates:
        _keep_copy(path)
        _save(path, ruleset)
    return {"written": [str(p) for p, _ in updates], "notes": []}


def main():
    json_mode = wants_json()
    parser = argparse.ArgumentParser(description="Dragonbane tables from your own rulebook")
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("pages", help="PDF to one text file per page")
    p.add_argument("pdf")
    p = sub.add_parser("fonts", help="Font of each line on a page, for `layout`")
    p.add_argument("pdf")
    p.add_argument("page", type=int)
    sub.add_parser("schema", help="The shape of a draft")
    check = sub.add_parser("check", help="Validate draft files")
    save = sub.add_parser("write", help="Validate and save draft files")
    gear = sub.add_parser("gear", help="Update only the gear tables from draft files")
    gear.add_argument("files", nargs="+")
    metal = sub.add_parser("metal", help="Mark gear that is, or is not, metal")
    metal.add_argument("--yes", action="append", default=[], metavar="NAME")
    metal.add_argument("--no", action="append", default=[], metavar="NAME")
    for part in ("layout", "terms"):
        words = sub.add_parser(part, help=f"Add only `{part}` words from draft files")
        words.add_argument("files", nargs="+")
    for p in (check, save):
        p.add_argument("files", nargs="+")
        p.add_argument("--pdf", action="append", default=[],
                       help="A book to try `layout` on (may be repeated)")
    save.add_argument("--replace", action="store_true")
    for p in (save, sub.choices["pages"]):
        p.add_argument("--into", help="Write to this folder instead of the kit's private one; "
                                      "no campaign is touched (to try the generator)")
    args = parser.parse_args(strip_json_flag(sys.argv[1:]))

    try:
        if args.action == "schema":
            print(json.dumps(SCHEMA, indent=2, ensure_ascii=False) + "\n\n" + NOTES)
            return
        if args.action == "fonts":
            lines = fonts(args.pdf, args.page)
            emit({"lines": lines}, "\n".join(lines), json_mode)
            return
        if args.action == "pages":
            result = write_pages(args.pdf, Path(args.into) / "pages" / Path(args.pdf).stem
                                 if args.into else None)
            emit(result, f"{result['pages']} pages in {result['folder']} (see index.txt)",
                 json_mode)
            return
        if args.action == "metal":
            result = mark_metal(args.yes, args.no)
            emit(result, f"marked {result['marked']} · old file: {result['backup']}\n"
                         f"unmarked: {'; '.join(result['unmarked']) or '—'}", json_mode)
            return
        draft = load_draft(args.files)
        if args.action in ("layout", "terms"):
            result = write_words(args.action, draft,
                                 CampaignManager("world-state").get_active_campaign_dir())
            emit(result, "\n".join(f"wrote {f}" for f in result["written"]), json_mode)
            return
        if args.action == "gear":
            result = write_gear(draft)
            emit(result, "\n".join([f"wrote {f}" for f in result["written"]]
                                   + [f"old file: {result['backup']}"]
                                   + [f"note: {n}" for n in result["notes"]]), json_mode)
            return
        if args.action == "check":
            notes = _checked(draft, args.pdf)
            emit({"valid": True, "notes": notes},
                 "\n".join(["✓ valid"] + [f"  note: {n}" for n in notes]), json_mode)
            return
        campaign = None if args.into else CampaignManager("world-state").get_active_campaign_dir()
        result = write(draft, campaign, args.into, replace=args.replace, pdfs=args.pdf)
        emit(result, "\n".join([f"wrote {f}" for f in result["written"]]
                               + [f"note: {n}" for n in result["notes"]]), json_mode)
    except (ValueError, subprocess.CalledProcessError) as e:
        sys.exit(emit_error(e, json_mode))


if __name__ == "__main__":
    main()
