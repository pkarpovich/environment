#!/bin/zsh
# usage: phase.zsh <run-dir> debate|rollcall|decide
#        phase.zsh <run-dir> recheck <name>...
# Mails the phase message to all four participants, or the recheck message to the named ones.
set -euo pipefail

usage='usage: phase.zsh <run-dir> debate|rollcall|decide|recheck [<name>...]'
run=${1:?$usage}
run=${run:A}
phase=${2:?$usage}
here=${0:A:h}
[[ $phase == (debate|rollcall|decide|recheck) ]] || { print -u2 "unknown phase $phase"; exit 1; }
[[ $phase != recheck || $# -gt 2 ]] || { print -u2 "recheck needs at least one name"; exit 1; }

text=$(<"$here/../templates/$phase.md")
text=${text//\{\{RUN\}\}/$run}
text=${text//\{\{HASH\}\}/$here/decisions-hash.zsh $run}
text=${text//\{\{DRAFTER\}\}/$(sort -R "$run/roster.tsv" | head -1 | cut -f1)}

to=()
while IFS=$'\t' read -r name role addr; do
  if [[ $phase != recheck || ${@[(Ie)$name]} -gt 2 ]]; then to+=(--to "$addr"); fi
done < "$run/roster.tsv"
(( ${#to[@]} )) || { print -u2 "no participant matches"; exit 1; }
print -r -- "$text" | agtermctl msg send --socket "$AGTERM_SOCKET" --stdin $to >/dev/null
print "sent $phase to $(( ${#to[@]} / 2 )) participants"
