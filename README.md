# swarmlab

Run many headless agent sessions on one problem, in parallel, for days, and try different swarm architectures on
it. The harness knows nothing about any problem: a problem is a git repository with a `swarm.toml` at its root.

```
pip install -e ~/swarmlab                     # or: export PYTHONPATH=~/swarmlab and use python -m swarmlab
cd my-problem-repo
swarm up --setup classic --workers 3 --agent fable --slots 2
swarm status            # queue, who has what, alerts
swarm report            # each setup's sessions, agent-hours, results and hours per result
swarm down              # finish current sessions, then stop   (--now: kill)
```

## The two plugs

**The problem** (`swarm.toml`, see [swarmlab/manifest.py](swarmlab/manifest.py) for every field) says:

* `[prompts]` the problem's own briefs for a worker and an idea generator (optionally a critic). The harness fills
  `{{ID}} {{TITLE}} {{WHY}} {{PLAN}} {{CLUE}} {{WORKER}} {{HOURS}} {{CARD}} {{ALLOWED}} {{SWARM}}` (worker) and
  `{{N}} {{QUEUE}} {{SUGGESTIONS}} {{SWARM}}` (ideator). `{{SWARM}}` is the command an agent uses to call the
  harness, e.g. `{{SWARM}} propose ...` or `{{SWARM}} slot -- python heavy_job.py`.
* `[result]` where a worker's result card goes, its required keys, the allowed verdicts, which verdicts raise an
  alert, which files a worker may leave (everything else is thrown away) and which must exist.
* `[commands]` the problem's hooks, run as shell commands with `{id} {card} {python}` filled in:
  `check` (the protected judge: runs on the worker's checkout before anything is committed; non-zero = refused),
  `test` (after merging one idea; non-zero = merge undone), `record` (update the problem's own logs after a merge),
  `full_test` (every 10th merge), `selftest`.
* `[ideas]` seed ideas and how to number new ones; `[git]` the commit identity.

**The setup** (architecture) is a small Python module: which roles run, how many, and what each does. Built in:

| Setup | What runs |
|---|---|
| `classic` | N workers on a shared queue, 1 ideator that tops the queue up when it runs low, 1 merger |
| `critic` | classic, but new ideas arrive as *proposed* and a critic agent accepts or rejects each one first |
| `solo` | N independent agents: each invents one idea, then tests it itself; no shared ideator |

Write your own: copy [swarmlab/setups/classic.py](swarmlab/setups/classic.py) anywhere, change it, and run
`swarm up --setup ./my_setup.py`. The building blocks are in [swarmlab/roles.py](swarmlab/roles.py):
`work_once`, `ideate_once`, `review_once`, `merge_ready` and the `*_loop` versions. Options reach a setup through
`--workers N` and `--set key=value` (read with `lab.opt("key", default)`).

## What the harness does for every setup

* **A queue with claims** in `.swarm/ideas/NNNN.json`, under a file lock: no two agents get the same idea.
  Statuses: proposed, open, claimed, done, merged, failed, conflict, test-failed, parked, rejected.
* **One git worktree per role** (`.swarm/wt/<name>`, branch `swarm/<name>`), reset and brought up to date with
  `main` before each session. Only an idea's allowed files are committed; the merger merges them into `main`.
* **The judge decides, not the agent.** A card the problem's `check` refuses is not committed, and the idea goes
  back in the queue (twice at most).
* **Usage limits do not burn ideas.** A session that ends on a usage limit or a login failure puts its idea back
  without using an attempt, and every role waits until the reset time the message names.
* **CPU slots**: `{{SWARM}} slot -- CMD` runs at most `--slots K` heavy jobs at once.
* **A run log** (`.swarm/runs.jsonl`): one line per agent session with setup, role, seconds and outcome. That is what
  `swarm report` compares, so two setups can be judged on the same problem by results per agent-hour and time to
  the first alert-level result.

## Trying setups against each other

`examples/toy-cipher` is a problem with a planted answer (`judge.py` knows it; the agents do not). Copy it into a
fresh git repository, run each setup on it with the same agent, and compare `swarm report`: how many sessions and
agent-hours each needed before the first `solved`. Use a separate `SWARM_HOME` (or a separate copy) per setup.

## Tests

`python3 tests/test_harness.py` runs every setup end to end on the toy problem with a fake agent
([tests/fake_agent.py](tests/fake_agent.py)): no model and no credits. Standard library only, Python 3.9+.

Agents run shell commands unattended inside their worktrees. Use a machine or container where that is acceptable.
