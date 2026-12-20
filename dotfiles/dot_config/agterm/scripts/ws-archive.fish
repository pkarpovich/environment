#!/opt/homebrew/bin/fish
# Keep the sidebar to what is in use: a top-level session that nobody selected for
# a week moves, with its companions, into a collapsed "archive" workspace, and goes
# back to the workspace it came from as soon as it is selected again.
#
#   sweep [--dry-run]  archive stale sessions (hooks.conf: app.launched)
#   selected           event JSON on stdin (hooks.conf: session.selected); returns the
#                      selected session and runs a sweep when the last one is a day old
#   restore            return every archived session
#
# A session is stale only when it and every companion are idle, unflagged, not
# selected, and lastSelectedAt (absent = never) is older than the cutoff. Page rows
# and the top-level sessions are left where they are. A session put into archive by
# hand has no record, so selecting it does not move it.
set -l AGTERMCTL /opt/homebrew/bin/agtermctl
set -l JQ /opt/homebrew/bin/jq
set -l STATE ~/.local/state/agterm
set -l DB $STATE/archive.json
set -l STAMP $STATE/archive.swept
set -l LOCK $STATE/archive.lock
set -l ARCHIVE archive
set -l DAYS 7

set -l ctl
test -n "$AGT_SOCKET"; and set -a ctl --socket $AGT_SOCKET
test -n "$AGT_WINDOW_ID"; and set -a ctl --window $AGT_WINDOW_ID

mkdir -p $STATE
test -f $DB; or echo '{}' >$DB

# hooks on different kinds run side by side; both rewrite the records
for i in (seq 50)
    mkdir $LOCK 2>/dev/null; and break
    sleep 0.1
end
function release --on-event fish_exit --inherit-variable LOCK
    rmdir $LOCK 2>/dev/null
end

function save --inherit-variable DB --inherit-variable JQ
    $JQ -c $argv $DB >$DB.tmp; and mv $DB.tmp $DB
end

set -l tree ($AGTERMCTL tree --json $ctl | string collect)
or exit 1
set -l arch (printf '%s' $tree | $JQ -r --arg n $ARCHIVE '[.result.tree.workspaces[] | select(.name == $n) | .id][0] // empty')

function sweep --inherit-variable AGTERMCTL --inherit-variable JQ --inherit-variable ARCHIVE --inherit-variable DAYS --inherit-variable STAMP --inherit-variable ctl --argument-names tree arch dry
    set -l cut (math (date +%s) - $DAYS \* 86400)
    set -l stale (printf '%s' $tree | $JQ -c --arg arch "$arch" --argjson cut $cut '
        .result.tree.workspaces[] | select(.id != $arch and (.root | not)) as $w
        | .sessions as $ss
        | $ss[] | select(.parent == null and .content != "page") as $p
        | ([$p] + [$ss[] | select(.parent == $p.id)]) as $g
        | select(all($g[]; .status == null and (.flagged | not) and (.active | not) and ((.lastSelectedAt // 0) < $cut)))
        | {id: $p.id, name: $p.name, ws: $w.id, wsName: $w.name}')
    if test "$dry" = --dry-run
        printf '%s\n' $stale | $JQ -r '"\(.wsName)\t\(.name)"'
        return
    end
    touch $STAMP
    # a session dragged out of archive or closed by hand leaves a stale record
    save --argjson kept (printf '%s' $tree | $JQ -c --arg arch "$arch" '[.result.tree.workspaces[] | select(.id == $arch) | .sessions[].id]') \
        'with_entries(select(.key as $k | $kept | index($k)))'
    test (count $stale) -gt 0; or return 0
    if test -z "$arch"
        set arch ($AGTERMCTL workspace new $ARCHIVE --collapsed $ctl)
        or return 1
    end
    set -l targets
    for s in $stale
        set -a targets --target (printf '%s' $s | $JQ -r .id)
    end
    $AGTERMCTL session move $arch $targets $ctl >/dev/null
    or return 1
    $AGTERMCTL workspace collapse --target $arch $ctl >/dev/null
    save --argjson new (printf '%s\n' $stale | $JQ -sc --argjson at (date +%s) 'map({key: .id, value: {ws, wsName, at: $at}}) | from_entries') '. + $new'
end

# send a top-level session back where it was archived from, or to the top level
# when that workspace is gone
function unarchive --inherit-variable AGTERMCTL --inherit-variable JQ --inherit-variable DB --inherit-variable ctl --argument-names tree id
    set -l ws ($JQ -r --arg id $id '.[$id].ws // empty' $DB)
    test -n "$ws"; or return
    printf '%s' $tree | $JQ -e --arg ws $ws 'any(.result.tree.workspaces[]; .id == $ws)' >/dev/null
    or set ws root
    $AGTERMCTL session move $ws --target $id $ctl >/dev/null
    and save --arg id $id 'del(.[$id])'
end

switch "$argv[1]"
    case sweep
        sweep "$tree" "$arch" "$argv[2]"
    case selected
        set -l sid ($JQ -r '.session // empty')
        if test -n "$sid"; and test -n "$arch"
            set -l top (printf '%s' $tree | $JQ -r --arg arch $arch --arg sid $sid '
                .result.tree.workspaces[] | select(.id == $arch) | .sessions[] | select(.id == $sid) | .parent // .id')
            test -n "$top"; and unarchive "$tree" $top
        end
        if not test -f $STAMP; or test (math (date +%s) - (stat -f %m $STAMP)) -gt 86400
            sweep ($AGTERMCTL tree --json $ctl | string collect) "$arch"
        end
    case restore
        for id in ($JQ -r 'keys[]' $DB)
            unarchive "$tree" $id
        end
    case '*'
        echo "usage: ws-archive.fish sweep [--dry-run] | selected | restore" >&2
        exit 2
end
