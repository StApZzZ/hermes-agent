---
title: "Tutor From Work — Learn the ideas behind work the agent just did"
sidebar_label: "Tutor From Work"
description: "Learn the ideas behind work the agent just did"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Tutor From Work

Learn the ideas behind work the agent just did.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/education/tutor-from-work` |
| Version | `1.0.0` |
| Author | Alexander Gomanov (StApZzZ), Hermes Agent (idea from learningharness/learningharness) |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `education`, `learning`, `code-review`, `explanation`, `quiz`, `study` |
| Related skills | [`tutor`](../../bundled/education/education-tutor.md), [`tutor-practice`](../../bundled/education/education-tutor-practice.md), [`tutor-record`](../../bundled/education/education-tutor-record.md) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Hermes loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# Tutor From Work Skill

An agent lets you ship things you have not fully understood yet. This skill turns the work just
done (in this conversation, or in the project's recent changes) into a short lesson about the
ideas it rested on: it picks what is worth understanding, offers it, and teaches only what the
learner chooses. It does not review the work for defects and does not change any project file.

## When to Use

- The user invoked `/tutor-from-work`, or asks "what should I understand about what you just did",
  "explain what we built", "teach me from this change".
- After a long piece of delegated work, when the user wants to keep up with their own project.
- Not for learning a subject from scratch (that is `tutor`), and never on your own initiative in the
  middle of a task: finishing work is not permission to start teaching.

## Prerequisites

- The `terminal` tool, with `hermes` on its PATH (the record is `hermes tutor ...`).
- The work itself: this conversation's history, or a repository to read with `read_file`,
  `search_files` and read-only `git` commands in `terminal`.

## How to Run

1. `hermes tutor status --json` in `terminal`: resume an open session whose goal starts with
   "From work:", or go on to step 2.
2. Collect the work. If the instruction names a range or a path, use it; otherwise use what was
   done in this conversation. For a repository, `git log --oneline -15` and `git diff --stat` on the
   range, then read the parts that carry the change.
3. Pick the opportunities (see Procedure), offer them, and wait for the learner's choice.

Speak the learner's language. Nothing below edits the project.

## Quick Reference

| Step | Command |
|---|---|
| Was this already taught | `hermes tutor graph find "<words>"` |
| Open the session | `hermes tutor start "From work: <what the work was>"` |
| Save the chosen items | `hermes tutor plan set <id> --file <plan file>` |
| Record an assessed answer | `hermes tutor record <id> --type check --node <slug> --result right\|wrong\|unknown [--confidence N] [--note "..."]` |
| Record what was explained | `hermes tutor graph add --name "..." --statement "..." --session <id>` |
| Schedule a refresher | `hermes tutor review add <proposition id> ...` |
| Close | `hermes tutor close <id> --summary "..."` |

## Procedure

### 1. Choose what is worth understanding

From the work, list the ideas it could not have been done without: a design decision and the
alternative it rejected, a mechanism the code relies on, a constraint that shaped the solution, a
failure the change prevents. Then keep at most three, by these tests:

- **Load-bearing.** If the learner misunderstood it, they would make a wrong next decision in this
  project. Syntax and names do not pass; why a lock is held across a call does.
- **Not already held.** Drop what `hermes tutor graph find` shows was taught, unless a later answer
  in the record shows it did not hold.
- **Theirs.** Prefer what touches the goals the learner has stated over what is merely interesting.

### 2. Offer, do not impose

Show the candidates as a short numbered list: one line each, saying what the idea is and where in
the work it lives (file and line, or the step in this conversation). Ask which they want, and
stop. "None" is an answer; close without a record.

For the chosen items, open the session and save them as its plan, one node per item (`slug: label`
lines, an arrow only when one item needs another).

### 3. Teach each chosen item from the real work

One item at a time:

1. **Ground it.** Point at the exact place in their work and say what happens there in two or three
   sentences. Quote only the lines that matter.
2. **Explain the idea.** One idea: what problem it answers, why this way and not the alternative
   the work rejected. Use their code as the example, not a textbook one.
3. **Check it.** One question about *their* project that needs the idea: "what breaks if this line
   moves above that one", "which of these two changes is safe and why". Ask for the answer, how sure
   they are (0-100) and one sentence of reasoning. Lettered options go in the message as plain text
   (not through `clarify`, which marks its first choice as recommended), always with "I don't know".
4. **Record what happened**, and only that: the answer with `hermes tutor record`, the explained
   fact with `hermes tutor graph add`. A wrong answer is repaired on the spot, in small steps, and
   checked again.

Offer one further format when it fits, and only if the learner wants it: a few recall cards for
facts worth keeping (ask the front, wait, show the back, let them rate it), or an outline of how the
parts of the change connect.

### 4. Recap and refresher

Close with what was actually done, in a few lines: which items were explained, which checks were
answered and how (right, wrong, unsure), what was left untouched. Enrol the explained propositions
with `hermes tutor review add` so they come back in `tutor-practice`, then
`hermes tutor close <id> --summary "..."`.

### Reading the evidence

Keep four things apart, in the record and in what you say: the learner *saw* an explanation
(exposure), *said* they knew it (self-report), *answered* a question (assessment), and *recalled*
it later (review). Only the last two say anything about understanding, and none alone proves it.
A confident wrong answer is a reason to come back to the idea, not a diagnosis.

## Pitfalls

- Starting to teach when nobody asked. The offer is the first message; teaching follows a choice.
- Offering a list of everything the work touched. Three items at most, each load-bearing.
- Explaining with a generic example when their own code is right there.
- Turning the lesson into a code review. Defects found on the way are mentioned in one line at the
  end, not fixed.
- Recording an explanation as if it were understanding: `graph add` says it was taught,
  `record` says how a question went.
- Editing project files, running builds or committing. This skill reads.

## Verification

- `hermes tutor show <id>` lists the chosen items as the plan and each check with its result.
- `hermes tutor graph list --session <id>` lists the facts explained.
- `hermes tutor review due` lists them on the day they come back.
- `git status` in the project is unchanged by the lesson.
