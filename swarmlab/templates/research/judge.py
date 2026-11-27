"""The protected judge for {{NAME}}. Workers cannot edit this file (it is not in their allowed files).

  python judge.py results/N.json     non-zero exit = the card is refused (e.g. it claims 'solved' wrongly)
  python judge.py --selftest         checks the judge itself

TODO: replace `is_solution` with a real check. Make it impossible to fool: recompute everything from the
candidate, never trust numbers the agent wrote down.
"""
import json
import sys


def is_solution(candidate):
    """TODO: return True only for a genuine solution."""
    return False


if __name__ == "__main__":
    if sys.argv[1] == "--selftest":
        assert not is_solution(None)
        print("judge ok")
        sys.exit(0)
    card = json.load(open(sys.argv[1]))
    if card["verdict"] == "solved" and not is_solution(card.get("solution")):
        sys.exit("card says solved but the judge does not accept its solution")
