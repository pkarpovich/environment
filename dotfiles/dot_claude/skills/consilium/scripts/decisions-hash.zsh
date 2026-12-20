#!/bin/zsh
# usage: decisions-hash.zsh <run-dir>
# Prints a short hash of the Decisions section, so a confirmation names the exact text it covers.
set -euo pipefail
run=${1:?usage: decisions-hash.zsh <run-dir>}
sed -n '/^## Decisions/,$p' "$run/pros-cons.md" | shasum | cut -c1-8
