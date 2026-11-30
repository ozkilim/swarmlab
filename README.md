# swarmlab

Run many headless agent sessions on one problem, in parallel, for days, and try different swarm architectures on
it. The harness knows nothing about any problem: a problem is a git repository with a `swarm.toml` at its root.

```
pip install -e ~/swarmlab                     # or: export PYTHONPATH=~/swarmlab and use python -m swarmlab
swarm new ~/my-problem --kind optimize        # a problem repository from a template (or --kind research)
swarm --problem ~/my-problem doctor           # is it wired up correctly?
cd my-problem-repo
swarm up --setup classic --workers 3 --agent fable --slots 2
swarm status            # queue, who has what, alerts
swarm report            # each setup's sessions, agent-hours, tokens, results and tokens per result
swarm down              # finish current sessions, then stop   (--now: kill)
```

## The two plugs

**The problem** (`swarm.toml`, see [swarmlab/manifest.py](swarmlab/manifest.py) for every field) says:

* `[prompts]` the problem's own briefs for a worker and an idea generator (optionally a critic). The harness fills
  `{{ID}} {{TITLE}} {{WHY}} {{PLAN}} {{CLUE}} {{WORKER}} {{HOURS}} {{CARD}} {{ALLOWED}} {{SWARM}}` (worker) and
  `{{N}} {{QUEUE}} {{SUGGESTIONS}} {{SWARM}}` (ideator). `{{SWARM}}` is the command an agent uses to call the
  harness, e.g. `{{SWARM}} propose ...` or `{{SWARM}} slot -- python heavy_job.py`.
* `[result]` where a worker's result card goes, its required keys, the allowed verdicts, which verdicts raise an
  alert, which files a worker may leave (everything else is thrown away) and which must exist; for optimisation,
  `goal = "max"` or `"min"`.
* `[commands]` the problem's hooks, run as shell commands with `{id} {card} {python}` filled in:
  `check` (the protected judge: runs on the worker's checkout before anything is committed; non-zero = refused),
  `score` (optimisation: prints the attempt's score as its last line; the swarm only ever uses this number),
  `test` (after merging one idea; non-zero = merge undone), `record` (update the problem's own logs after a merge),
  `full_test` (every 10th merge), `selftest` (run by `swarm doctor`).
* `[ideas]` seed ideas and how to number new ones; `[git]` the commit identity.

**The setup** (architecture) is a small Python module: which roles run, how many, and what each does. Built in:

| Setup | What runs |
|---|---|
| `classic` | N workers on a shared queue, 1 ideator that tops the queue up when it runs low, 1 merger |
| `critic` | classic, but new ideas arrive as *proposed* and a critic agent accepts or rejects each one first |
| `panel` | classic, but with the problem's own **panel of ideators** instead of one, and a critic. The problem lists them in `swarm.toml` (`[ideators.NAME]` with `prompt`, optional `agent` and `batch`); whenever the queue runs low each adds its batch in turn, so the queue is a fixed mix of differently briefed minds. Each idea records who proposed it and `swarm report` compares them. `--set critic=0` drops the critic |
| `solo` | N independent agents: each invents one idea, then tests it itself; no shared ideator |
| `evolve` | evolutionary search (FunSearch / AlphaEvolve style): parents picked from the best scored ideas by tournament, an agent proposes a child (mutation, or crossover of two), the child is tested and scored. Options `population`, `tournament`, `crossover`, `fresh` |

Every idea records its `parents`, so lineage is kept for any setup. Write your own: copy [swarmlab/setups/classic.py](swarmlab/setups/classic.py) anywhere, change it, and run
`swarm up --setup ./my_setup.py`. The building blocks are in [swarmlab/roles.py](swarmlab/roles.py):
`session` (one agent session of any prompt kind: the primitive everything else uses), `work_once`,
`ideate_once`, `mutate_once`, `review_once`, `merge_ready`, `loop` (repeat a step until STOP) and
`claim_and_work`, plus `core.scored()` for the population. A new prompt kind needs only a file: a session of kind
`summarise` uses the problem's `[prompts] summarise`, else `swarmlab/prompts/summarise.md`. Some setups worth trying: islands (several evolve populations that rarely
swap parents), a planner that writes a research agenda the ideator follows, debate (two agents argue over an idea
before it is queued), cheap-model workers with an expensive-model critic. Options reach a setup through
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
* **A stop really stops.** `swarm down --now` kills the running agent sessions too and puts their ideas back.
* **CPU slots**: `{{SWARM}} slot -- CMD` runs at most `--slots K` heavy jobs at once.
* **A run log** (`.swarm/runs.jsonl`): one line per agent session with setup, role, seconds, outcome, and the
  session's tokens, turns and cost. That is what `swarm report` compares, so two setups can be judged on the same
  problem by results per million tokens and time to the first alert-level result.

## What a swarm costs, and how it is kept down

A session's cost is roughly turns x context: every turn re-sends everything so far. So the harness:

* **Runs Claude Code lean** (the presets in [agents.py](swarmlab/agents.py)): `--safe-mode` drops your CLAUDE.md,
  plugins, hooks, skills and MCP servers, and `--tools` loads only Bash/Read/Edit/Write/Grep/Glob. The fixed
  context per turn fell from 44.6k to 7.7k tokens on a machine with many plugins. A problem's README and prompts
  are all the context an agent needs.
* **Tells every agent what costs**: a short note appended to every prompt (read only what you need, cut long
  output, batch commands, stop when done).
* **Lets each role use a different model**: `--set worker_agent=haiku --set ideator_agent=opus` (any role kind:
  worker, ideator, critic, mutate), including a local model (`local`, see below).
* **Measures it**: tokens and cost per session in the run log, tokens per result in `swarm report`.

Problems help most by keeping heavy computation out of sessions: the worker writes code, tries it briefly and
stops, and the problem's `score` hook runs the real thing without an agent watching.

## Local models: what works and what does not (November 2026)

`--agent local` (or `--set ideator_agent=local`, `--set critic_agent=local`) runs a role on any tool-calling chat
model through [swarmlab/llm.py](swarmlab/llm.py): an Ollama server or any OpenAI-compatible endpoint, set with
`SWARM_LLM_URL`, `SWARM_LLM_MODEL` and `SWARM_LLM_CTX`. The model gets four tools (read a file, list files, search,
and the swarm's `propose` / `review`), no shell and no write access, so it covers ideators and the critic only.
Workers need a full coding agent; any command that reads the prompt on stdin will do (`--agent ./my_worker.sh`).

One full test, on the Kryptos K4 problem, with every role on a 30B-class open model (Inkling 2 Mini, 64k context,
one 46 GB GPU, three parallel slots; workers through OpenCode). It cost nothing to run and **it was not strong
enough to be useful**:

| Role | Result |
|---|---|
| Ideators | Ran reliably (3 ideas in 8 to 60 minutes), but the ideas were the obvious ones the queue had already ruled out |
| Critic | Ran reliably. Against the Claude critic on 8 ideas: agreed on 6, caught all 4 repeats, wrongly rejected 2 of the 4 good ones. In the full run it rejected every idea it saw |
| Workers | **Failed.** Two workers, 110 minutes, about 25 commands each, all of them reads; no attack and no result card. One lost its own idea when the coding agent compacted the 64k context. Continuing the session with "write it now" did not help |

So for now: a swarm on this class of local model does not finish ideas. If you try again, the worker is the part to
fix first (a stronger model, or a worker loop that pins the task and trims old reads itself), and the critic is too
strict to be the only gate.

## Trying setups against each other

Two examples to race setups on, each copied into a fresh git repository per setup:

* `examples/toy-cipher` (research): a planted answer `judge.py` knows and the agents do not. Compare sessions and
  agent-hours before the first `solved`.
* `examples/knapsack` (optimisation): a 60-item 0/1 knapsack, NP-hard in general, with a known optimum kept out of
  the repository. Compare the best score each setup reaches per agent-hour.

`swarm report` prints, per setup, sessions, agent-hours, million tokens, ideas added, results, tokens per result, the best score and
when the first alert-level result appeared.

## Adding a new problem

`swarm new PATH --kind research|optimize` writes a working skeleton (manifest, agents' README, a judge or scorer
with a TODO, prompts, record step). Fill in the judge, the README and a few seed ideas, then `swarm doctor` until it
says ready. The [swarm-problem skill](skills/swarm-problem/SKILL.md) walks an agent (or you) through all of it,
including how to write a judge the swarm cannot fool. For Claude Code, link it once:
`ln -s ~/swarmlab/skills/swarm-problem ~/.claude/skills/swarm-problem`.

## Tests

`python3 tests/test_harness.py` runs every setup end to end on the toy problem with a fake agent
([tests/fake_agent.py](tests/fake_agent.py)): no model and no credits. Standard library only, Python 3.9+.

Agents run shell commands unattended inside their worktrees. Use a machine or container where that is acceptable.
