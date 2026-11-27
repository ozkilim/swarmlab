"""A stand-in for a headless agent, for tests: no model, no credits. Reads the prompt on stdin like the real thing.
FAKE_MODE=limit prints a usage-limit message; FAKE_MODE=nocard does nothing; FAKE_MODE=wrong claims a false solve."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

prompt = sys.stdin.read()
mode = os.environ.get("FAKE_MODE", "")
swarm = [sys.executable, "-m", "swarmlab"]

if mode == "limit":
    print("You've hit your 5-hour limit · resets 7pm (Europe/Budapest)")
    sys.exit(1)
if mode == "nocard":
    sys.exit(0)

if "**evolutionary search**" in prompt:
    parents = re.findall(r"### Parent idea (\d+)", prompt)
    subprocess.run(swarm + ["propose", "--title", "Child of %s %d" % ("+".join(parents), len(prompt)), "--why", "w",
                            "--plan", "start from the parent; perturb"], check=True)
elif "knapsack" in prompt and "Idea " in prompt:
    i = int(re.search(r"Idea (\d+): \*\*", prompt).group(1))
    Path("attempts/%d_solve.py" % i).write_text(
        "import json, random\nrng = random.Random(%d)\ninst = json.load(open('instance.json'))\n"
        "order = sorted(range(len(inst['items'])), key=lambda k: -inst['items'][k]['value'] / inst['items'][k]['weight'] * (1 + 0.3 * rng.random()))\n"
        "w, picks = 0, []\nfor k in order:\n    if w + inst['items'][k]['weight'] <= inst['capacity']:\n"
        "        picks.append(k); w += inst['items'][k]['weight']\n"
        "json.dump(picks, open('attempts/%d_solution.json', 'w'))\n" % (i, i))
    subprocess.run([sys.executable, "attempts/%d_solve.py" % i], check=True)
    Path("results/%d.json" % i).write_text(json.dumps({"id": i, "title": "fake packing", "verdict": "scored", "summary": "fake"}))
elif "**critic**" in prompt:
    ids = [int(x) for x in re.findall(r"^### (\d+)\.", prompt, re.M)]
    for k, i in enumerate(ids):
        subprocess.run(swarm + ["review", str(i), "--accept" if k == 0 else "--reject", "--reason", "fake"], check=True)
elif "idea generator" in prompt:
    n = int(re.search(r"up to (\d+)", prompt).group(1))
    for k in range(min(n, 2)):
        subprocess.run(swarm + ["propose", "--title", "Fake idea %s %d" % (os.environ.get("SWARM_WORKER"), k + len(prompt)),
                                "--why", "w", "--plan", "p"], check=True)
else:
    m = re.search(r"Idea (\d+): \*\*(.+?)\*\*", prompt)
    i, title = int(m.group(1)), m.group(2)
    ct = Path("cipher.txt").read_text().strip()
    rev = "caesar" in title.lower() and "backwards" in title.lower()
    Path("attempts/%d_try.py" % i).write_text(
        "import judge\nct=open('cipher.txt').read().strip()\n"
        + ("cands=[''.join(chr((ord(c)-65-k)%26+65) for c in ct[::-1]) for k in range(26)]\n")
        + ("" if rev else "cands=[''.join(chr(155-ord(c)) for c in ct)]\n")
        + "print([c for c in cands if judge.correct(c)])\n")
    sol = ""
    if rev:
        for k in range(26):
            c = "".join(chr((ord(ch) - 65 - k) % 26 + 65) for ch in ct[::-1])
            if c.startswith("THEKEY"):
                sol = c
    if mode == "wrong":
        sol = "NOTTHEANSWER"
    Path("junk_outside_allowed.txt").write_text("should be thrown away")
    card = {"id": i, "title": title, "verdict": "solved" if sol else "dead", "summary": "fake", "plaintext": sol,
            "follow_ups": ["try something else"]}
    Path("results/%d.json" % i).write_text(json.dumps(card))
