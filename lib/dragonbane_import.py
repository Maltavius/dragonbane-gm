#!/usr/bin/env python3
"""
Import ready-made roll-under characters: one becomes the player character, the
rest join the party as companions.

The file is {"characters": [...]} with the English keys read below. A file written
in another language is read through a key map ({"their key": "our key"}). Names of
skills, attributes, items and spells are the book's own and are kept as written.
Everything is checked before anything is saved.
"""

import contextlib
import io
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

sys.path.insert(0, str(Path(__file__).parent))

from dragonbane_magic import magic_block
from game_core import carry_load, mark_boxes
from npc_manager import NPCManager
from schemas import validate_character


def _read(path) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise ValueError(f"could not read {path}: {e}")


def _rename(value: Any, keys: Dict[str, str]) -> Any:
    if isinstance(value, dict):
        return {keys.get(k, k): _rename(v, keys) for k, v in value.items()}
    if isinstance(value, list):
        return [_rename(v, keys) for v in value]
    return value


def _edit(text: str, edits: Dict[str, str], name: str) -> str:
    for old, new in edits.items():
        if old not in text:
            raise ValueError(f"{name}: the background does not contain '{old}'")
        text = text.replace(old, new)
    return text


def build_sheet(gen, entry: Dict[str, Any]) -> Dict[str, Any]:
    """The campaign's sheet for one character of the file; its numbers are kept."""
    name = entry.get('name')
    try:
        stats = {gen._attribute(k): v for k, v in entry['attributes'].items()}

        skills = {**entry['skills'], **entry.get('weapon_skills', {})}
        unknown = sorted(set(skills) - set(gen.kit.skills()))
        if unknown:
            raise ValueError(f"skills the kit does not have: {', '.join(unknown)}")
        secondary = {skill: {'value': row['value'], 'attribute': gen._attribute(row['attribute'])}
                     for skill, row in (entry.get('secondary_skills') or {}).items()}

        book = {s['name'].casefold(): s for s in gen._book_spells()}
        known, tricks = [], []
        for spell in entry.get('spells') or []:
            found = book.get(spell.casefold())
            if found is None:
                raise ValueError(f"'{spell}' is not in spells.json")
            (tricks if found.get('trick') else known).append(found['name'])

        weapons = []
        for weapon in entry.get('weapons') or []:
            features = weapon.get('features') or []
            if isinstance(features, str):
                features = [f.strip() for f in features.split(',') if f.strip()]
            weapons.append({**weapon, 'range': str(weapon.get('range', '')),
                            'features': [f[:1].upper() + f[1:] for f in features]})

        bonus = {gen._attribute(k): v for k, v in (entry.get('damage_bonus') or {}).items()}
        coins = entry.get('coins') or {}
        sheet = {
            'name': name, 'race': entry['kin'], 'class': entry['profession'],
            'age': entry['age'], 'level': 1, 'status': 'alive', 'stats': stats,
            'skills': skills, 'secondary_skills': secondary,
            'conditions': list(entry.get('conditions') or []),
            'hp': {'current': entry['hp'], 'max': entry['hp']},
            'wp': {'current': entry['wp'], 'max': entry['wp']},
            'death_rolls': dict(entry.get('death_rolls') or {'successes': 0, 'failures': 0}),
            'damage_bonus': {a: bonus.get(a) for a in ('STR', 'AGL')},
            'movement': entry['movement'],
            'features': list(entry.get('abilities') or []),
            'equipment': list(entry.get('equipment') or []), 'weapons': weapons,
            'armor': entry.get('armor'), 'helmet': entry.get('helmet'),
            'trinkets': list(entry.get('trinkets') or []),
            'mounts': list(entry.get('mounts') or []),
            'gold': coins.get('gold', 0), 'silver': coins.get('silver', 0),
            'copper': coins.get('copper', 0),
            'weakness': entry.get('weakness'), 'memento': entry.get('memento'),
            'appearance': entry.get('appearance'), 'background': entry.get('background'),
            'rest': {'round': False, 'stretch': False},
        }
        if known or tricks:
            sheet['magic'] = magic_block(known, tricks, gen._prepared_limit(stats))
        sheet['improvement_marks'] = mark_boxes(sheet, [])
        sheet['carrying_capacity'] = entry.get('carrying_capacity') or carry_load(
            sheet, gen.terms.item('backpack'), gen.terms.item('ration'))['capacity']
    except KeyError as e:
        raise ValueError(f"{name}: missing {e}")
    except ValueError as e:
        raise ValueError(f"{name}: {e}")
    valid, errors = validate_character(sheet, gen.kit)
    if not valid:
        raise ValueError(f"{name}: {'; '.join(errors)}")
    return sheet


def import_characters(gen, path, pc: str, keys=None, edits=None,
                      replace: bool = False) -> Dict[str, Any]:
    """`pc` names the player character; everyone else becomes a companion.
    `edits` is a file {name: {old text: new text}} applied to the backgrounds."""
    data = _rename(_read(path), _read(keys) if keys else {})
    entries: List[Dict[str, Any]] = data.get('characters') or []
    names = [e.get('name') for e in entries]
    if not entries or not all(names) or len(set(names)) != len(names):
        raise ValueError("the file needs 'characters', each with its own name")
    if pc not in names:
        raise ValueError(f"no '{pc}' in the file - choose one of: {', '.join(names)}")
    changes = _read(edits) if edits else {}
    if set(changes) - set(names):
        raise ValueError(f"edits for unknown names: {', '.join(set(changes) - set(names))}")

    players = gen.players
    npc_manager = NPCManager(str(players.campaign_dir.parent.parent))
    npcs = players.json_ops.load_json('npcs.json') or {}
    if not replace:
        if players.character_file.exists():
            raise ValueError("this campaign already has a character (--replace to overwrite)")
        taken = [n for n in names if (npcs.get(n) or {}).get('character_sheet')]
        if taken:
            raise ValueError(f"already in the party: {', '.join(taken)} (--replace to overwrite)")

    sheets = {}
    for entry in entries:
        name = entry['name']
        if name in changes:
            entry['background'] = _edit(entry.get('background') or '', changes[name], name)
        valid, error = npc_manager.validators.validate_name(name)
        if not valid:
            raise ValueError(f"{name}: {error}")
        sheets[name] = build_sheet(gen, entry)

    companions = [n for n in names if n != pc]
    with contextlib.redirect_stdout(io.StringIO()):
        for name in companions:
            if name not in npcs:
                sheet = sheets[name]
                npc_manager.create_npc(
                    name, f"{sheet['race']}, {sheet['age']}, {sheet['class']}. "
                          f"{sheet['appearance'] or ''}".strip(), 'friendly')
        npcs = players.json_ops.load_json('npcs.json') or {}
        for name in companions:
            npcs[name]['is_party_member'] = True
            npcs[name]['character_sheet'] = sheets[name]
        if not (players.json_ops.save_json('npcs.json', npcs)
                and players.json_ops.save_json('character.json', sheets[pc])):
            raise ValueError("could not save the characters")
        players.set_current_player(pc)
    return {'player_character': pc, 'companions': companions}
