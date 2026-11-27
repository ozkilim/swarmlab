"""After a merge: keep results/LEADERBOARD.md sorted by score, best first."""
import json
import os
import re
import sys
from pathlib import Path

MIN = bool(re.search(r'^goal\s*=\s*"min"', Path("swarm.toml").read_text(), re.M))

i = int(sys.argv[1])
card = json.load(open("results/%d.json" % i))
idea = json.load(open(os.environ["SWARM_IDEA_FILE"])) if os.environ.get("SWARM_IDEA_FILE") else {}
rows_f = Path("results/leaderboard.json")
rows = json.loads(rows_f.read_text()) if rows_f.exists() else []
rows.append({"id": i, "title": card["title"], "score": idea.get("score"), "parents": idea.get("parents", [])})
rows.sort(key=lambda r: (r["score"] is None, (r["score"] or 0) if MIN else -(r["score"] or 0)))
rows_f.write_text(json.dumps(rows, indent=1))
lines = ["# Leaderboard", "", "| Score | # | Idea | Parents |", "|---|---|---|---|"]
lines += ["| %s | %d | %s | %s |" % (r["score"], r["id"], r["title"].replace("|", "/"), ", ".join(map(str, r["parents"])) or "-")
          for r in rows]
Path("results/LEADERBOARD.md").write_text("\n".join(lines) + "\n")
