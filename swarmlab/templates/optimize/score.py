"""The protected scorer for {{NAME}}. Workers cannot edit this file.

  python score.py attempts/N_solution.json      prints the score as its LAST line (0 for an invalid solution)
  python score.py --strict FILE                 the same, but exits 1 for an invalid solution (the merge test)
  python score.py --selftest

TODO: replace `score` with the real objective. Recompute everything from the solution file; check every
constraint; an invalid solution scores the worst possible value, never an error.
"""
import json
import sys


WORST = 0          # the score of an invalid solution: 0 for goal = "max", a huge number for goal = "min"


def score(solution):
    """TODO: return (score, valid). Larger is better unless swarm.toml says goal = "min".
    Check every constraint; an invalid solution returns (WORST, False)."""
    return WORST, False


if __name__ == "__main__":
    args = sys.argv[1:]
    if args == ["--selftest"]:
        assert score(None)[1] is False          # TODO: add a known-good solution that must score as expected
        print("scorer ok")
        sys.exit(0)
    strict = args[0] == "--strict"
    try:
        value, valid = score(json.load(open(args[-1])))
    except (OSError, ValueError):
        print("malformed solution")
        value, valid = WORST, False
    print(value)
    sys.exit(1 if strict and not valid else 0)
