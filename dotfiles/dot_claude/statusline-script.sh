#!/bin/bash

# The session that runs this keeps the PATH of the shell it was launched from, which can
# predate the shell config: jq then goes missing and the line comes out empty.
PATH="/opt/homebrew/bin:/home/linuxbrew/.linuxbrew/bin:$HOME/.local/bin:$PATH"

# Read JSON input from stdin
input=$(cat)

# Extract data from JSON
model_name=$(echo "$input" | jq -r '.model.display_name')
current_dir=$(echo "$input" | jq -r '.workspace.current_dir')
effort=$(echo "$input" | jq -r '.effort.level // empty')

# Get git branch info (skip locks for safety)
cd "$current_dir" 2>/dev/null || cd "$(echo "$input" | jq -r '.cwd')" 2>/dev/null || true

branch=""
changed_files_count=""
if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    # Get current branch, skipping optional locks
    branch=$(git branch --show-current 2>/dev/null || git rev-parse --abbrev-ref HEAD 2>/dev/null || echo "detached")

    # Count changed files (modified, added, deleted)
    changed_files_count=$(git status --porcelain 2>/dev/null | wc -l | tr -d ' ')
fi

# Get directory name (basename of current directory)
dir_name=$(basename "$current_dir")

# Flexoki color palette (dark theme 400 values)
FX_CYAN="\033[38;2;58;169;159m"     # #3AA99F
FX_YELLOW="\033[38;2;208;162;21m"   # #D0A215
FX_ORANGE="\033[38;2;218;112;44m"   # #DA702C
FX_RED="\033[38;2;209;77;65m"       # #D14D41
FX_GREEN="\033[38;2;135;154;57m"    # #879A39
FX_BLUE="\033[38;2;67;133;190m"     # #4385BE
FX_PURPLE="\033[38;2;139;126;200m"  # #8B7EC8

# UI colors
GRAY="\033[38;2;128;128;128m"
WHITE="\033[37m"
RESET="\033[0m"

# Burn pace vs the ideal straight line: always shown, but gray within +/-5% so a
# small drift does not read as an alarm
pace_badge() {
    local d="$1" color arrow
    if [ "$d" -gt 5 ]; then
        color="$FX_RED"; arrow="↑"
    elif [ "$d" -lt -5 ]; then
        color="$FX_GREEN"; arrow="↓"
    elif [ "$d" -gt 0 ]; then
        color="$GRAY"; arrow="↑"
    elif [ "$d" -lt 0 ]; then
        color="$GRAY"; arrow="↓"
    else
        color="$GRAY"; arrow="="
    fi
    [ "$d" -lt 0 ] && d=$((-d))
    printf " ${color}%s%d%%${RESET}" "$arrow" "$d"
}

# Get context info from API (used_percentage is pre-calculated by Claude)
max_ctx=$(echo "$input" | jq -r '.context_window.context_window_size // 200000')
used_pct=$(echo "$input" | jq -r '.context_window.used_percentage // empty')

context_percent=""
if [ -n "$used_pct" ] && [ "$used_pct" != "null" ]; then
    context_percent=$(printf "%.0f" "$used_pct" 2>/dev/null || echo "$used_pct")
    [ "$context_percent" -gt 100 ] 2>/dev/null && context_percent=100
fi

weekly_pct=$(echo "$input" | jq -r '.rate_limits.seven_day.used_percentage // empty')
weekly_reset=$(echo "$input" | jq -r '.rate_limits.seven_day.resets_at // empty')

# the agterm limits panel reads the plan windows from here, since nothing else exposes them offline
limits=$(echo "$input" | jq -c '.rate_limits // empty')
if [ -n "$limits" ]; then
    mkdir -p "$HOME/.local/state/claude"
    printf '%s' "$limits" > "$HOME/.local/state/claude/rate-limits.json"
fi

sep=""
if [ -n "$context_percent" ]; then
    used_k=$(( max_ctx * context_percent / 100 / 1000 ))
    max_k=$(( max_ctx / 1000 ))

    if [ "$context_percent" -gt 80 ]; then
        CTX_COLOR="$FX_RED"
    elif [ "$context_percent" -gt 60 ]; then
        CTX_COLOR="$FX_ORANGE"
    elif [ "$context_percent" -gt 40 ]; then
        CTX_COLOR="$FX_YELLOW"
    elif [ "$context_percent" -gt 20 ]; then
        CTX_COLOR="$FX_CYAN"
    else
        CTX_COLOR="$FX_GREEN"
    fi

    printf "${CTX_COLOR}%dk${RESET}${GRAY}/${RESET}${FX_CYAN}%dk${RESET} ${GRAY}(${RESET}${CTX_COLOR}%d%%${RESET} ${GRAY}used)${RESET}" "$used_k" "$max_k" "$context_percent"
    sep=" ${WHITE}|${RESET} "
fi

time_left() {
    local d=$(($1 / 86400)) h=$(($1 % 86400 / 3600)) m=$(($1 % 3600 / 60))
    if [ "$d" -gt 0 ]; then
        printf "%dd%dh" "$d" "$h"
    elif [ "$h" -gt 0 ]; then
        printf "%dh%dm" "$h" "$m"
    else
        printf "%dm" "$m"
    fi
}

# used -> projected at reset, at the average rate since the window opened. The percentage comes
# rounded, so in the first 12 hours the projection would be mostly rounding error.
if [ -n "$weekly_pct" ] && [ -n "$weekly_reset" ]; then
    week=604800
    used=$(printf "%.0f" "$weekly_pct" 2>/dev/null || echo "$weekly_pct")
    left=$((weekly_reset - $(date +%s)))
    elapsed=$((week - left))
    projected=0
    [ "$left" -gt 0 ] && [ "$elapsed" -ge 43200 ] && projected=$(((used * week + elapsed / 2) / elapsed))

    printf "${sep}${GRAY}wk${RESET} "
    if [ "$left" -le 0 ]; then
        printf "${GRAY}0%%${RESET}"
    elif [ "$used" -ge 100 ]; then
        printf "${FX_RED}%d%% · reset in %s${RESET}" "$used" "$(time_left "$left")"
    elif [ "$projected" -gt 100 ]; then
        out=$((elapsed * (100 - used) / used))
        WK_COLOR="$FX_YELLOW"
        [ "$out" -lt 86400 ] && WK_COLOR="$FX_RED"
        printf "${WK_COLOR}%d%% → %d%% · out in %s${RESET}" "$used" "$projected" "$(time_left "$out")"
    elif [ "$projected" -gt 0 ]; then
        printf "${GRAY}%d%% → %d%% · %s${RESET}" "$used" "$projected" "$(time_left "$left")"
    else
        printf "${GRAY}%d%% · %s${RESET}" "$used" "$(time_left "$left")"
    fi
    sep=" ${WHITE}|${RESET} "
fi

# Usage credits, for an account without plan windows (no rate_limits in the payload):
# the same source /usage reads, cached and refreshed in the background so the line
# never waits for the network. A running promo pool (promo_credits, its own period
# bounds) replaces the monthly extra_usage pool. The pace counts working days, Mon-Fri.
CREDITS_CACHE="${XDG_STATE_HOME:-$HOME/.local/state}/claude/usage-credits.json"
CREDITS_TTL=300
has_rate_limits=$(echo "$input" | jq -r '.rate_limits != null')
cc_version=$(echo "$input" | jq -r '.version // empty')

refresh_credits() {
    local token
    if [ -r "$HOME/.claude/.credentials.json" ]; then
        token=$(jq -r '.claudeAiOauth.accessToken // empty' "$HOME/.claude/.credentials.json")
    else
        token=$(security find-generic-password -s "Claude Code-credentials" -w 2>/dev/null | jq -r '.claudeAiOauth.accessToken // empty')
    fi
    [ -n "$token" ] || return
    mkdir -p "$(dirname "$CREDITS_CACHE")"
    touch "$CREDITS_CACHE"
    printf 'Authorization: Bearer %s\n' "$token" \
        | curl -sf --max-time 5 -H @- \
            -H "anthropic-beta: oauth-2025-04-20" \
            -H "User-Agent: claude-code/$cc_version" \
            https://api.anthropic.com/api/oauth/usage \
        | jq -ce '
            def ts: sub("\\+00:00$"; "Z") | fromdateiso8601;
            ([.promo_credits // [] | .[] | select(.offer_ends_at != null and (.offer_ends_at | ts) > now)] | first) as $p
            | if $p then
                {label: "fr", used: $p.used_dollars, limit: $p.limit_dollars,
                 start: ([$p.periods[] | select((.ends_at | ts) > now)] | first.starts_at // $p.offer_starts_at | ts),
                 end: ($p.resets_at | ts)}
              else
                .extra_usage | select(.is_enabled == true)
                | (now | gmtime) as $t
                | {label: "mo", used: (.used_credits / 100), limit: (.monthly_limit / 100),
                   start: ([$t[0], $t[1], 1, 0, 0, 0, 0, 0] | mktime), end: ([$t[0], $t[1] + 1, 1, 0, 0, 0, 0, 0] | mktime)}
              end' \
        > "$CREDITS_CACHE.$$" 2>/dev/null && mv -f "$CREDITS_CACHE.$$" "$CREDITS_CACHE"
    rm -f "$CREDITS_CACHE.$$"
}

if [ "$has_rate_limits" = "false" ] && [ -n "$cc_version" ]; then
    cache_age=$(( $(date +%s) - $(stat -c %Y "$CREDITS_CACHE" 2>/dev/null || stat -f %m "$CREDITS_CACHE" 2>/dev/null || echo 0) ))
    [ "$cache_age" -ge "$CREDITS_TTL" ] && refresh_credits >/dev/null 2>&1 &
    if [ -s "$CREDITS_CACHE" ]; then
        read -r label_c used_c limit_c start_c end_c <<< "$(jq -r '"\(.label) \(.used) \(.limit) \(.start) \(.end)"' "$CREDITS_CACHE" 2>/dev/null)"
    fi
    if [ -n "${limit_c:-}" ] && [ "$limit_c" != "null" ] && [ "${limit_c%.*}" -gt 0 ]; then
        used_pct=$(( ${used_c%.*} * 100 / ${limit_c%.*} ))
        read -r wd_done wd_total <<< "$(jq -nr --argjson s "$start_c" --argjson e "$end_c" '
            [range($s; $e; 86400) | select((gmtime | strftime("%u") | tonumber) <= 5)]
            | "\([.[] | select(. < now)] | length) \(length)"')"
        wd_left=$(( wd_total - wd_done ))
        ideal_pct=$(( wd_done * 100 / (wd_total > 0 ? wd_total : 1) ))

        if [ "$used_pct" -gt 80 ]; then
            MO_COLOR="$FX_RED"
        elif [ "$used_pct" -gt 60 ]; then
            MO_COLOR="$FX_ORANGE"
        elif [ "$used_pct" -gt 40 ]; then
            MO_COLOR="$FX_YELLOW"
        elif [ "$used_pct" -gt 20 ]; then
            MO_COLOR="$FX_CYAN"
        else
            MO_COLOR="$FX_GREEN"
        fi

        printf "${sep}${GRAY}%s${RESET} ${MO_COLOR}\$%d${RESET}${GRAY}/\$%d${RESET} ${GRAY}·${RESET} ${MO_COLOR}%d%%${RESET} ${GRAY}·${RESET} ${FX_BLUE}%dwd${RESET}" \
            "$label_c" "${used_c%.*}" "${limit_c%.*}" "$used_pct" "$wd_left"
        pace_badge $(( used_pct - ideal_pct ))
        sep=" ${WHITE}|${RESET} "
    fi
fi

printf "${sep}${FX_GREEN}%s${RESET}" "$model_name"

if [ -n "$effort" ] && [ "$effort" != "null" ]; then
    case "$effort" in
        low)    EFF_COLOR="$FX_GREEN" ;;
        medium) EFF_COLOR="$FX_CYAN" ;;
        high)   EFF_COLOR="$FX_YELLOW" ;;
        xhigh)  EFF_COLOR="$FX_ORANGE" ;;
        max)    EFF_COLOR="$FX_RED" ;;
        *)      EFF_COLOR="$GRAY" ;;
    esac
    printf " ${GRAY}·${RESET} ${EFF_COLOR}%s${RESET}" "$effort"
fi

printf " ${GRAY}in${RESET} ${FX_BLUE}%s${RESET}" "$dir_name"

if [ -n "$branch" ] && [ "$branch" != "HEAD" ]; then
    printf " ${GRAY}on${RESET} ${FX_PURPLE}%s${RESET}" "$branch"

    if [ -n "$changed_files_count" ] && [ "$changed_files_count" -gt 0 ]; then
        printf " ${FX_ORANGE}~%s${RESET}" "$changed_files_count"
    fi
fi