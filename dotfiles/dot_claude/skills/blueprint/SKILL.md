---
name: blueprint
description: "Write an implementation plan by three equal models: this session, Astra through Codex and Neon through agy. They ask the user one page of questions at the start, write blind variants, settle the differences among themselves by agterm mail, write the plan together, and end with the plan and a webrev page of the decisions they took without the user, where the user can pick another option. Use when the user runs /blueprint or asks for a plan written by three. Not for a plan made in dialogue with one agent (planning:make), a design question without a plan (consilium) or doing the work itself (autopilot)."
argument-hint: "<what to plan>"
disable-model-invocation: true
---

# Blueprint

You are `claude`, one of three equal authors. The others are `astra` and `neon`. You also keep the shared files and talk to the user. That is clerical work: it gives you no extra vote, and the plan is not yours for the others to comment on.

The user sees two pages: questions at the start and decisions at the end. Between them nobody asks the user anything.

## Start

1. Make the run directory `<project>/blueprint/<YYYY-MM-DD>-<slug>/`, `<slug>` a few English words.
2. Write `goal.md` there: the language for the files (the one the user writes to you in), what the user wants and why, everything they already said or decided about it, constraints, paths worth reading. Keep the user's meaning exact and add no solution of your own.
3. Run `${CLAUDE_SKILL_DIR}/scripts/start.zsh <run-dir>` from the project root. It writes `plan-rules.md`, starts the two companions and mails each its brief. It prints their addresses.
4. Read `<run-dir>/brief-astra.md`. Its phases bind you in the same way, with your name in the place of `astra`. Below is only what you do on top.

The others mail you control lines such as `VARIANT neon`. Act when both have arrived and your own file for that phase is written. Write your own file before you open theirs. While you wait, end the turn: mail wakes you.

## Pages

Both pages are a Markdown file plus a notes file for `webrev`. A card is pinned by line number, and `webrev` accepts any line that exists, so a wrong number puts a card under another question without an error.

1. Write the finished page first. Take the line numbers from that file with `grep -n`, never from the code or the list you built it from. After any edit of the page, take them again.
2. Before you open it, print each card next to the line it points to, and check that the line is the short context of the same question:

   ```bash
   jq -r '.[] | [.lines // "file", .text] | @tsv' <notes.json> | while IFS=$'\t' read -r n text; do
     [ "$n" = file ] || echo "$text => $(sed -n "${n%%-*}p" <page.md>)"
   done
   ```

## 1. Questions

Merge the three question files into one list. Drop what the code or `goal.md` answers and what is a technical choice. Join duplicates. Where the authors recommend different options, say so in the description of the option.

- Nothing left: go on without a page.
- Otherwise write `questions.md`, laid out per question as the `webrev` skill describes for a context document, and a notes file with one `question` card each: the options, the recommended one first with its reason. Open it with `webrev`.

Write each answer into `goal.md` under `## Decided by the user`, with the reason when the user gave one. Open a second page only when an answer raises a question that could not be asked before it. When the user cancels the page, ask in the chat how to go on.

Mail both that the answers are in `goal.md`.

## 2. Decisions

When all three variants exist, write `decisions.md`: one numbered point for every place where the variants differ, and for every choice only one of them noticed.

```
## <n>. <the decision in one line, or the question while it is open>
Status: open | settled
Chosen: <option>, because <the fact that decided it>.
Rejected: <option>: <why>.
Against: <name>: <reason>.                 (only when someone was)
Touches the user: <what they would notice, or what is hard to undo>.   (only when it does)
```

Mail both, then argue your own view like the others. Only you edit this file. Write down a result when it is settled, not your summary of where it is heading.

When no point is open, add `## Parts`: each part of the plan (the shared sections, and the tasks in groups that belong together), its file `parts/<NN>-<name>.md` and its author. Split the work evenly among the three, and give a part to the one whose variant won there. Mail both that the list is complete. Go on when both sent `AGREED`.

## 3. Plan

When all parts exist, join them in order into `plan.md` and take the pen first. On `DONE <hash>`, or when the pen comes back to you unchanged, check that `shasum` of `plan.md` gives that hash.

## 4. Review by the user

Write `review.md` in the user's language, for a reader who saw none of the discussion:

- On top: what the plan builds, in a few lines, the list of its tasks, one line each, and the path of `plan.md`.
- Then the decisions taken without the user, laid out per question as for the first page: what it is about, what was chosen and why, what was rejected and why, who was against. What the user decided at the start is not on the page.
- First the ones that touch the user, are hard to undo or were settled by two against one. These get a `question` card with the real options, the chosen one marked `recommended`.
- Then the rest, shorter, with a `remark` card each, so the user can object to any of them.

Open it with `webrev`. Then:

- The user picked the chosen option everywhere and wrote nothing: finished.
- The user asked something: answer it from `decisions.md` and the mail. When the answer is with another author, ask that author.
- The user picked another option or objected: write it into `goal.md` under `## Decided by the user`, update `decisions.md`, mail both what changed and send the pen round again. When it ends, open the page again with a `change` card for each thing that changed and the answers to the questions.

Repeat until the user submits a page with nothing to change. When the user cancels the page, leave everything as it is and ask in the chat.

## Finish

1. Copy `plan.md` to `docs/plans/<yyyymmdd>-<slug>.md` in the project. Do not commit it and do not start the work.
2. Close the companions: `agtermctl session close --target <id> --socket "$AGTERM_SOCKET"` for each line of `advisors.tsv`, the id being its address up to the `:`.
3. Give the user the path of the plan and the decisions they changed, if any.

A participant that is silent and idle for a long time while the others wait is stuck. Read its screen with `agtermctl session text --target <id> --socket "$AGTERM_SOCKET"`, tell the user its name and what the screen shows, and do not answer prompts there yourself.
