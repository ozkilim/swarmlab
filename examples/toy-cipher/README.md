# Toy cipher

A tiny problem for trying swarm setups: `cipher.txt` holds 43 letters made from an English sentence by a simple
hand method. `python judge.py <TEXT>` says whether a guess is right. It is solvable in minutes by the right idea,
so you can measure how fast a setup finds it and what it costs.

Each attempt is `attempts/<id>_<name>.py` (runs from the repository root as `PYTHONPATH=. python attempts/<id>_<name>.py`, prints what it found) and a result card
`results/<id>.json` with `id`, `title`, `verdict` (solved, dead, untestable, duplicate) and `summary`; a solved card
also has `plaintext`. `results/BOARD.md` lists every merged attempt.
