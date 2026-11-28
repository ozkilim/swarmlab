"""`swarm new` (make a problem repository from a template) and `swarm doctor` (check one is wired up correctly)."""
import fnmatch
import json
import re
import shutil
from pathlib import Path

from .gitops import git
from .manifest import DEFAULTS, PLACEHOLDERS, Problem

TEMPLATES = Path(__file__).resolve().parent / "templates"
NEEDED = {"worker": ("ID", "TITLE", "PLAN", "CARD"), "ideator": ("N", "SWARM")}


def new(path, kind, name=None, description=""):
    dest = Path(path).resolve()
    if dest.exists() and any(dest.iterdir()):
        raise SystemExit("%s exists and is not empty" % dest)
    name = name or dest.name
    shutil.copytree(TEMPLATES / kind, dest, dirs_exist_ok=True)
    for f in dest.rglob("*"):
        if f.is_file():
            f.write_text(f.read_text().replace("{{NAME}}", name).replace("{{DESCRIPTION}}", description or "TODO"))
    for d in ("results", "attempts"):
        (dest / d).mkdir(exist_ok=True)
        (dest / d / ".gitkeep").write_text("")
    (dest / ".gitignore").write_text(".swarm/\n__pycache__/\n")
    git("init", "-q", cwd=dest)
    git("symbolic-ref", "HEAD", "refs/heads/main", cwd=dest)
    print("""made %s problem %r at %s

Next:
  1. Describe the problem for agents in README.md (what a solution looks like, file formats, the rules).
  2. Write the real %s: recompute everything, trust nothing the agent wrote.
  3. Adjust swarm/worker.md and swarm/ideator.md, and put a few starting ideas in swarm/seed_ideas.json.
  4. git add -A && git commit -m "Problem setup"
  5. swarm --problem %s doctor        (fix, commit, repeat until it says ready)
  6. swarm --problem %s up --setup %s --workers 1 --agent haiku     (a cheap trial run first)""" % (
        kind, name, dest, "judge.py (is_solution)" if kind == "research" else "score.py (score)", dest, dest,
        "classic" if kind == "research" else "evolve"))


def doctor(root, quick=False):
    """Print PASS / WARN / FAIL lines. Returns the number of failures."""
    root, fails = Path(root).resolve(), []

    def say(level, msg):
        print("%-5s %s" % (level, msg), flush=True)
        if level == "FAIL":
            fails.append(msg)

    if git("rev-parse", "--show-toplevel", cwd=root, check=False).returncode:
        say("FAIL", "%s is not inside a git repository (git init, then commit the problem files)" % root)
        return 1
    try:
        p = Problem(root)
    except Exception as e:                                  # noqa: BLE001
        say("FAIL", "swarm.toml: %s" % e)
        return 1
    say("PASS", "swarm.toml parses: problem %r" % p.name)
    for table, keys in p.cfg.items():
        unknown = set(keys) - set(DEFAULTS.get(table, keys))
        if table.split(".")[0] == "ideators":
            continue
        if table not in DEFAULTS or unknown:
            say("WARN", "swarm.toml has %s the harness does not use" % (
                "a table [%s]" % table if table not in DEFAULTS else "keys in [%s]: %s" % (table, ", ".join(sorted(unknown)))))
    branch = p.cfg["git"]["branch"]
    has = git("branch", "--list", branch, cwd=root).stdout.strip()
    say("PASS" if has else "FAIL", "results branch %r %s" % (branch, "exists" if has else "has no commit yet: commit the problem files"))
    if git("status", "--porcelain", cwd=root).stdout.strip():
        say("WARN", "uncommitted changes: commit them before `swarm up` (the merger only works on a clean main)")

    for kind, needed in NEEDED.items():
        path = p.prompt_path(kind)
        if not path:
            say("FAIL", "[prompts] %s: no such file" % kind)
            continue
        text = path.read_text()
        missing = [k for k in needed if "{{%s}}" % k not in text]
        unknown = set(re.findall(r"\{\{([A-Z_]+)\}\}", text)) - PLACEHOLDERS[kind] - PLACEHOLDERS["all"]
        say("WARN" if missing else "PASS", "%s prompt %s%s" % (kind, path.relative_to(root),
                                                               " lacks " + ", ".join(missing) if missing else ""))
        if unknown:
            say("WARN", "%s prompt has placeholders the harness never fills: %s" % (kind, ", ".join(sorted(unknown))))
    for n, c in p.ideators().items():
        path = p.prompt_path("ideator." + n)
        say("PASS" if path else "FAIL", "panel ideator %s: prompt %s%s" % (n, c.get("prompt"), "" if path else " does not exist"))
    if p.cfg["ideas"]["seed"]:
        try:
            seeds = json.loads((root / p.cfg["ideas"]["seed"]).read_text())
            bad = sum(not all(s.get(k) for k in ("title", "why", "plan")) for s in seeds)
            say("FAIL" if bad else "PASS", "seed ideas: %d%s" % (len(seeds), ", %d without title/why/plan" % bad if bad else ""))
            if not seeds:
                say("WARN", "no seed ideas: the first ideas will all come from the ideator")
        except (OSError, ValueError) as e:
            say("FAIL", "seed ideas: %s" % e)

    verdicts = p.r("verdicts")
    say("PASS" if verdicts else "FAIL", "verdicts: %s" % ", ".join(verdicts))
    for key in ("alert", "no_code"):
        if set(p.r(key)) - set(verdicts):
            say("FAIL", "[result] %s lists verdicts that are not in verdicts" % key)
    if p.r("card") not in p.r("allowed"):
        say("FAIL", "[result] allowed does not include the card %s: it would be thrown away" % p.r("card"))
    if p.r("goal") not in ("max", "min"):
        say("FAIL", '[result] goal must be "max" or "min"')

    hooks = {k: v for k, v in p.cfg["commands"].items() if v}
    if hooks.get("check") or hooks.get("score"):
        say("PASS", "judge: %s" % ("score hook (optimisation)" if hooks.get("score") else "check hook (research)"))
    else:
        say("WARN", "no check or score hook: nothing independent verifies what a worker claims")
    named = {w for c in hooks.values() for w in re.findall(r"[\w./-]+\.\w+", c) if "{" not in w and "*" not in w}
    for w in sorted(named):
        if w.endswith(".py") and not (root / w).exists():
            say("FAIL", "a hook runs %s, which does not exist" % w)
    guarded = {"swarm.toml"} | {w for w in named if (root / w).exists()}     # the judge and what it is given
    tracked = git("ls-files", cwd=root).stdout.split()
    for g in p.r("allowed"):
        pat = g.replace("{id}", "999999")                    # an idea's own files: never another idea's or the judge's
        hit = sorted(f for f in guarded if fnmatch.fnmatch(f, pat))
        shared = sorted(f for f in tracked if fnmatch.fnmatch(f, pat)) if "{id}" not in g else []
        if hit:
            say("FAIL", "[result] allowed %s lets a worker change %s: the judge, what it reads and the manifest must "
                        "be out of reach" % (g, ", ".join(hit)))
        elif shared:
            say("WARN", "[result] allowed %s is shared by every idea (%s): fine for an append-only log, but no judge "
                        "should read it" % (g, ", ".join(shared[:3])))

    if not hooks.get("selftest"):
        say("WARN", "no selftest hook")
    elif quick:
        say("WARN", "selftest skipped (--quick)")
    else:
        r = p.hook("selftest", root)
        say("PASS" if r.returncode == 0 else "FAIL", "selftest " + ("passes" if r.returncode == 0 else "fails: " + (r.stdout + r.stderr)[-200:]))
    print("\n" + ("%d problem(s) to fix" % len(fails) if fails else
                  "ready: swarm up --setup %s" % ("evolve" if hooks.get("score") else "classic")))
    return len(fails)
