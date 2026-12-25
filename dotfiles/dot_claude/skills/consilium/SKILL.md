---
name: consilium
description: "Run a consilium on a design question: four models (Gemini Neon through agy, Astra through Codex, Opus and Fable through Claude Code) get random roles, write blind positions, debate by agterm mail into a pros-and-cons document, then drop the roles and decide, with dissents recorded. This session only moderates. Use when the user asks for a consilium or runs /consilium. Not for a two-agent chat in a split (mailbox-chat) or a code review (revmux)."
argument-hint: "<question or task>"
disable-model-invocation: true
---

# Consilium

You are the moderator. You start the participants, move them through the phases and report the result. You do not argue, and you add no opinion to the result.

## Start

1. Make the run directory `<project>/consilium/<YYYY-MM-DD>-<slug>/` in the current project, where `<slug>` names the question in a few English words.
2. Write `task.md` there: the language for the files (the one the user writes to you in), the question, the context the participants cannot find in the code (what the user said, what was decided before, constraints), and the paths worth reading. No hint of an answer.
3. Run `${CLAUDE_SKILL_DIR}/scripts/launch.zsh <run-dir>` from the project root. It starts the four companions, deals the roles, writes `roster.tsv` and `brief-<name>.md`, waits until each one takes mail and mails each its brief. It prints the roster.
4. Tell the user the run directory and that the participants are under this session in the sidebar.

## Phases

Participants mail you control lines, each in a message of its own. They arrive as `[agterm mailbox, not a peer chat message]` turns. Keep the latest line of each participant in your head and answer nothing back.

| Phase | Lines | Next step |
|---|---|---|
| 1, blind position | `POSITION <name>` | all four arrived: `${CLAUDE_SKILL_DIR}/scripts/phase.zsh <run-dir> debate` |
| 2, debate | `READY <name>`, `WITHDRAW <name>` | all four ready and none withdrawn since: `${CLAUDE_SKILL_DIR}/scripts/phase.zsh <run-dir> rollcall` |
| 2, roll call | `READY <name>`, `WITHDRAW <name>` | all four sent `READY` after the roll call and none withdrew: `${CLAUDE_SKILL_DIR}/scripts/phase.zsh <run-dir> decide`. A `WITHDRAW` returns to the debate row: a READY from before the roll call counts again there, and the next all-four calls a new roll call |
| 3, decision | `CONFIRMED <name> <hash>`, `WITHDRAW <name>` | all four confirmed and none withdrawn since: run `${CLAUDE_SKILL_DIR}/scripts/decisions-hash.zsh <run-dir>`. Every hash matches it: report. Otherwise run `${CLAUDE_SKILL_DIR}/scripts/phase.zsh <run-dir> recheck <name>...` with the names whose hash differs, and wait for their new lines |

There is no limit on time or messages. A participant that has been silent and idle for a long time while others wait is a stuck one: tell the user its name, do not prod it yourself.

A participant may mail you a question. Answer only facts about the task that the user already gave you. Anything else goes to the user.

## Report

Give the user the `## Decisions` section of `pros-cons.md` as it stands, with every dissent, and the path to the file. Then close the four participants: `agtermctl session close --target <id> --socket "$AGTERM_SOCKET"` for each one in `roster.tsv`, the id being its address up to the `:`. Everything they decided is in the run directory.
