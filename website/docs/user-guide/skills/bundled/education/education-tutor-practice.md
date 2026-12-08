---
title: "Tutor Practice — Drill recall of taught ideas with graded problems"
sidebar_label: "Tutor Practice"
description: "Drill recall of taught ideas with graded problems"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Tutor Practice

Drill recall of taught ideas with graded problems.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/education/tutor-practice` |
| Version | `1.0.0` |
| Author | Alexander Gomanov (StApZzZ), Hermes Agent (method inspired by amosblomqvist/learnharness) |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `education`, `practice`, `recall`, `spaced-repetition`, `study`, `quiz` |
| Related skills | [`tutor`](../../bundled/education/education-tutor.md), [`tutor-record`](../../bundled/education/education-tutor-record.md), [`tutor-from-work`](../../bundled/education/education-tutor-from-work.md) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Hermes loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# Tutor Practice Skill

Practice mode. Understanding an idea and having it come to mind when a situation calls for it are
two different states; this skill trains the second. You pose problems where the learner has to
notice which idea applies, recall it, use it and check the result, without the idea being named.
It does not teach new material (that is `tutor`) and it is not an exam.

## When to Use

- The user invoked `/tutor-practice`, or asks to practise, drill, revise or be quizzed on something
  they have studied.
- `hermes tutor status` shows propositions due for review.
- Not when the material is new to the learner: practice has nothing to retrieve. Offer `tutor`.

## Prerequisites

- The `terminal` tool, with `hermes` on its PATH.
- Material to draw on: propositions in the record (`hermes tutor graph list`), or a subject the
  learner names and already knows.

## How to Run

1. Before any words to the learner, `hermes tutor status --json` in `terminal`. Resume an open
   practice session, or open one: `hermes tutor start --kind practice "<what to practise>"`. A
   session that is not in the record cannot be scored or resumed.
2. Choose targets: `hermes tutor review due --json` first (what is due today), then
   `hermes tutor graph find "<topic>"`. For a chain of reasoning, `hermes tutor graph chains <id>`
   shows what a proposition is built from and leads to.
3. Pose the first problem at once. No interview, no warm-up talk.

Speak the learner's language.

## Quick Reference

| Step | Command |
|---|---|
| Due today | `hermes tutor review due --json` |
| Put taught facts into review | `hermes tutor review add <proposition id> ...` |
| After a recall | `hermes tutor review rate <proposition id> again\|hard\|good\|easy` |
| Record a concluded problem | `hermes tutor problem <id> --mode recall\|discrimination\|composition --outcome solved\|hinted\|moved_on\|surrendered [--target <proposition id>] [--rung 0-5] [--miss cue\|discrimination\|execution\|careless\|structural] [--retest]` |
| Session so far | `hermes tutor show <id>` |
| Close | `hermes tutor close <id> --summary "..."` |

## Procedure

### Three kinds of problem, easiest first

| Mode | What it trains | Shape |
|---|---|---|
| `recall` | The idea comes to mind from a weak cue | One or two decisions; the situation hints, never names |
| `discrimination` | Telling the idea from its near twin | Two look-alike situations where different ideas apply |
| `composition` | Carrying a whole chain under load | Several ideas in sequence, none announced |

Use the cheapest mode a target has not yet been shown in. Useful ways to build a problem from a
known fact: run it backwards (give the result, ask for the cause), set it beside its twin, or
remove one premise and ask what still holds.

### Posing

- Before posing, write out your full solution privately and solve the problem as the learner would.
  If there is a shortcut that avoids the target idea, the problem trains nothing: change it.
- Never name the idea the problem is about, and never pose the same surface twice.
- Mix targets. Do not run a block of problems on one idea: the learner then knows what to reach
  for, and retrieval is no longer practised.
- One problem is open at a time. Pose it and stop.
- Aim for about five in six retrievals succeeding. After a clean solve, go one notch harder; after
  a solve with hints, hold; after a miss, go one notch easier. Two missed problems on one target:
  switch target and come back later.

### Hints: one rung per request

Clarifying the problem statement is always free. A hint is given only when asked for, one rung at a
time, aimed at the first thing the learner has not yet done:

| Rung | The hint |
|---|---|
| 0 | Point their attention at the part of the situation that matters |
| 1 | Describe the pattern in other words |
| 2 | Name the family of ideas the answer is in |
| 3 | Name the idea |
| 4 | Outline the move |
| 5 | Work one step |

The deepest rung used is a reading of difficulty: 0-1 was about right, 3 or more was too hard.

### Answers

- When the learner claims an answer, read off the moves they made. Right: say so in one line and
  name the move that carried it. Wrong: say so plainly and point at the first place it broke,
  without supplying the correction. They try again or ask for a hint.
- Conclude a problem only when it is solved or the learner asks to move on or give up. Then show
  your full solution and record it with `hermes tutor problem`.
- Classify a miss: `cue` (the idea never came to mind), `discrimination` (the twin came instead),
  `execution` (right idea, wrong carrying out), `careless` (a slip), `structural` (a wrong model:
  this one needs `tutor`, not more drilling).
- After each problem, for each proposition it exercised: `hermes tutor review rate` (`again` for a
  miss or a surrender, `hard` when hints from rung 3 up were needed, `good` for a solve, `easy` for
  an instant one). Enrol unseen targets first with `hermes tutor review add`.
- After concluding, stop. The pause belongs to the learner; pose the next problem when they say so.

### Shape of a session

Open with one to three easy recalls. Then the mixed body. Before closing, pose again, on a fresh
surface, everything that was missed, surrendered or needed rung 3 and deeper (record those with
`--retest` so the count of retests owed is visible). Close with `hermes tutor close` and one
paragraph: what came easily, what did not, what is due when.

## Pitfalls

- Teaching inside practice. A structural miss is noted and handed to `tutor`; everything else is
  left for the learner to retrieve.
- Naming the target in the problem ("using the chain rule, ..."): retrieval is then already done.
- Hinting unasked, or skipping rungs.
- Correcting a wrong answer instead of locating the break.
- Posing the next problem without being asked.
- Rating reviews by impression instead of by what happened in the problem.

## Verification

- `hermes tutor show <id>` lists each problem with its mode, outcome, hint rung and miss class.
- `hermes tutor review due` no longer lists the propositions rated today.
