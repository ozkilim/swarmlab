---
name: swarm-problem
description: Turn any problem into a git repository that the swarmlab harness (github.com/ozkilim/swarmlab) can attack with a parallel swarm of agents — research problems with a yes/no answer (a cipher, a counterexample, a proof search) or optimisation problems with a score (an NP-hard instance, a heuristic, a benchmark). Use this whenever the user wants to point the swarm at a new problem, "wire X into swarmlab", "set up a problem repo", "make this swarmable", write a swarm.toml, a judge or a scorer, check a problem with `swarm doctor`, or asks how to get Ramsey / TSP / knapsack / any NP-hard or open problem running in the swarm — even if they do not say "skill" or "swarmlab" by name.
---

# Setting up a problem for swarmlab

swarmlab runs many headless agent sessions on one problem. The problem is a git repository with a `swarm.toml` at its
root; that file is the whole interface. Your job is to produce that repository so the swarm can work on it for days
without a human, and so that **nothing an agent claims is believed until the problem's own judge has checked it**.
Read this whole file once; open `references/manifest.md` when you write `swarm.toml` and
`references/judges.md` when you write the judge or scorer.

## 0. Find the harness

```bash
python3 -m swarmlab --help >/dev/null 2>&1 || ls ~/swarmlab/swarmlab/cli.py
```
If neither works: `git clone https://github.com/ozkilim/swarmlab ~/swarmlab`. Run it as `PYTHONPATH=~/swarmlab python3 -m swarmlab ...`
(or `pip install -e ~/swarmlab`, which gives a `swarm` command). Below, `swarm` means whichever works.

## 1. Understand the problem well enough to judge it

Before any file, settle with the user (ask only what you cannot work out):

* **What counts as success?** A single right answer (research mode) or "better is better" (optimisation mode)?
  - research: a verdict per idea — `solved`, `dead`, `untestable`, `duplicate` (add problem-specific ones if useful).
  - optimisation: every attempt gets a number; `goal = "max"` or `"min"`.
  - Both at once (e.g. "find a colouring with 0 conflicts" = minimise conflicts, 0 = solved) works best as
    optimisation, with the zero case also listed as an `alert` verdict.
* **How is a candidate checked?** This becomes the judge. It must recompute everything from the candidate itself.
  If you cannot write a checker, the problem is not ready for a swarm — say so.
* **What does one attempt look like as files?** A script plus an output file (`attempts/<id>_solve.py` and
  `attempts/<id>_solution.json` is the usual shape). Keep every attempt runnable from the repository root in
  minutes; heavy searches go through `swarm slot -- CMD`.
* **Data the agents need** goes in the repository (an instance file, known results, the literature summary).
  Agents run without network access to anything you did not put there. Generate an instance from a fixed seed with
  a small committed script, so it can be rebuilt; have the scorer check the instance file's hash, so a changed
  instance is caught.

## 2. Scaffold

```bash
swarm new ~/<problem-name> --kind research      # or --kind optimize
```
This writes a working skeleton: `swarm.toml`, `README.md` (the agents' guide), `judge.py` or `score.py` with a TODO,
`record.py` (keeps `results/BOARD.md` or `LEADERBOARD.md`), `swarm/worker.md`, `swarm/ideator.md`,
`swarm/seed_ideas.json`, `attempts/`, `results/`, git initialised on `main`. For an existing repository, run it in an
empty folder and copy the pieces in.

## 3. Write the judge first, and try to fool it

The judge (`[commands] check` for research, `[commands] score` for optimisation) is the only thing standing between a
swarm of confident agents and a false result. Follow `references/judges.md`. In short: recompute from the raw
candidate, check every constraint, treat malformed input as the worst score rather than an error, keep the judge and
the instance out of `[result] allowed` so workers cannot edit them, and if there is a known answer keep only its hash.
Then write a planted test: a candidate you know is right must pass, and three wrong ones (off by one, constraint
violated, garbage) must fail. Put that in the `selftest` hook.

The scorer prints the worst score for an invalid solution and exits 0 (an agent's bad file is a bad result, not a
crash). The `test` hook, which runs after a merge, must instead *fail* on an invalid solution so it is not merged:
the template's `score.py --strict` does that; keep it.

## 4. Write the agents' brief

* `README.md`: the problem in plain words, the file formats, the rules, what has been tried (link the literature or
  a notes file), and how attempts are judged. Every agent reads it first, so it is worth the effort.
* `swarm/worker.md`: one idea in, one result card out. Keep the placeholders the harness fills —
  `{{ID}} {{TITLE}} {{WHY}} {{PLAN}} {{CARD}} {{ALLOWED}} {{SWARM}} {{HOURS}}`, and for optimisation
  `{{BEST}} {{GOAL}} {{PARENTS}}`. Tell the worker exactly which files to write and how to check itself against the
  judge before writing the card.
* `swarm/ideator.md`: `{{N}} {{QUEUE}} {{SUGGESTIONS}} {{SWARM}}` (+ `{{BEST}}`). Say what kind of ideas are wanted.
  Ideators drift toward small variations of what already failed; say plainly that repeats are worthless.
* `swarm/seed_ideas.json`: 2-5 starting ideas (`title`, `why`, `plan`), including the obvious baseline so the swarm
  has a number to beat from the first hour.

## 5. Check, commit, trial

```bash
cd ~/<problem-name> && git add -A && git commit -m "Problem setup"   # doctor needs a first commit on main
swarm --problem ~/<problem-name> doctor          # fix, commit, repeat until it prints "ready"
swarm --problem ~/<problem-name> up --setup classic --workers 1 --agent haiku --set ideator=0   # seeds only
swarm --problem ~/<problem-name> status          # wait for both seeds to finish, then: swarm down
```
A baseline you solved by hand can be committed under `attempts/` as an ordinary attempt: new ideas are numbered
after the highest number already there (`[ideas] id_globs`), so nothing collides.

The trial costs a few cheap sessions and shows whether workers understand the brief and the judge accepts honest
cards. Read one worker log in `.swarm/logs/` before scaling up. Only then pick a real setup:

| Problem | Setup |
|---|---|
| research, wide open, many unrelated ideas to try | `classic` (or `critic` to keep near-repeats out) |
| optimisation with a score | `evolve` (parents chosen by score; set `--set merge_sleep=30` so children see parents fast) |
| comparing architectures | run each on a copy of the repository, then `swarm report` |

Agents run shell commands unattended in their worktrees: use a machine where that is acceptable. Do not start a
long or expensive run without the user's go-ahead; tell them the agent, worker count and that credits are spent.

## What to hand back

Report: the repository path, the mode and judge (what it checks), the doctor result, the trial result (what each
seed scored or concluded), and the exact `swarm up` command you recommend, with its cost implications.
