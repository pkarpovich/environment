#!/bin/zsh
# usage: start.zsh <run-dir>
# Puts the plan format into <run-dir>/plan-rules.md, then starts astra and neon as companions of the calling
# session, for the project in the current directory, and mails each its brief. <run-dir>/goal.md must exist.
set -euo pipefail

run=${1:?usage: start.zsh <run-dir>}
run=${run:A}
here=${0:A:h}
plugin=$(jq -er '.plugins["planning@umputun-cc-thingz"][0].installPath' ~/.claude/plugins/installed_plugins.json)

[[ -f $run/goal.md ]] || { print -u2 "no $run/goal.md"; exit 1; }
template=$(sed -n '/^### plan structure/,/^## step 3/{/^## step 3/d;p;}' "$plugin/commands/make.md")
[[ $template == *'### Task 1'* ]] || { print -u2 "no plan structure in $plugin/commands/make.md"; exit 1; }

mkdir -p "$run"/{questions,variants,parts}
{
  print -r -- "$template"
  print -r -- $'\n# Rules that override the structure above\n'
  bash "$plugin/scripts/resolve-rules.sh" planning-rules.md ~/.claude/plugins/data/planning-umputun-cc-thingz
} > "$run/plan-rules.md"

"$here/../../autopilot/scripts/advisors.zsh" "$run" blueprint "$here/../templates/brief.md"
