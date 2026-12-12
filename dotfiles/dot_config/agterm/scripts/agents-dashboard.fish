#!/opt/homebrew/bin/fish
# Jump to the "agents" page row (the dashboard in ~/.local/state/agterm-dashboard),
# opening it when it is gone; pressed on that row, go back to the previous session.
set -l AGTERMCTL /opt/homebrew/bin/agtermctl
set -l JQ /opt/homebrew/bin/jq
set -l DIR ~/.local/state/agterm-dashboard
set -l ctl --socket $AGT_SOCKET --window $AGT_WINDOW_ID

set -l id ($AGTERMCTL tree --json $ctl | $JQ -r '[.result.tree.workspaces[].sessions[] | select(.content == "page" and .name == "agents") | .id][0] // empty')

if test -n "$id"; and test "$id" = "$AGT_SESSION_ID"
    $AGTERMCTL session go --to back $ctl
    exit
end

if test -z "$id"
    set id ($AGTERMCTL session overlay open --html $DIR/index.html --cwd $DIR --page --js --chromeless --target $AGT_SESSION_ID $ctl)
    or exit 1
    $AGTERMCTL session rename agents --target $id $ctl
end

$AGTERMCTL session select --target $id $ctl
