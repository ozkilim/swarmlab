# {{NAME}}

{{DESCRIPTION}}

## For agents

* Each attempt is `attempts/<id>_<name>.py` (runs from this directory) plus a result card `results/<id>.json`.
* `judge.py` decides whether a claimed solution is real. It is never edited by a worker.
* `results/BOARD.md` lists every merged attempt.

This repository is driven by [swarmlab](https://github.com/ozkilim/swarmlab) through `swarm.toml`.
