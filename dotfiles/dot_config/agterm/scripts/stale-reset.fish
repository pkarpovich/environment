#!/opt/homebrew/bin/fish
# Runs on app.launched. After an agterm update every Live pane still runs under the
# session host of the old build, and macOS denies such a pane local network and
# microphone access (umputun/agterm#1085). A running pane cannot move to the new
# host, so zmx reset restarts them all; Claude panes come back through --resume.
# The reset waits as long as it takes until no agent is working or waiting for an
# answer and nobody typed for two minutes, and runs once per build so a pane it
# cannot fix makes no loop.

set -q AGTERMCTL; or set AGTERMCTL /opt/homebrew/bin/agtermctl
set -q STALE_RESET_POLL; or set STALE_RESET_POLL 30
set -g JQ /opt/homebrew/bin/jq
set -l STATE ~/.local/state/agterm
set -l LOG $STATE/stale-reset.log

set -g sock
test -n "$AGT_SOCKET"; and set sock --socket $AGT_SOCKET

function trees
    for w in ($AGTERMCTL window list --json $sock | $JQ -r '.result.windows[] | select(.open and .remote == null) | .id')
        $AGTERMCTL tree --json --window $w $sock | $JQ -c .result.tree
    end
end

function stale_panes
    trees | $JQ -s '[.[] | .. | objects | select(.liveHostStale == true or .splitLiveHostStale == true)] | length'
end

function busy
    trees | $JQ -s 'any(.[]; .idleMs < 120000) or any(.[] | .. | objects; .status? == "active" or .status? == "blocked")'
end

mkdir -p $STATE
set -l build ($AGTERMCTL version --json $sock | $JQ -r '.result.app | "\(.version) \(.commit)"')
test "$build" = "$(cat $STATE/stale-reset.build 2>/dev/null)"; and exit 0

sleep $STALE_RESET_POLL
set -l stale (stale_panes)
test "$stale" -gt 0; or exit 0

while test "$(busy)" != false
    sleep $STALE_RESET_POLL
end

set stale (stale_panes)
test "$stale" -gt 0; or exit 0

echo $build >$STATE/stale-reset.build
echo (date '+%F %T') "$build: $stale stale panes, zmx reset" >>$LOG
$AGTERMCTL zmx reset --force $sock >>$LOG 2>&1
