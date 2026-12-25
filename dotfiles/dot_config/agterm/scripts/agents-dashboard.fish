#!/opt/homebrew/bin/fish
# Jump to the "Dashboard" page row (the page in ~/.local/state/agterm-dashboard),
# opening it when it is gone; pressed on that row, go back to the previous session.
# Outside agterm (a launcher) there are no AGT_* variables: bring agterm forward and
# let agtermctl find its socket and the frontmost window.
set -l AGTERMCTL /opt/homebrew/bin/agtermctl
set -l JQ /opt/homebrew/bin/jq
set -l DIR ~/.local/state/agterm-dashboard
set -l ctl
test -n "$AGT_SOCKET"; and set -a ctl --socket $AGT_SOCKET
test -n "$AGT_WINDOW_ID"; and set -a ctl --window $AGT_WINDOW_ID
test -n "$AGT_SESSION_ID"; or /usr/bin/open -a agterm

set -l id ($AGTERMCTL tree --json $ctl | $JQ -r '[.result.tree.workspaces[].sessions[] | select(.content == "page" and .name == "Dashboard") | .id][0] // empty')

if test -n "$id"; and test "$id" = "$AGT_SESSION_ID"
    $AGTERMCTL session go --to back $ctl
    exit
end

if test -z "$id"
    set -l near active
    test -n "$AGT_SESSION_ID"; and set near $AGT_SESSION_ID
    set id ($AGTERMCTL session overlay open --html $DIR/index.html --cwd $DIR --page --js --chromeless --target $near $ctl)
    or exit 1
    $AGTERMCTL session rename Dashboard --target $id $ctl
    # top-level sessions come first in the sidebar, in every projection too
    $AGTERMCTL session move root --target $id $ctl
end

$AGTERMCTL session select --target $id $ctl
