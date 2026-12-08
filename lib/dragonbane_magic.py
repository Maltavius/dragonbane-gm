#!/usr/bin/env python3
"""
The magic block of a roll-under sheet: {known, prepared, tricks}.

Spell names come from the campaign's spells.json (read from the user's own books);
nothing here knows any of them. Pure functions: the caller loads and saves.
"""

from typing import Any, Dict, List, Tuple

NEW_SPELLS = 3
NEW_TRICKS = 3


def _key(name: str) -> str:
    return " ".join(str(name).split()).casefold()


def _index(spells: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    return {_key(s["name"]): s for s in spells}


def new_magician(spells: List[Dict[str, Any]], school: str, general: str,
                 chosen: List[str], tricks: List[str]) -> Tuple[List[str], List[str]]:
    """The book's spelling of a new magician's choices. Spells are of the first
    level; spells and tricks both come from the school or from general magic."""
    index = _index(spells)
    schools = {_key(school), _key(general or "")} - {""}

    def pick(names: List[str], trick: bool) -> List[str]:
        what = "trick" if trick else "first-level spell"
        picked = []
        for name in names:
            entry = index.get(_key(name))
            if (entry is None or bool(entry.get("trick")) != trick
                    or _key(entry.get("school") or "") not in schools
                    or (not trick and entry.get("level") != 1)):
                allowed = sorted(s["name"] for s in spells
                                 if bool(s.get("trick")) == trick
                                 and _key(s.get("school") or "") in schools
                                 and (trick or s.get("level") == 1))
                raise ValueError(f"'{name}' is not a {what} of {school} or general magic - "
                                 f"choose from: {', '.join(allowed)}")
            if entry["name"] in picked:
                raise ValueError(f"'{entry['name']}' is chosen twice")
            picked.append(entry["name"])
        return picked

    return pick(chosen, False), pick(tricks, True)


def magic_block(known: List[str], tricks: List[str], limit: int) -> Dict[str, List[str]]:
    """Tricks are always prepared; of the spells at most `limit` are."""
    return {"known": list(known), "prepared": list(known[:limit]), "tricks": list(tricks)}


def from_features(features: List[str], spells: List[Dict[str, Any]],
                  limit: int) -> Tuple[List[str], Dict[str, List[str]]]:
    """(features without the spells, magic block) for a sheet that lists its
    spells among the abilities. Names not in `spells` stay where they are."""
    index = _index(spells)
    kept, known, tricks = [], [], []
    for feature in features:
        entry = index.get(_key(feature))
        if entry is None:
            kept.append(feature)
        else:
            (tricks if entry.get("trick") else known).append(entry["name"])
    return kept, magic_block(known, tricks, limit)
