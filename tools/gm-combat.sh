#!/bin/bash
# gm-combat.sh - Persisted combat state (optional; for fights worth tracking)
#
#   gm-combat.sh start
#   gm-combat.sh add-enemy "Orc Warrior" 22 --ac 17 --init 12
#   gm-combat.sh hp "Orc Warrior" -5
#   gm-combat.sh condition "Orc Warrior" add prone
#   gm-combat.sh next-turn
#   gm-combat.sh header        # render the combat header
#   gm-combat.sh end           # clear state (award XP/loot via gm-player afterwards)
#
# A d20-roll-under campaign (Drakar och Demoner) uses cards and monster tables:
#   gm-combat.sh add-pc
#   gm-combat.sh add-enemy "Svartalf" 12 [--group svartalfer] [--ally]
#   gm-combat.sh add-monster Grip [--label "Gamla gripen"] [--handlingskraft N] [--kp N]
#   gm-combat.sh initiative [--card "Name=1"]    # cards 1-10, redrawn each round
#   gm-combat.sh attack Grip [--attack 3]        # monster attack, hits automatically
#   gm-combat.sh hp | condition | next-turn | header | end
#
# Add --json to any command for a structured envelope.

source "$(dirname "$0")/common.sh"

require_active_campaign

$PYTHON_CMD "$LIB_DIR/combat_manager.py" "$@"
