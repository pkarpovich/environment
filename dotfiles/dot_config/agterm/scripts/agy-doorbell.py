#!/usr/bin/env python3
# agterm `on message` hook: wakes an idle agy in the receiving pane. The mailbox-chat recipe rings
# agy only from its own `say`, which reaches just the other pane of a split, so mail sent with a bare
# `agtermctl msg send` from another session would wait until agy's next prompt.
import importlib.util
import json
import os
import sys

RECIPE = os.path.expanduser("~/.local/bin/mailbox-chat.py")


def main() -> int:
    try:
        event = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return 0
    payload = event.get("payload") if isinstance(event, dict) else None
    sid = str(event.get("session") or "") if isinstance(event, dict) else ""
    pane = str(payload.get("paneID") or "") if isinstance(payload, dict) else ""
    if not sid or not pane:
        return 0

    spec = importlib.util.spec_from_file_location("mailbox_chat", os.path.realpath(RECIPE))
    chat = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(chat)

    agy = chat.Agy(sid, pane)
    if agy.registration() is None:
        return 0
    socket = os.environ.get("AGT_SOCKET", "")
    if socket:
        os.environ["AGTERM_SOCKET"] = socket
    # agterm runs hooks with its own PATH, which may not hold the Homebrew agy the doorbell calls
    os.environ["PATH"] = "/opt/homebrew/bin:" + os.environ.get("PATH", "")
    try:
        agy.doorbell()
    except chat.ChatError as e:
        sys.stderr.write(f"doorbell to agy in pane {pane} failed: {e}\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
