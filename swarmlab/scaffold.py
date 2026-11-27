"""`swarm new` (make a problem repository from a template) and `swarm doctor` (check one is wired up correctly)."""
import json
import re
import shutil
import subprocess
from pathlib import Path

from .manifest import DEFAULTS, Problem

TEMPLATES = Path(__file__).resolve().parent / "templates"
WORKER_NEEDS = ("ID", "TITLE", "PLAN", "CARD")
IDEATOR_NEEDS = ("N", "SWARM")


def new(path, kind, name=None, description=""):
    dest = Path(path).resolve()
    if dest.exists() and any(dest.iterdir()):
        raise SystemExit("%s exists and is not empty" % dest)
    src = TEMPLATES / kind
    if not src.exists():
        raise SystemExit("unknown kind %r (research or optimize)" % kind)
    name = name or dest.name
    shutil.copytree(src, dest, dirs_exist_ok=True)
    for f in dest.rglob("*"):
        if f.is_file():
            t = f.read_text()
            t = t.replace("{{NAME}}", name).replace("{{PROBLEM_NAME}}", name).replace("{{DESCRIPTION}}", description or "TODO")
            f.write_text(t)
    for d in ("results", "attempts"):
        (dest / d).mkdir(exist_ok=True)
        (dest / d / ".gitkeep").write_text("")
    (dest / ".gitignore").write_text(".swarm/\n__pycache__/\n")
    if not (dest / ".git").exists():
        subprocess.run(["git", "init", "-q"], cwd=dest, check=True)
        subprocess.run(["git", "symbolic-ref", "HEAD", "refs/heads/main"], cwd=dest, check=True)
    todo = "judge.py (is_solution)" if kind == "research" else "score.py (score)"
    print("""made %s problem %r at %s

Next:
  1. Describe the problem for agents in README.md (what a solution looks like, file formats, the rules).
  2. Write the real %s: recompute everything, trust nothing the agent wrote.
  3. Adjust swarm/worker.md and swarm/ideator.md, and put a few starting ideas in swarm/seed_ideas.json.
  4. swarm --problem %s doctor        (until it says ready)
  5. git add -A && git commit -m "Problem setup"
  6. swarm --problem %s up --setup %s --workers 2 --agent haiku     (cheap trial run first)""" % (
        kind, name, dest, todo, dest, dest, "classic" if kind == "research" else "evolve"))


def doctor(root, quick=False):
    """Print PASS / WARN / FAIL lines. Returns the number of failures."""
    root = Path(root).resolve()
    fails = []

    def ok(msg):
        print("PASS  " + msg, flush=True)

    def warn(msg):
        print("WARN  " + msg)

    def fail(msg):
        print("FAIL  " + msg)
        fails.append(msg)

    r = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=root, capture_output=True, text=True)
    if r.returncode:
        fail("%s is not inside a git repository (git init, then commit the problem files)" % root)
        return len(fails)
    try:
        p = Problem(root)
        ok("swarm.toml parses: problem %r" % p.name)
    except Exception as e:                      # noqa: BLE001
        fail("swarm.toml: %s" % e)
        return len(fails)
    for table, keys in p.cfg.items():
        if table in DEFAULTS:
            extra = set(keys) - set(DEFAULTS[table])
            if extra:
                warn("[%s] has keys the harness does not use: %s" % (table, ", ".join(sorted(extra))))
        elif table != "git":
            warn("table [%s] is not used by the harness" % table)
    branch = p.cfg.get("git", {}).get("branch", "main")
    heads = subprocess.run(["git", "branch", "--list", branch], cwd=root, capture_output=True, text=True).stdout.strip()
    (ok if heads else fail)("results branch %r %s" % (branch, "exists" if heads else "has no commit yet: commit the problem files"))
    if subprocess.run(["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True).stdout.strip():
        warn("the checkout has uncommitted changes: commit them before `swarm up` (the merger only works on a clean main)")
    for kind, needs in (("worker", WORKER_NEEDS), ("ideator", IDEATOR_NEEDS)):
        path = p.prompt_path(kind)
        if not path or not path.exists():
            fail("[prompts] %s: file %s is missing" % (kind, path))
            continue
        text = path.read_text()
        missing = [k for k in needs if "{{%s}}" % k not in text]
        (warn if missing else ok)("%s prompt %s%s" % (kind, path.relative_to(root),
                                                       " lacks " + ", ".join("{{%s}}" % k for k in missing) if missing else ""))
        left = set(re.findall(r"\{\{([A-Z_]+)\}\}", text)) - KNOWN
        if left:
            warn("%s prompt has placeholders the harness never fills: %s" % (kind, ", ".join(sorted(left))))
    seed = p.cfg["ideas"].get("seed")
    if seed:
        try:
            seeds = json.load(open(root / seed))
            bad = [s for s in seeds if not all(s.get(k) for k in ("title", "why", "plan"))]
            (fail if bad else ok)("seed ideas: %d%s" % (len(seeds), ", %d without title/why/plan" % len(bad) if bad else ""))
            if not seeds:
                warn("no seed ideas: the first ideas will all come from the ideator")
        except (OSError, ValueError) as e:
            fail("seed ideas %s: %s" % (seed, e))
    v = p.r("verdicts")
    (ok if v else fail)("verdicts: %s" % ", ".join(v))
    for key in ("alert", "no_code"):
        extra = set(p.r(key)) - set(v)
        if extra:
            fail("[result] %s lists verdicts that are not in verdicts: %s" % (key, ", ".join(sorted(extra))))
    if p.r("card") not in p.r("allowed"):
        fail("[result] allowed does not include the card path %s: the card would be thrown away" % p.r("card"))
    for pat in p.r("needs"):
        if pat not in p.r("allowed") and not any(_covers(a, pat) for a in p.r("allowed")):
            warn("[result] needs %s but allowed does not obviously keep it" % pat)
    if p.r("goal") not in ("max", "min"):
        fail('[result] goal must be "max" or "min"')
    hooks = {k: v for k, v in p.cfg["commands"].items() if v}
    if not hooks.get("check") and not hooks.get("score"):
        warn("no check or score hook: nothing independent verifies what a worker claims")
    else:
        ok("judge: %s" % ("score hook (optimisation)" if hooks.get("score") else "check hook (research)"))
    for k in ("check", "score", "test", "record"):
        if hooks.get(k):
            for word in re.findall(r"[\w./-]+\.py", hooks[k]):
                w = word.replace("{id}", "1")
                if "{" not in word and "*" not in word and not (root / w).exists() and not w.startswith("attempts/"):
                    fail("%s hook runs %s, which does not exist" % (k, word))
    import fnmatch
    tracked = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True).stdout.split()
    hook_files = {w for c in hooks.values() for w in re.findall(r"[\w./-]+\.\w+", c) if "{" not in w and "*" not in w}
    guarded = {"swarm.toml"} | {f for f in hook_files if (root / f).exists()}     # the judge, scorer, instance it reads
    for g in p.r("allowed"):
        pat = g.replace("{id}", "999999")       # an idea's own files only: patterns with {id} never reach others
        hit = sorted(f for f in guarded if fnmatch.fnmatch(f, pat))
        if hit:
            fail("[result] allowed pattern %s lets a worker change %s (the judge, what it reads and the manifest must "
                 "be out of their reach)" % (g, ", ".join(hit)))
        elif "{id}" not in g:
            shared = sorted(f for f in tracked if fnmatch.fnmatch(f, pat))
            if shared:
                warn("[result] allowed pattern %s is shared by every idea (%s): fine for an append-only log, "
                     "but check no judge reads it" % (g, ", ".join(shared[:3])))
    sc = p.command("selftest")
    if sc and quick:
        warn("selftest skipped (--quick)")
    elif sc:
        r = subprocess.run(sc, shell=True, cwd=root, capture_output=True, text=True)
        (ok if r.returncode == 0 else fail)("selftest %s" % ("passes" if r.returncode == 0 else "fails: " + (r.stdout + r.stderr)[-200:]))
    else:
        warn("no selftest hook")
    print("\n%s" % ("ready: swarm up --setup %s" % ("evolve" if hooks.get("score") else "classic")
                     if not fails else "%d problem(s) to fix" % len(fails)))
    return len(fails)


KNOWN = {"ID", "TITLE", "WHY", "PLAN", "CLUE", "WORKER", "HOURS", "SWARM", "CARD", "ALLOWED", "BEST", "GOAL", "PARENTS",
         "N", "QUEUE", "SUGGESTIONS", "PROBLEM", "PROPOSED", "DONE", "KIND"}


def _covers(glob, path):
    import fnmatch
    return fnmatch.fnmatch(path.replace("*", "x"), glob)
