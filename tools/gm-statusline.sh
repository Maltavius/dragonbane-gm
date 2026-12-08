#!/usr/bin/env bash
# gm-statusline.sh - Always-on game HUD for the AI Game Master.
#
# Auto-derives a 3-line heads-up display from the active campaign's state
# files (character.json + campaign-overview.json). The agent does NOTHING
# extra: these files are already persisted every turn per the golden rule,
# and Claude Code re-runs this script after every assistant message.
#
# Wired via the project's .claude/settings.json `statusLine` setting, so it
# only overrides the global status line inside this repo.

input=$(cat)  # Claude Code JSON payload on stdin (unused; we read state files)

# Anchor to repo root via this script's location, not cwd.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# 256-color palette (kept light: docs warn multi-line + heavy ANSI can glitch)
GREEN=$'\033[38;5;42m'
AMBER=$'\033[38;5;214m'
RED=$'\033[38;5;203m'
TEAL=$'\033[38;5;51m'
GOLD=$'\033[38;5;220m'
DIM=$'\033[38;5;244m'
FAINT=$'\033[38;5;238m'
BOLD=$'\033[1m'
RESET=$'\033[0m'
SEP="${DIM}·${RESET}"
SEPV="${FAINT}│${RESET}"   # vertical segment separator for the vitals line

# Horizontal rule that frames the HUD (drawn both above and below it) to set it
# apart from the conversation above and the input/permissions area below. Width
# auto-detects the terminal; falls back to 80 when stdout is not a tty (the usual
# case for a status-line subprocess). Args let the rule react to danger state:
#   divider [rule_color] [ornament_color]
# Defaults are a calm faint rule with a teal ornament.
hud_width() {
    local cols="$COLUMNS"
    case "$cols" in ''|*[!0-9]*) cols=$(tput cols 2>/dev/null) ;; esac
    case "$cols" in ''|*[!0-9]*) cols=80 ;; esac
    [ "$cols" -gt 120 ] && cols=120
    [ "$cols" -lt 24  ] && cols=24
    printf '%s' "$cols"
}

divider() {
    local rule="${1:-$FAINT}" orn="${2:-$TEAL}"
    local cols mid half left right
    cols=$(hud_width)
    mid="◆"                                  # single-width ornament (no wrap)
    half=$(( (cols - 1) / 2 ))
    printf -v left  '%*s' "$half" '';            left="${left// /─}"
    printf -v right '%*s' "$(( cols - 1 - half ))" ''; right="${right// /─}"
    printf '%s%s%s%s%s%s%s\n' "$rule" "$left" "$orn" "$mid" "$rule" "$right" "$RESET"
}

ACTIVE_FILE="$ROOT/world-state/active-campaign.txt"
if [ ! -f "$ACTIVE_FILE" ] || [ ! -s "$ACTIVE_FILE" ]; then
    divider
    printf '%s⚔ %sGM%s  %sno campaign yet%s  %s  %s%s/gm%s %sto begin — import a book, build a world, or jump into a one-shot%s\n' \
        "$TEAL" "$BOLD" "$RESET" "$DIM" "$RESET" "$SEP" "$BOLD" "$TEAL" "$RESET" "$DIM" "$RESET"
    divider
    exit 0
fi
ACTIVE=$(tr -d '[:space:]' < "$ACTIVE_FILE")

CAMP="$ROOT/world-state/campaigns/$ACTIVE"
CHAR="$CAMP/character.json"
OVER="$CAMP/campaign-overview.json"

if [ ! -f "$CHAR" ]; then
    divider
    printf '%s⚔ %sGM%s  %s%s%s  %sno character yet%s  %s  %s%s/gm%s %sto begin — "who are you in this world?"%s\n' \
        "$TEAL" "$BOLD" "$RESET" "$BOLD" "$ACTIVE" "$RESET" "$DIM" "$RESET" "$SEP" "$BOLD" "$TEAL" "$RESET" "$DIM" "$RESET"
    divider
    exit 0
fi

# --- Dragonbane (d20 roll-under) --------------------------------------------
# Its own sheet and HUD: no level, XP, AC or gp. The words come from the
# campaign's ruleset.json -> terms. Every other campaign falls through below.
MODEL=$(jq -r '.resolution | if type == "object" then .model else . end // empty' "$CAMP/ruleset.json" 2>/dev/null)
if [ "$MODEL" = "d20-roll-under" ]; then
    # Print one value, or "–" when it is missing or the file cannot be read.
    field() {
        local v
        v=$(jq -r "($2) // empty | tostring | gsub(\"[[:cntrl:]]\"; \" \")" "$1" 2>/dev/null)
        printf '%s' "${v:-–}"
    }
    num() { case "$1" in ''|*[!0-9]*) return 1 ;; esac; }
    # A word from the campaign's terms: term <path> <English default>.
    term() {
        local v
        v=$(jq -r ".terms.$1 // empty" "$CAMP/ruleset.json" 2>/dev/null)
        printf '%s' "${v:-$2}"
    }

    # The character in focus (gm-roll.sh focus) takes the main panel: the PC, or
    # a party member's own sheet. Everyone else is listed to the right.
    NPCS="$CAMP/npcs.json"
    FOCUS=$(jq -r '.preferences.status_focus // empty' "$OVER" 2>/dev/null)
    SHOWN=""
    if [ -n "$FOCUS" ]; then
        SHOWN=$(jq -c --arg n "$FOCUS" '.[$n] | select(.is_party_member and .character_sheet)
                    | .character_sheet + {name: $n}' "$NPCS" 2>/dev/null)
    fi
    if [ -z "$SHOWN" ]; then
        FOCUS=""
        SHOWN=$(cat "$CHAR")
    fi
    sheet() {
        local v
        v=$(printf '%s' "$SHOWN" | jq -r "($1) // empty | tostring | gsub(\"[[:cntrl:]]\"; \" \")" 2>/dev/null)
        printf '%s' "${v:-–}"
    }

    NAME=$(sheet '.name');          RACE=$(sheet '.race')
    CLASS=$(sheet '.class');        STATUS=$(sheet '.status')
    HP_CUR=$(sheet '.hp.current');  HP_MAX=$(sheet '.hp.max')
    WP_CUR=$(sheet '.wp.current');  WP_MAX=$(sheet '.wp.max')
    ARMOUR=$(sheet '.armor.rating')
    HELMET=$(sheet '.helmet.rating')
    GOLD_N=$(sheet '.gold'); SILVER_N=$(sheet '.silver'); COPPER_N=$(sheet '.copper')
    CONDS=$(printf '%s' "$SHOWN" | jq -r '(.conditions // []) | join(", ")' 2>/dev/null)
    LOC=$(field "$OVER" '.player_position.current_location')
    DATE=$(field "$OVER" '.current_date');  TOD=$(field "$OVER" '.time_of_day')

    # HP drives the bar colour, the frame and the status word.
    FILLED=0; HPC="$DIM"; STATE="–"; STATEC="$DIM"; RULEC="$FAINT"; ORNC="$TEAL"
    if num "$HP_CUR" && num "$HP_MAX" && [ "$HP_MAX" -gt 0 ]; then
        FILLED=$(( HP_CUR * 10 / HP_MAX ))
        [ "$FILLED" -gt 10 ] && FILLED=10
        if   [ $(( HP_CUR * 100 )) -ge $(( HP_MAX * 75 )) ]; then
            HPC="$GREEN"; STATE=$(term ui.unhurt Unhurt)
        elif [ $(( HP_CUR * 100 )) -ge $(( HP_MAX * 30 )) ]; then
            HPC="$AMBER"; STATE=$(term ui.wounded Wounded); STATEC="$AMBER"; RULEC="$AMBER"; ORNC="$AMBER"
        else
            HPC="$RED"; STATE=$(term ui.badly_wounded "Badly wounded")
            STATEC="${BOLD}${RED}"; RULEC="$STATEC"; ORNC="$STATEC"
        fi
        if [ "$HP_CUR" -eq 0 ]; then
            STATE=$(term ui.dying "Dying · death rolls {successes} successes / {failures} failures")
            STATE=${STATE//\{successes\}/$(sheet '.death_rolls.successes')}
            STATE=${STATE//\{failures\}/$(sheet '.death_rolls.failures')}
        fi
    fi
    if [ "$STATUS" = "dead" ]; then
        FILLED=0; HPC="$RED"; STATE=$(term ui.dead Dead)
        STATEC="${BOLD}${RED}"; RULEC="$STATEC"; ORNC="$STATEC"
    fi

    BAR=""
    for (( i = 0; i < 10; i++ )); do
        if [ "$i" -lt "$FILLED" ]; then BAR+="█"; else BAR+="░"; fi
    done
    # A helmet adds to the armour value; the total is shown, then its share.
    DEFENCE="$ARMOUR"
    if num "$HELMET"; then
        BASE=0; num "$ARMOUR" && BASE="$ARMOUR"
        DEFENCE="$(( BASE + HELMET )) ($(term ui.of_which_helmet helmet) $HELMET)"
    fi
    TAIL="${STATEC}${STATE}${RESET}"
    [ -n "$CONDS" ] && TAIL+=" ${SEP} ${AMBER}${CONDS}${RESET}"

    # Weapons at hand; the ones held right now are bold.
    ARMS=""
    while IFS=$'\t' read -r held weapon; do
        [ -n "$weapon" ] || continue
        [ -n "$ARMS" ] && ARMS+=" ${SEP} "
        if [ "$held" = "1" ]; then ARMS+="${BOLD}${weapon}${RESET}"; else ARMS+="${DIM}${weapon}${RESET}"; fi
    done < <(printf '%s' "$SHOWN" | jq -r '(.holding // []) as $h | (.weapons // [])[]
                 | .name as $n | [(if ($h | index($n)) then "1" else "0" end), $n] | @tsv' 2>/dev/null)

    # The others: the PC (when someone else is in focus) and the party.
    OTHERS=()
    while IFS=$'\t' read -r who cur max state; do
        [ -n "$who" ] || continue
        colour="$GREEN"
        if num "$cur" && num "$max" && [ "$max" -gt 0 ]; then
            [ $(( cur * 100 )) -lt $(( max * 75 )) ] && colour="$AMBER"
            [ $(( cur * 100 )) -lt $(( max * 30 )) ] && colour="$RED"
        fi
        line="${who} ${colour}${cur}/${max}${RESET}"
        [ -n "$state" ] && line+=" ${AMBER}${state}${RESET}"
        OTHERS+=("$line")
    done < <({
        row='[.name, (.hp.current | tostring), (.hp.max | tostring), ((.conditions // []) | join(", "))] | @tsv'
        [ -n "$FOCUS" ] && jq -r "$row" "$CHAR" 2>/dev/null
        jq -r --arg focus "$FOCUS" "to_entries[]
              | select(.value.is_party_member and .value.character_sheet and .key != \$focus)
              | .value.character_sheet + {name: .key} | $row" "$NPCS" 2>/dev/null
    })

    # Printed width of a line without its colour codes.
    width() { local plain; plain=$(printf '%s' "$1" | sed 's/\x1b\[[0-9;]*m//g'); printf '%s' "${#plain}"; }

    # The others go beside the short lines, never beside the long vitals line,
    # flush with the right end of the frame. No line starts with a space: Claude
    # Code trims it, which would shift what is aligned after it.
    LEFT=("${TEAL}⚔ ${BOLD}${NAME}${RESET}  ${DIM}${RACE} ${CLASS}${RESET}  ${SEP}  ${AMBER}${LOC}${RESET}")
    [ -n "$ARMS" ] && LEFT+=("${DIM}$(term ui.at_hand "At hand")${RESET} ${ARMS}")
    LEFT+=("${DIM}${DATE} ${RESET}${SEP}${DIM} ${TOD}${RESET}")
    if [ "${#OTHERS[@]}" -gt 0 ]; then
        cols=$(hud_width)
        slots=${#LEFT[@]}
        for (( i = slots; i < ${#OTHERS[@]}; i++ )); do
            OTHERS[slots-1]+=" ${SEP} ${OTHERS[i]}"
        done
        for (( i = 0; i < slots && i < ${#OTHERS[@]}; i++ )); do
            gap=$(( cols - $(width "${LEFT[i]}") - $(width "${OTHERS[i]}") ))
            [ "$gap" -lt 3 ] && gap=3
            printf -v pad '%*s' "$gap" ''
            LEFT[i]+="${pad}${OTHERS[i]}"
        done
    fi

    divider "$RULEC" "$ORNC"
    printf '%s\n' "${LEFT[0]}"
    printf '%s\n' "$(term ui.hp HP) ${HPC}${BAR}${RESET} ${HP_CUR}/${HP_MAX} ${SEPV} $(term ui.wp WP) ${WP_CUR}/${WP_MAX} ${SEPV} ${DIM}$(term ui.armor Armor)${RESET} ${DEFENCE} ${SEPV} ${GOLD}${GOLD_N} $(term coins.gold gc) ${SILVER_N} $(term coins.silver sc) ${COPPER_N} $(term coins.copper cc)${RESET} ${SEPV} ${TAIL}"
    printf '%s\n' "${LEFT[@]:1}"
    divider "$RULEC" "$ORNC"
    exit 0
fi

# --- Character fields -------------------------------------------------------
IFS=$'\t' read -r NAME RACE CLASS LEVEL AC GP HP_CUR HP_MAX XP_CUR XP_NEXT LOC < <(
    jq -r '
      [ (.name // .identity.name // "?"),
        (.race // .identity.race // "?"),
        (.class // .identity.class // "?"),
        (.level // .progression.level // 1),
        (.ac // .vitals.ac // "?"),
        (.gold // .inventory.gold // 0),
        (.hp.current // .vitals.hp.current // .hp // 0),
        (.hp.max // .vitals.hp.max // .hp // 0),
        (.xp.current // .progression.xp.current // .xp // 0),
        (.xp.next_level // .progression.xp.next_level // 0),
        (.current_location // .details.current_location // "?")
      ] | @tsv' "$CHAR"
)

# Conditions array -> status label; fall back to HP-derived state.
CONDS=$(jq -r '(.conditions // []) | map(ascii_downcase) | join(", ")' "$CHAR" 2>/dev/null)

# --- Overview fields (location/time/date) -----------------------------------
DATE="" ; TOD="" ; OLOC=""
if [ -f "$OVER" ]; then
    IFS=$'\t' read -r DATE TOD OLOC < <(
        jq -r '[ (.current_date // ""), (.time_of_day // ""), (.player_position.current_location // "") ] | @tsv' "$OVER"
    )
fi
# Prefer overview's live location if present.
[ -n "$OLOC" ] && LOC="$OLOC"

# --- HP bar -----------------------------------------------------------------
BAR_W=10
if [ "$HP_MAX" -gt 0 ] 2>/dev/null; then
    PCT=$(( HP_CUR * 100 / HP_MAX ))
    FILLED=$(( HP_CUR * BAR_W / HP_MAX ))
else
    PCT=0 ; FILLED=0
fi
[ "$FILLED" -gt "$BAR_W" ] && FILLED=$BAR_W
[ "$FILLED" -lt 0 ] && FILLED=0
EMPTY=$(( BAR_W - FILLED ))

# HP state drives the bar color AND the frame: calm when healthy, amber when
# wounded, a bold red glow when critical.
if   [ "$PCT" -ge 50 ]; then HPC="$GREEN"; STATE="Normal";   RULEC="$FAINT";        ORNC="$TEAL";          STATEC="$DIM"
elif [ "$PCT" -ge 25 ]; then HPC="$AMBER"; STATE="Wounded";  RULEC="$AMBER";        ORNC="$AMBER";         STATEC="$AMBER"
else                         HPC="$RED";   STATE="Critical"; RULEC="${BOLD}${RED}"; ORNC="${BOLD}${RED}";  STATEC="${BOLD}${RED}"
fi
# A named condition (poisoned, etc.) overrides the label but keeps the HP color.
[ -n "$CONDS" ] && { STATE="$CONDS"; [ "$PCT" -ge 50 ] && STATEC="$AMBER"; }

BAR=""
[ "$FILLED" -gt 0 ] && printf -v F "%${FILLED}s" && BAR="${F// /█}"
[ "$EMPTY"  -gt 0 ] && printf -v E "%${EMPTY}s"  && BAR="${BAR}${E// /░}"

# --- Render (3 lines) -------------------------------------------------------
# Build each line as a string, then emit. Clearer than one packed printf.

L1="${TEAL}⚔ ${BOLD}${NAME}${RESET}  ${DIM}Lv${LEVEL} ${RACE} ${CLASS}${RESET}  ${SEP}  ${AMBER}${LOC}${RESET}"
L2="  HP ${HPC}${BAR}${RESET} ${HP_CUR}/${HP_MAX} ${SEPV} ${DIM}AC${RESET} ${AC} ${SEPV} ${GOLD}${GP}gp${RESET} ${SEPV} ${DIM}XP${RESET} ${XP_CUR}/${XP_NEXT} ${SEPV} ${STATEC}${STATE}${RESET}"

# Top rule — frames the HUD off from the conversation above.
divider "$RULEC" "$ORNC"

printf '%s\n' "$L1"
printf '%s\n' "$L2"

# Line 3: world clock (only if we have it)
if [ -n "$DATE" ] || [ -n "$TOD" ]; then
    printf '  %s%s %s %s%s\n' "$DIM" "$DATE" "$SEP" "$TOD" "$RESET"
fi

# Closing rule — separates the HUD from the input / permissions area below.
divider "$RULEC" "$ORNC"
