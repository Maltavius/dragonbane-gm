#!/bin/bash
# gm-roll.sh - Roll-under checks for Dragonbane (thin wrapper for roll_under.py)
#
# Skill names are your book's. Attributes (STR CON AGL INT WIL CHA), conditions,
# coins and dragon/demon are accepted as the English id or as the campaign's own
# word (ruleset.json -> terms).
#
#   gm-roll.sh check --skill <skill> | --attribute AGL [--boon "why"] [--bane "why"] [--ranged] [--no-push]
#   gm-roll.sh check --npc --skill <skill> --value 12   NPCs and monsters give the value
#   gm-roll.sh opposed --skill <skill> --vs-value 12 [--defending | --open]
#                      [--vs-boon "why"] [--vs-bane "why"]
#   gm-roll.sh death                                    Death roll at 0 HP
#   gm-roll.sh aid "<patient>" --skill <healing skill>  First aid; uses a bandage, bane without
#   gm-roll.sh session-end                              Questions + skills that can be marked
#   gm-roll.sh mark <skill>                             Extra improvement mark
#   --member "<name>" on check/opposed/mark/improve/session-end/teacher/weakness
#                                                       uses that companion's sheet
#   gm-roll.sh improve                                  End of session: roll all marks
#   gm-roll.sh teacher <skill> --teacher-value 16       A shift of training
#   gm-roll.sh weakness ["new weakness"]                No text strikes it
#   gm-roll.sh push --name "<PC or companion>" --condition dazed
#
# Sheet between rolls (all take --member "<name>"; death does too):
#   gm-roll.sh coin gold|silver|copper +5|-3            Add or spend coins
#   gm-roll.sh wp -3                                    Spend or restore WP
#   gm-roll.sh memento ["text"]                         No text removes it
#   gm-roll.sh dead --member "<name>"                   A companion dies
#   gm-roll.sh equip "<item>"                           Wield / wear; old armour is packed
#   gm-roll.sh unequip "<item>" [--drop]                To the pack, or gone
#   gm-roll.sh hold ["<weapon>" ...]                    In the hands now (bold in the status line)
#   gm-roll.sh focus ["<companion>"]                    Whose sheet the status line shows
#
# Treasure cards (a drawn card goes back; coin values are rolled and saved):
#   gm-roll.sh treasure [--count N] [--total N] [--no-save] [--member "<name>"]
#
# Magic (all take --member "<name>"):
#   gm-roll.sh cast "<spell>" [--grade 1-3] [--from-book] [--body-die T6 [--body-result N]]
#   gm-roll.sh refund                                   Dragon: pay no WP for that spell
#   gm-roll.sh prepare "<spell>" ...                    Replaces the list; pass a shift yourself
#   gm-roll.sh learn "<spell>" [--from teacher|book]    A trick at once; a spell is noted
#   gm-roll.sh study "<spell>" [--skill <language>]     After the session, costs the school's mark
#
# Secret roll:  gm-roll.sh secret <value> [1|-1]        1 boon, -1 bane
#   Prints a random digit and a letter: A dragon, B success, C failure, D demon.
#
# Player rolls their own dice (gm-session.sh dice on):
#   gm-roll.sh check --skill <skill>                    prints what to roll, rolls nothing
#   gm-roll.sh check --skill <skill> --die 14 --die 6   (same for opposed, push, death)
#   --die takes 1-20, dragon or demon; improve takes --die <skill>=14
#
# All commands accept --json.

source "$(dirname "$0")/common.sh"

require_active_campaign

case "$1" in
    treasure) $PYTHON_CMD "$LIB_DIR/dragonbane_treasure.py" "$@" ;;
    cast|refund|prepare|learn|study) $PYTHON_CMD "$LIB_DIR/dragonbane_casting.py" "$@" ;;
    *) $PYTHON_CMD "$LIB_DIR/roll_under.py" "$@" ;;
esac
