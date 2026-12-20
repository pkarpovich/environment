#!/usr/bin/env fish
# Feeds the sidebar panel: writes data.js next to limits.html and opens the panel once.

set -l src (path dirname (path resolve (status filename)))
set -l state ~/.local/state/agterm-panel
mkdir -p $state
cp -f $src/limits.html $state/limits.html

function codex_limits
    for f in (command ls -t ~/.codex/sessions/*/*/*/rollout-*.jsonl 2>/dev/null | head -5)
        set -l line (grep -h '"rate_limits"' $f | tail -1)
        if test -n "$line"
            echo $line | jq -c '.payload.rate_limits | [
                {label: "5h", used: .primary.used_percent, resets: .primary.resets_at},
                {label: "7d", used: .secondary.used_percent, resets: .secondary.resets_at}]'
            return
        end
    end
    echo null
end

function claude_limits
    jq -c '[(.five_hour | select(.) | {label: "5h", used: .used_percentage, resets: .resets_at}),
            (.seven_day | select(.) | {label: "7d", used: .used_percentage, resets: .resets_at})]' \
        ~/.local/state/claude/rate-limits.json 2>/dev/null; or echo null
end

function gemini_limits
    agy usage --json 2>/dev/null | jq -c '[.command.data.groups[] | select(.name == "Gemini Models") | .buckets[]
        | {label: (if .id == "gemini-5h" then "5h" else "7d" end),
           used: ((1 - .remaining_fraction) * 100),
           resets: (.reset_time | if . then fromdateiso8601 else null end)}] | sort_by(.label)'; or echo null
end

set -l tick 0
set -l claude null
set -l codex null
set -l gemini null
set -l opened 0
while true
    if test (math $tick % 4) -eq 0
        set claude (claude_limits)
        set codex (codex_limits)
    end
    if test (math $tick % 20) -eq 0
        set -l g (gemini_limits)
        test -n "$g"; and set gemini $g
    end
    printf 'window.PANEL = {"updated": %s, "limits": {"Claude": %s, "Codex": %s, "Gemini": %s}};\n' \
        (date +%s) $claude $codex $gemini >$state/data.js.tmp
    mv -f $state/data.js.tmp $state/data.js
    if test $opened -eq 0
        agtermctl sidebar panel open --html $state/limits.html --cwd $state --js --all-windows --height 165 >/dev/null
        and set opened 1
    end
    set tick (math $tick + 1)
    sleep 15
end
