"""The protected scorer: total value of a packing, 0 if it is over capacity or malformed.

  python score.py attempts/N_solution.json      prints the score as its last line
  python score.py --strict FILE                 the same, but exits 1 for an invalid solution (the merge test)
The solution file is a JSON list of item indices (0-based) into instance.json.
"""
import json
import sys

inst = json.load(open("instance.json"))
strict = sys.argv[1] == "--strict"
try:
    picks = json.load(open(sys.argv[-1]))
    assert isinstance(picks, list) and len(set(picks)) == len(picks)
    assert all(isinstance(i, int) and 0 <= i < len(inst["items"]) for i in picks)
except (OSError, ValueError, AssertionError):
    print("malformed solution")
    print(0)
    sys.exit(1 if strict else 0)
w = sum(inst["items"][i]["weight"] for i in picks)
v = sum(inst["items"][i]["value"] for i in picks)
print("weight %d / %d, value %d" % (w, inst["capacity"], v))
print(v if w <= inst["capacity"] else 0)
sys.exit(1 if strict and w > inst["capacity"] else 0)
