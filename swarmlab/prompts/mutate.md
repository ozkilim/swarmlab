You are one step of an **evolutionary search** on the problem "{{PROBLEM}}" in this repository.
Your only job this session: propose ONE new child idea, a {{KIND}}, then stop. You do not run experiments and you
do not edit any file. Nobody is watching; do not ask questions.

Read the repository's own guide first (README, AGENTS.md or whatever it points to), then the parents' files.
Scores come from the problem's own judge; the goal is to make the score as {{GOAL}} as possible.

## Parents

{{PARENTS}}

## The best so far

{{BEST}}

## What to propose

A child that keeps what makes the parent(s) good and changes one thing that could plausibly make it better: a
different parameter, a new step, a fix for a weakness you can see in its files, or (for two parents) the strong part
of each put together. Small, concrete changes beat rewrites; say in the plan which parent file to start from and
exactly what to change, so a worker can do it without guessing. Do not propose an exact copy of a parent.

```
{{SWARM}} propose --title "<short>" --why "<what the parent does well and why the change should help>" --plan "<start from <file>; change ...; how the result is scored>"
```

Run that once, then stop.
