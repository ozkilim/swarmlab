"""The toy problem's protected judge. Workers cannot change it (it is not in their allowed files).

  python judge.py PLAINTEXT          prints CORRECT or WRONG (exit 0 / 1)
  python judge.py results/N.json     checks a result card: a 'solved' card must carry the correct plaintext
"""
import hashlib
import json
import re
import sys

ANSWER = "2cc949e1a23fe0cb0e7e98a2182ba1960682f62c25f0a4f4fc566a125cdf5438"


def correct(text):
    return hashlib.sha256(re.sub("[^A-Z]", "", text.upper()).encode()).hexdigest() == ANSWER


if __name__ == "__main__":
    arg = sys.argv[1]
    if arg.endswith(".json"):
        card = json.load(open(arg))
        if card["verdict"] == "solved" and not correct(card.get("plaintext", "")):
            sys.exit("card says solved but its plaintext is wrong")
        sys.exit(0)
    print("CORRECT" if correct(arg) else "WRONG")
    sys.exit(0 if correct(arg) else 1)
