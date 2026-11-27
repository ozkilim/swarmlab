"""After an idea is merged: add one line to results/BOARD.md (the toy problem's own log)."""
import json
import sys
from pathlib import Path

i = int(sys.argv[1])
card = json.load(open("results/%d.json" % i))
board = Path("results/BOARD.md")
lines = board.read_text().splitlines() if board.exists() else ["# Results", "", "| # | Idea | Verdict |", "|---|---|---|"]
lines.append("| %d | %s | %s |" % (i, card["title"].replace("|", "/"), card["verdict"]))
board.write_text("\n".join(lines) + "\n")
