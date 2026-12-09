#!/bin/bash
# gm-chargen.sh - Dragonbane character creation (wrapper for dragonbane_chargen.py)
#
# Give your own value, or --roll to use the random table (never automatic). In order:
#   start [--restart]   kin X|--roll   profession X|--roll [--school Y]   ability X
#   age X|--roll        name X|--roll [--surname Y | --roll-surname]
#   attributes          swap STR INT           (one swap, optional)
#   skills "A" "B" ...                         spells --spell X --trick Y (x3 each)
#   gear 1-6|--roll [--choose X]
#   weakness|memento|appearance "text"|--roll|--none
#     appearance --roll rolls three times; identical results count once
#     appearance --roll-only   same roll for a companion/NPC, saves nothing
#   status              finish [--replace]
#   migrate-magic       old sheets: spells from the abilities into the magic block
#   import FILE --pc "Name" [--keys MAP] [--edits CHANGES] [--replace]
#     ready-made characters: Name is the PC, the others join as companions

source "$(dirname "$0")/common.sh"

require_active_campaign

$PYTHON_CMD "$LIB_DIR/dragonbane_chargen.py" "$@"
