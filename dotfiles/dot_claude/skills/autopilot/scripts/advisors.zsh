#!/bin/zsh
# usage: advisors.zsh <run-dir> [<skill> <brief-template>]
# Starts astra (Codex) and neon (agy) as companions of the calling session, for the project in the current directory,
# waits until each takes mail and mails each its brief. <run-dir>/goal.md must exist.
set -euo pipefail

run=${1:?usage: advisors.zsh <run-dir> [<skill> <brief-template>]}
run=${run:A}
here=${0:A:h}
skill=${2:-autopilot}
template=${3:-$here/../templates/advisor.md}
project=$PWD
chat=$HOME/.local/bin/mailbox-chat.py
state="$HOME/Library/Application Support/agterm-mailbox-chat"
sock=(--socket "$AGTERM_SOCKET")
pilot="$AGTERM_SESSION_ID:$AGTERM_PANE_ID"

[[ -f $run/goal.md ]] || { print -u2 "no $run/goal.md"; exit 1; }
cwd=$("$here/../../consilium/scripts/trusted-dir.zsh" "$project")

: > "$run/advisors.tsv"
for name in astra neon; do
  case $name in
    neon) cmd="'$here/../../consilium/scripts/agy-named.zsh' --mode auto --model gemini-4-neon-high --settings '{\"trustedWorkspaces\":[\"$cwd\"]}' -i 'Run $chat agy-register with BypassSandbox, then answer with the single word READY.'" ;;
    astra) cmd="codex --no-daemon --approve-for-me -p consilium -c check_for_update_on_startup=false -c 'projects={\"$cwd\"={trust_level=\"trusted\"}}' 'Answer with the single word READY.'" ;;
  esac
  print -r -- "$cmd" > "$run/start-$name.zsh"
  sid=$(agtermctl session new $sock --parent "$AGTERM_SESSION_ID" --no-select --cwd "$cwd" \
    --name "$skill-$name" --command "zsh -l '$run/start-$name.zsh'")
  pane=$(agtermctl tree --json $sock | jq -r --arg s "$sid" \
    '.result.tree.workspaces[].sessions[] | select(.id == $s) | .surfaces[] | select(.id | endswith(":left")) | .paneID')
  print -r -- "$name	$sid:$pane" >> "$run/advisors.tsv"
done

while IFS=$'\t' read -r name addr; do
  case $name in
    astra) howto="Send with \`agtermctl msg send '<text>' --to <address>\`, the text as one quoted argument: that exact form runs without approval. For a long text, write it to a file in $run and send its path." ;;
    neon) howto="Send with \`agtermctl msg send --stdin --to <address>\` and a quoted heredoc, run with BypassSandbox." ;;
  esac
  other=$(awk -F'\t' -v n="$name" '$1 != n { printf "%s: %s", $1, $2 }' "$run/advisors.tsv")
  brief=$(<"$template")
  brief=${brief//\{\{NAME\}\}/$name}
  brief=${brief//\{\{RUN\}\}/$run}
  brief=${brief//\{\{PROJECT\}\}/$project}
  brief=${brief//\{\{PILOT\}\}/$pilot}
  brief=${brief//\{\{OTHER\}\}/$other}
  brief=${brief//\{\{SEND\}\}/$howto}
  print -r -- "$brief" > "$run/brief-$name.md"
done < "$run/advisors.tsv"

# an advisor takes mail only once its receiver registered after the READY prompt
while IFS=$'\t' read -r name addr; do
  pane=${addr#*:}
  case $name in
    astra) file="$state/codex-$pane.json" ;;
    neon) file="$state/agy-$pane.json" ;;
  esac
  for _ in {1..90}; do [[ -e $file ]] && break; sleep 2; done
  [[ -e $file ]] || { print -u2 "$name did not register its mailbox in 180 s; see its session"; exit 1; }
done < "$run/advisors.tsv"

while IFS=$'\t' read -r name addr; do
  agtermctl msg send $sock --to "$addr" "${(C)skill}: read $run/brief-$name.md and follow it." >/dev/null
done < "$run/advisors.tsv"
cat "$run/advisors.tsv"
