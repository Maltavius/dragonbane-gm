#!/bin/bash
# gm-roll.sh - Roll-under checks for Drakar och Demoner (thin wrapper for roll_under.py)
#
#   gm-roll.sh check --skill Smyga | --attribute SMI [--fordel "skäl"] [--nackdel "skäl"] [--avstand] [--no-push]
#   gm-roll.sh check --npc --skill Smyga --fv 12      SLP and monsters give the value
#   gm-roll.sh opposed --skill Smyga --vs-fv 12 [--defending | --open]
#                      [--vs-fordel "skäl"] [--vs-nackdel "skäl"]
#   gm-roll.sh death                                   Death roll at 0 KP
#   gm-roll.sh session-end                             Questions + skills that can be marked
#   gm-roll.sh mark Smyga                              Extra improvement mark
#   --member "<name>" on check/opposed/mark/improve/session-end/teacher/weakness
#                                                      uses that companion's sheet
#   gm-roll.sh improve                                 End of session: roll all marks
#   gm-roll.sh teacher Smyga --teacher-fv 16           A shift of training
#   gm-roll.sh weakness ["new weakness"]               No text strikes it
#   gm-roll.sh push --name "<PC>" --condition Omtöcknad
#
# Sheet between rolls (all take --member "<name>"; death does too):
#   gm-roll.sh coin gm|sm|km +5|-3                     Add or spend coins
#   gm-roll.sh vp -3                                   Spend or restore VP
#   gm-roll.sh memento ["text"]                        No text removes it
#   gm-roll.sh dead --member "<name>"                  A companion dies
#
# Secret roll:  gm-roll.sh dold <FV> [1|-1]            1 boon, -1 bane
#   Prints a random digit and a letter: A dragon, B success, C failure, D demon.
#
# Player rolls their own dice (gm-session.sh dice on):
#   gm-roll.sh check --skill Smyga                     prints what to roll, rolls nothing
#   gm-roll.sh check --skill Smyga --slag 14 --slag 6  (same for opposed, push, death)
#   --slag takes 1-20, drakslag or demonslag; improve takes --slag Smyga=14
#
# All commands accept --json.

source "$(dirname "$0")/common.sh"

require_active_campaign

$PYTHON_CMD "$LIB_DIR/roll_under.py" "$@"
