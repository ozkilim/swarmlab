# swarm.toml, field by field

The authoritative list is the docstring at the top of `swarmlab/manifest.py`; this is the practical version.

```toml
[problem]
name = "short-name"                 # shown in status and prompts
description = "one line"

[prompts]                           # paths relative to the repository root
worker = "swarm/worker.md"          # required
ideator = "swarm/ideator.md"        # required for setups with an ideator (classic, critic, solo, evolve's fresh ideas)
critic = ""                         # optional; the harness has a generic one (critic setup)
mutate = ""                         # optional; the harness has a generic one (evolve setup)

[ideas]
seed = "swarm/seed_ideas.json"      # [{"title","why","plan"}, ...] loaded into an empty queue
id_globs = ["attempts/[0-9]*_*"]    # files whose leading number counts as a used idea id
start_id = 1                        # first id for a fresh queue

[result]
card = "results/{id}.json"          # the card a worker must leave
required = ["id", "title", "verdict", "summary"]
verdicts = ["solved", "dead", "untestable", "duplicate"]
alert = ["solved"]                  # these write .swarm/ALERT at once
no_code = ["untestable", "duplicate"]   # these need only the card (and are never scored)
needs = ["attempts/{id}_*.py"]      # must exist for every other verdict
allowed = ["attempts/{id}_*.py", "results/{id}.json", "results/{id}.md"]   # ONLY these files are kept
goal = "max"                        # optimisation: "max" or "min"

[commands]                          # shell, run in the repository; {id} {card} {python} are substituted
check = ""        # judge, on the worker's checkout before commit; non-zero exit = card refused
score = ""        # optimisation: print the score as the LAST line; no number = card refused
test = ""         # after merging into main; non-zero = merge undone
record = ""       # after a successful merge: update the problem's own logs (env SWARM_IDEA_FILE = queue entry)
full_test = ""    # every 10th merge
selftest = ""     # `swarm selftest` and `swarm doctor`

[git]                               # optional
name = "Your Name"                  # identity for the harness's commits
email = "you@example.com"
branch = "main"                     # results are merged here
```

Placeholders the harness fills in prompts:
worker — ID TITLE WHY PLAN CLUE WORKER HOURS CARD ALLOWED SWARM BEST GOAL PARENTS;
ideator — N QUEUE SUGGESTIONS SWARM BEST GOAL; critic — PROBLEM N PROPOSED DONE SWARM;
mutate — PROBLEM PARENTS BEST GOAL KIND SWARM.
Anything else in `{{...}}` is left as is (doctor warns about it).

Agents call the harness with `{{SWARM}} propose --title .. --why .. --plan ..`, `{{SWARM}} slot -- CMD` and (critic)
`{{SWARM}} review ID --accept|--reject --reason ..`.

A real, larger example: github.com/ozkilim/kryptos-playground (`swarm.toml`, `swarm/check_card.py`, `swarm/record.py`).
Small ones: `examples/toy-cipher` (research) and `examples/knapsack` (optimisation) in the swarmlab repository.
