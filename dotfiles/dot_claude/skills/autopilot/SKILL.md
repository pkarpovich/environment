---
name: autopilot
description: "Work on a task to the end while the user is away: agree a clear, reachable goal with the user, run under /goal, decide every fork without asking (with two advisor models, Codex and agy, for forks that shape the result), keep a journal of the decisions taken for the user, and finish with an agterm HTML page of the result and those decisions. Use when the user runs /autopilot or says to work on autopilot. Not for executing a large written plan (ralphex) or a one-off design question (consilium)."
argument-hint: "<task>"
disable-model-invocation: true
---

# Autopilot

The user hands you a task and leaves. You bring it to the end without them. The user decides once, at the end, whether they want what you made.

## 1. Goal

The only stage with the user present. Talk the task through until the goal has three parts:

- **Result**: what exists at the end that does not exist now.
- **Done sign**: what you will show in this chat that proves it. The `/goal` evaluator sees only the chat and never reads files or runs commands, so the sign is something you can print: tests green with the output shown, a PR opened with its link, the measured number. "The model got stronger" is not a sign; "win rate over 50% on 90 fresh starts, table shown" is.
- **Bounds**: what you must not touch, and what only the user can do.

Make the run directory `<project>/autopilot/<YYYY-MM-DD>-<slug>/`, `<slug>` a few English words. Write the agreed goal to `goal.md` there. End the turn with the exact line for the user to type, which is also their confirmation:

```
/goal <result>. Done when <done sign> is shown in this chat and the report page is open. Also done when Claude has reported a blocker that only the user can remove.
```

## 2. Start

On the first turn under the goal, run `${CLAUDE_SKILL_DIR}/scripts/advisors.zsh <run-dir>` from the project root. It starts astra (Codex) and neon (agy) as companions, mails each its brief and prints their addresses. Create `journal.md` in the run directory.

## 3. Work

The user is away. Nothing you write in the chat reaches them before the end.

- Never end a turn with a question, an offer ("shall I?") or a list of next steps. When a step is done, start the next one in the same turn.
- A long job (training, a benchmark, a slow build) runs in the background. Go on with work that does not need its result. Block on it only when nothing else is left.
- A rule of the user's that says to ask first becomes: decide and write it to the journal. Hard limits stay: no destructive or outward-facing step the user's rules reserve for them, no secrets, no security or consent prompts. A step behind such a limit is a blocker: write it down, do everything else, and stop only when nothing else is left.
- A finding outside the goal goes to the backlog (the `yotei` skill), not into the work.

### Forks

- **Small or easy to undo**: decide yourself and add a line to the journal.
- **Shapes the result** (an approach, what to build or leave out, a trade-off the user would notice): mail the question to both advisors in one message: the options, the facts, your pick. Wait for both answers, they arrive as mailbox turns. The majority of the three of you decides. Write to the journal who was against and why.
- **Changes the goal or the whole approach**: run a consilium. Read `~/.claude/skills/consilium/SKILL.md` and follow it as its moderator, with `${CLAUDE_SKILL_DIR}` there meaning `~/.claude/skills/consilium`. Its decision binds you like the user's would.

### Journal

`journal.md` is how the user follows you and checks you later. Append as you go, never at the end from memory:

```
## <HH:MM> <decision in one line>
Options: <...>. Chosen: <...>, because <...>.
Against: <advisor>: <their reason>.        (only when someone was)
```

Add a line for each deferred item and each backlog entry too.

## 4. Report

When the done sign holds, or a blocker leaves nothing else to do:

1. Write `report.html` in the run directory, one screen long where possible, in the language the user writes in. On top: what the user asked for and what they got, the done sign itself, and how to see the result (PR link, command, path). Then the decisions taken for the user, one line each with the reason and any dissent, the ones the user is most likely to reverse first. Then deferred items, backlog entries and blockers.
2. Open it: `agtermctl session overlay open --target "$AGTERM_SESSION_ID" --html <run-dir>/report.html --socket "$AGTERM_SOCKET"`.
3. Close the advisors: `agtermctl session close --target <id> --socket "$AGTERM_SOCKET"` for each advisor in `advisors.tsv`, the id being its address up to the `:`.
4. Show the done sign in the chat and say the report is open.
