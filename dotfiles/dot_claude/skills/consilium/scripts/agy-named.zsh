#!/bin/zsh
# the Homebrew wrapper execs the binary as `antigravity`; mailbox-chat registers only a process named agy
wrapper=$(readlink -f "$(command -v agy)")
bin=$(sed -n 's/.*exec "\([^"]*\)".*/\1/p' "$wrapper")
AGY_CLI_DISABLE_AUTO_UPDATE=true exec -a agy "$bin" "$@"
