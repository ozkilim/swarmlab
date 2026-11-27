# {{NAME}}

{{DESCRIPTION}}

## For agents

* Each attempt is `attempts/<id>_<name>.py` (runs from this directory) writing `attempts/<id>_solution.json`, plus a result card `results/<id>.json`.
* `score.py` gives every attempt its score (the swarm never trusts an agent's own number). It is never edited by a worker.
* `results/LEADERBOARD.md` ranks every merged attempt.

This repository is driven by [swarmlab](https://github.com/ozkilim/swarmlab) through `swarm.toml`.
