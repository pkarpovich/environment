#!/bin/zsh
# usage: launch.zsh <run-dir>
# Starts the four participants as companions of the calling session, in the current directory,
# deals the roles at random and mails each one its brief. <run-dir>/task.md must exist.
set -euo pipefail

run=${1:?usage: launch.zsh <run-dir>}
run=${run:A}
here=${0:A:h}
cwd=$PWD
chat=$HOME/.local/bin/mailbox-chat.py
state="$HOME/Library/Application Support/agterm-mailbox-chat"
sock=(--socket "$AGTERM_SOCKET")
moderator="$AGTERM_SESSION_ID:$AGTERM_PANE_ID"

[[ -f $run/task.md ]] || { print -u2 "no $run/task.md"; exit 1; }
trusted=$(jq -r --arg p "$cwd" '.projects[$p].hasTrustDialogAccepted // false' ~/.claude.json)
[[ $trusted == true ]] || { print -u2 "Claude Code does not trust $cwd yet: start Claude there once and accept the folder"; exit 1; }
awk -v h="[projects.\"$cwd\"]" '$0 == h { f = 1; next } /^\[/ { f = 0 } f && /^trust_level *= *"trusted"/ { ok = 1 } END { exit !ok }' ~/.codex/config.toml ~/.codex/consilium.config.toml ||
  { print -u2 "Codex does not trust $cwd yet: run codex -p consilium there once and trust the folder"; exit 1; }

names=(neon astra opus fable)
roles=("${(@f)$(sort -R "$here/../templates/roles.txt")}")

mkdir -p "$run/positions"
{
  print "# Pros and cons\n"
  for i in {1..4}; do print "## ${names[i]} (${roles[i]%%:*})\n"; done
} > "$run/pros-cons.md"

for i in {1..4}; do
  name=${names[i]}
  case $name in
    neon) cmd="'$here/agy-named.zsh' --mode auto --model gemini-4-neon-high --settings '{\"trustedWorkspaces\":[\"$cwd\"]}' -i 'Run $chat agy-register with BypassSandbox, then answer with the single word READY.'" ;;
    astra) cmd="codex --no-daemon --approve-for-me -p consilium 'Answer with the single word READY.'" ;;
    opus) cmd="claude --permission-mode auto --model opus --effort high" ;;
    fable) cmd="claude --permission-mode auto --model fable --effort high" ;;
  esac
  print -r -- "$cmd" > "$run/start-$name.zsh"
  sid=$(agtermctl session new $sock --parent "$AGTERM_SESSION_ID" --no-select --cwd "$cwd" \
    --name "consilium-$name" --command "zsh -l '$run/start-$name.zsh'")
  pane=$(agtermctl tree --json $sock | jq -r --arg s "$sid" \
    '.result.tree.workspaces[].sessions[] | select(.id == $s) | .surfaces[] | select(.id | endswith(":left")) | .paneID')
  print -r -- "$name	${roles[i]%%:*}	$sid:$pane" >> "$run/roster.tsv"
done

roster=$(awk -F'\t' '{printf "- %s as %s: %s\n", $1, $2, $3}' "$run/roster.tsv")
while IFS=$'\t' read -r name role addr; do
  line=$(grep "^$role:" "$here/../templates/roles.txt")
  case $name in
    astra) howto="Send with \`agtermctl msg send '<text>' --to <address> --to <address>\`, the text as one quoted argument: that exact form runs without approval. For a long text, write it to a file in $run and send its path." ;;
    neon) howto="Send with \`agtermctl msg send --stdin --to <address> --to <address>\` and a quoted heredoc, run with BypassSandbox." ;;
    *) howto="Send with \`agtermctl msg send --stdin --to <address> --to <address>\` and a quoted heredoc." ;;
  esac
  brief=$(<"$here/../templates/brief.md")
  brief=${brief//\{\{NAME\}\}/$name}
  brief=${brief//\{\{ROLE\}\}/$role}
  brief=${brief//\{\{ROLE_TEXT\}\}/${line#*: }}
  brief=${brief//\{\{RUN\}\}/$run}
  brief=${brief//\{\{ROSTER\}\}/$roster}
  brief=${brief//\{\{MODERATOR\}\}/$moderator}
  brief=${brief//\{\{SEND\}\}/$howto}
  print -r -- "$brief" > "$run/brief-$name.md"
done < "$run/roster.tsv"

# a participant takes mail only once its receiver registered: the Claude hook's waiter, Codex and agy
# after their READY prompt
while IFS=$'\t' read -r name role addr; do
  pane=${addr#*:}
  case $name in
    astra) file="$state/codex-$pane.json" ;;
    neon) file="$state/agy-$pane.json" ;;
    *) file="$state/claude-$pane.waiter" ;;
  esac
  for _ in {1..90}; do [[ -e $file ]] && break; sleep 2; done
  [[ -e $file ]] || { print -u2 "$name did not register its mailbox in 180 s; see its session"; exit 1; }
done < "$run/roster.tsv"

while IFS=$'\t' read -r name role addr; do
  agtermctl msg send $sock --to "$addr" "Consilium: read $run/brief-$name.md and follow it." >/dev/null
done < "$run/roster.tsv"
cat "$run/roster.tsv"
