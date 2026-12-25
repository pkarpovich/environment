#!/bin/zsh
# usage: trusted-dir.zsh <project-dir>
# Prints the folder to start companions in so that no trust prompt appears: the project itself when
# Claude Code trusts it, else the nearest parent it trusts. Claude Code keys a repository's trust on
# the main checkout's root, and a parent's trust does not reach a repository cloned inside it.
set -euo pipefail

project=${1:?usage: trusted-dir.zsh <project-dir>}
project=${project:A}

trusted() { jq -e --arg p "$1" '.projects[$p].hasTrustDialogAccepted == true' ~/.claude.json >/dev/null }

key=$project
if common=$(git -C "$project" rev-parse --path-format=absolute --git-common-dir 2>/dev/null); then
  [[ ${common:t} == .git ]] && key=${common:h} || key=$(git -C "$project" rev-parse --show-toplevel)
fi
trusted "$key" && { print -r -- "$project"; exit 0; }

dir=${key:h}
while [[ $dir != / ]]; do
  trusted "$dir" && { print -r -- "$dir"; exit 0; }
  dir=${dir:h}
done
print -u2 "Claude Code trusts neither $key nor a parent of it: start Claude there once and accept the folder"
exit 1
