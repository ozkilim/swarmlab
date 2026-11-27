# Knapsack (an optimisation example)

`instance.json` holds 60 items (weight, value) and a capacity. Pick a subset whose total weight is at most the
capacity and whose total value is as large as possible. This is the 0/1 knapsack problem, which is NP-hard in
general; this instance is small enough that the exact optimum is known (it is not written anywhere in this
repository), so you can measure how close each swarm setup gets and how fast.

Each attempt is `attempts/<id>_solve.py`, which writes `attempts/<id>_solution.json` (a JSON list of 0-based item
indices). `python score.py attempts/<id>_solution.json` prints the score (total value, 0 if over capacity) as its
last line. The swarm's scores come from that script, never from an agent. `results/LEADERBOARD.md` ranks every
merged attempt, with the ideas each one was derived from.
