#!/bin/bash
# gm-time.sh - Update campaign time (wrapper for time_manager.py)
#
#   gm-time.sh <time_of_day> <date> [--ticks N] [--duration "<text>"]
# Time-clocks advance by elapsed magnitude: minutes/hours/same-day → 1 tick,
# N days → N ticks, N weeks → 7*N ticks. Default (neither flag) is 1.

source "$(dirname "$0")/common.sh"

# Dragonbane: rounds, stretches, shifts and rests (words from terms.time).
#   gm-time.sh pass <n> round|stretch|shift
#   gm-time.sh rest round|stretch|shift [--who "<name>" ... | --party]
#                   [--care "<name>"] [--heal "[name=]<condition>"]
#                   [--hp-die N ...] [--wp-die N]     (player rolls ON)
#                   [--eat]   long rest: the PC eats a ration if they have not eaten today
# Dragonbane travel and survival (--who "<name>" ... | --party where it applies):
#   gm-time.sh travel --skill <wilderness skill> [--guide "<name>"] | --road
#   gm-time.sh eat [--other]                    One ration each; --other: other food, packs untouched
#   gm-time.sh cold --skill <wilderness skill>  Failure: D6 HP and WP, no healing
#   gm-time.sh warm                             Warm again
#   gm-time.sh expose <virulence>               Exposed to a disease
#   gm-time.sh sickness ["<name>"] [--carer "<name>" --skill <healing skill>] [--boon "why"]
#   gm-time.sh light "<name>" [--die-size 6] [--item "<pack line>" --who "<name>"]
#                                               Burns until a 1, a shift at most; an item burns away
# Food from the wild (--who, --die, --boon, --bane); pass the shift yourself:
#   gm-time.sh hunt --skill <hunting skill>     Success rolls which animal
#   gm-time.sh catch --skill <weapon or hunting skill> --rations 2d6
#   gm-time.sh fish --skill <hunting skill> [--net]
#   gm-time.sh gather --skill <wilderness skill>
#   gm-time.sh cook --skill <wilderness skill> | --auto
#   gm-time.sh eat --raw meat|plants
# Poison (--who | --party):
#   gm-time.sh poison <potency> lethal|paralyzing|sleeping
#   gm-time.sh poison-turn ["<name>"]           On the victim's turn
#   gm-time.sh antidote
# travel also takes [--carried "<name>"] [--str-die N] [--encounter <die>]
#   gm-time.sh douse|flicker "<name>"           Put out / an extra roll
case "$1" in
    travel|eat|cold|warm|expose|sickness|light|douse|flicker|hunt|catch|fish|gather|cook|poison|poison-turn|antidote)
        require_active_campaign
        $PYTHON_CMD "$LIB_DIR/dragonbane_survival.py" "$@"
        exit $? ;;
esac

if [ "$1" = "pass" ] || [ "$1" = "rest" ]; then
    require_active_campaign
    $PYTHON_CMD "$LIB_DIR/dragonbane_time.py" "$@"
    exit $?
fi

if [ -z "$1" ] || [ -z "$2" ]; then
    echo "Usage: gm-time.sh <time_of_day> <date> [--ticks N] [--duration \"<text>\"]"
    echo "Example: gm-time.sh \"Dawn\" \"16th day of Harvestmoon, Year 1247\""
    echo "         gm-time.sh \"Noon\" \"19th of Harvestmoon\" --duration \"3 days\""
    exit 1
fi

TIME_OF_DAY="$1"
DATE="$2"
shift 2

TICKS_FLAG=""
DURATION=""
while [ $# -gt 0 ]; do
    case "$1" in
        --ticks)
            if [ $# -lt 2 ]; then
                echo "[ERROR] --ticks requires a number" >&2
                exit 1
            fi
            TICKS_FLAG="$2"
            shift 2
            ;;
        --duration)
            if [ $# -lt 2 ]; then
                echo "[ERROR] --duration requires a value" >&2
                exit 1
            fi
            DURATION="$2"
            shift 2
            ;;
        *)
            echo "[ERROR] Unknown argument: $1" >&2
            echo "Usage: gm-time.sh <time_of_day> <date> [--ticks N] [--duration \"<text>\"]"
            exit 1
            ;;
    esac
done

require_active_campaign

$PYTHON_CMD "$LIB_DIR/time_manager.py" update "$TIME_OF_DAY" "$DATE"
RESULT=$?
if [ $RESULT -ne 0 ]; then exit $RESULT; fi

# A new shift or date gives Dragonbane rests back (no-op for other kits).
$PYTHON_CMD "$LIB_DIR/dragonbane_time.py" sync

# Pressure: time passing advances every advance_on=time threat clock,
# scaled to how much time actually passed (default 1).
RESOLVE_ARGS=(ticks)
if [ -n "$TICKS_FLAG" ]; then
    RESOLVE_ARGS+=(--ticks "$TICKS_FLAG")
fi
if [ -n "$DURATION" ]; then
    RESOLVE_ARGS+=(--duration "$DURATION")
fi
CLOCK_TICKS=$($PYTHON_CMD "$LIB_DIR/time_manager.py" "${RESOLVE_ARGS[@]}")
RESULT=$?
if [ $RESULT -ne 0 ]; then exit $RESULT; fi

$PYTHON_CMD "$LIB_DIR/threat_clocks.py" tick-time --ticks "$CLOCK_TICKS"

# Reactivity: time passing can fire on_time consequences (e.g. nightfall, deadlines).
echo ""
bash "$TOOLS_DIR/gm-consequence.sh" tick
exit 0
