#!/opt/homebrew/bin/fish
# Rebuild this window's sidebar projections (agterm >= 0.49.0) and session flags. The
# sidebar panel switches between the projections. hooks.conf runs this on status and
# session.selected.
#
#   needs-you   sessions waiting for you, by the rule of the dashboard page
#               (agents-dashboard.fish): blocked, completed, or idle after a message
#               the judge marked as a request less than a week ago; plus those working,
#               finished or opened within HOURS
#   forgotten   sessions holding a request you never came back to (forgotten.js)
#   work        sessions attached from another machine; absent while there are none
#   flag        the part of needs-you that waits for you, without the merely recent ones.
#               The script owns the flags: one set by hand goes away on the next run
#
# The Dashboard page is in every list. A companion belongs to its parent's work, so
# needs-you has it only when you opened it or when it asks you, not the parent. statusSince does not survive an agterm
# restart, so ages come from the dashboard's finished.js and verdicts.js.
set -l AGTERMCTL /opt/homebrew/bin/agtermctl
set -l JQ /opt/homebrew/bin/jq
set -l DIR ~/.local/state/agterm-dashboard
set -l HOURS 12
set -l DAYS 7

set -l ctl
test -n "$AGT_SOCKET"; and set -a ctl --socket $AGT_SOCKET
test -n "$AGT_WINDOW_ID"; and set -a ctl --window $AGT_WINDOW_ID

set -l tree ($AGTERMCTL tree --json $ctl | string collect)
or exit 1
set -l verdicts (string replace -rf '^V\((.*)\);$' '$1' <$DIR/verdicts.js | $JQ -cs 'map({(.agterm): {ts, p, direct}}) | add // {}')
set -l finishes (string replace -rf '^F\((\{.*\})$' '$1' <$DIR/finished.js | $JQ -cs 'map({(.session): .ts}) | add // {}')
set -l forgotten (string replace -rf '^FG\((.*)\);$' '$1' <$DIR/forgotten.js | $JQ -cs '[.[].items[].session]')

for line in (printf '%s' $tree | $JQ -r --argjson v "$verdicts" --argjson f "$finishes" --argjson fg "$forgotten" \
        --argjson hours $HOURS --argjson days $DAYS '
    (now - $hours * 3600) as $cut | (now - $days * 86400) as $week
    | [.result.tree.workspaces[].sessions[]] as $all
    | [$all[] | select(.content == "page" and .name == "Dashboard") | .id] as $page
    | [$all[] | select(.content != "page")] as $s
    | [$s[] | (.status // "idle") as $st
        | (($v[.id].p // 0) >= 0.5 and $v[.id].ts >= $week) as $asks
        | select(if .parent then $st != "active" and $asks and $v[.id].direct
            else $st == "blocked" or $st == "completed" or ($st == "idle" and $asks) end)
        | .id] as $waiting
    # in the flagged view, unflagging the selected session would move the selection
    | (.result.tree.sidebarMode == "flagged") as $flaggedView
    | ($all[]
        | (.id as $i | $waiting | index($i) != null) as $want
        | select($want != (.flagged // false) and ($want or (($flaggedView and .active) | not)))
        | "flag \(if $want then "on" else "off" end) \(.id)"),
    ({
        "needs-you": [$s[]
            | select(.active or (.lastSelectedAt // 0) >= $cut or (.id as $i | $waiting | index($i)) or (.parent == null and (
                .status == "active"
                or ([$v[.id].ts, $f[.id]] | map(. // 0) | max) >= $cut)))
            | .id],
        "forgotten": [$s[] | select(.id as $i | $fg | index($i)) | .id],
        "work": [$s[] | select(.remoteHost != null) | .id]
      }
    | to_entries[] | select(.key != "work" or (.value | length) > 0)
    | [.key] + $page + .value | join(" "))')
    set -l parts (string split ' ' -- $line)
    if test $parts[1] = flag
        $AGTERMCTL session flag $parts[2] --target $parts[3] $ctl >/dev/null
        continue
    end
    $AGTERMCTL sidebar projection set $parts[1] $parts[2..] $ctl >/dev/null
end

if printf '%s' $tree | $JQ -e '(.result.tree.projections // [] | any(.name == "work")) and ([.result.tree.workspaces[].sessions[] | select(.remoteHost != null)] | length == 0)' >/dev/null
    $AGTERMCTL sidebar projection delete work $ctl >/dev/null
end
