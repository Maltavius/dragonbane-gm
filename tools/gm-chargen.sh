#!/bin/bash
# gm-chargen.sh - Drakar och Demoner character creation (wrapper for dod_chargen.py)
#
# Give your own value, or --sla to use the random table (never automatic). In order:
#   start [--restart]   slakte X|--sla   yrke X|--sla [--skola Y]   formaga X
#   alder X|--sla       namn X|--sla [--tillnamn Y | --sla-tillnamn]
#   egenskaper          byt STY INT            (one swap, optional)
#   fardigheter "A" "B" ...                    besvarjelser --besvarjelse X --trick Y (x3 each)
#   agodelar 1-6|--sla [--val X]
#   svaghet|minnessak|utseende "text"|--sla|--ingen
#     utseende --sla rolls three times; identical results count once
#     utseende --bara-slag   same roll for a companion/SLP, saves nothing
#   status              finish [--replace]

source "$(dirname "$0")/common.sh"

require_active_campaign

$PYTHON_CMD "$LIB_DIR/dod_chargen.py" "$@"
