"""The building blocks setups are made of. Each `*_once` function does one unit of work; each `*_loop` repeats it
until STOP. A setup (see swarmlab/setups) picks which loops run and how many; a new setup can also combine the
`*_once` steps differently or define its own roles.

    work_once(lab, name, idea)     one agent session tests one idea and leaves a result card
    ideate_once(lab, name, n)      one agent session adds up to n ideas
    review_once(lab, name)         one agent session accepts or rejects proposed ideas (the critic)
    merge_ready(lab)               merge every finished idea into main (no agent)
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from . import core
from .agents import run_agent
from .core import env_int, log
from .gitops import clean, commit_files, git, ident, worktree

PKG_PARENT = str(Path(__file__).resolve().parent.parent)


class Lab:
    """Everything a role needs: the problem, its main checkout, the setup's name and options."""

    def __init__(self, problem, setup_name="classic", opts=None):
        self.problem = problem
        self.root = problem.root
        self.setup = setup_name
        self.opts = dict(opts or {})
        self.branch = problem.cfg.get("git", {}).get("branch", "main")   # the branch results are merged into

    def opt(self, key, default):
        v = self.opts.get(key, os.environ.get("SWARM_" + key.upper(), default))
        return type(default)(v) if default is not None else v

    def swarm_cmd(self):
        return "%s -m swarmlab" % sys.executable

    def agent_env(self, **extra):
        pp = os.environ.get("PYTHONPATH", "")
        return dict(extra, SWARM_PROBLEM=str(self.root), SWARM_SETUP=self.setup,
                    PYTHONPATH=PKG_PARENT + (os.pathsep + pp if pp else ""))

    def logfile(self, name):
        d = core.home() / "logs"
        d.mkdir(parents=True, exist_ok=True)
        return d / ("%s.log" % name)


def _queue_text(ideas, statuses=None):
    rows = [x for x in ideas if statuses is None or x["status"] in statuses]
    return "\n".join("- %s [%s%s] %s" % (x["id"], x["status"], (" " + x["verdict"]) if x.get("verdict") else "", x["title"])
                     for x in rows) or "(empty)"


def best_text(lab, k=5):
    """The k best scored ideas so far, for {{BEST}} in any prompt."""
    xs = core.scored(lab.problem)[:k]
    return "\n".join("- idea %d, score %s: %s. Plan: %s" % (x["id"], x["score"], x["title"], x["plan"][:300]) for x in xs) \
        or "(no scored ideas yet)"


def score_card(lab, wt, i):
    """(score, None) from the problem's score hook, or (None, why not). (None, None) when there is no hook."""
    cmd = lab.problem.command("score", id=i, card=lab.problem.card_path(i))
    if not cmd:
        return None, None
    r = subprocess.run(cmd, shell=True, cwd=str(wt), capture_output=True, text=True,
                       env=dict(os.environ, SWARM_IDEA_FILE=str(core.idea_path(i))))
    lines = r.stdout.strip().splitlines()
    try:
        if r.returncode:
            raise ValueError
        return float(lines[-1].split()[-1]), None
    except (ValueError, IndexError):
        return None, "the problem's score hook gave no number: %s" % (r.stdout + r.stderr).strip()[-300:]


def _ended_on_limit(text, secs, role, name, idea=None):
    kind, wait = core.limit_wait(text)
    if kind:
        core.record_run(role=role, name=name, idea=idea, secs=round(secs), outcome="usage-" + kind)
        core.pause(kind, wait)
    return kind


# ------------------------------------------------------------------ result cards

def read_card(lab, wt, i):
    """(card, None) if the worker left a valid result card, else (None, why not).
    The harness checks the generic rules; the problem's `check` command (its protected judge) has the last word."""
    p = lab.problem
    path = wt / p.card_path(i)
    if not path.exists():
        return None, "no result card %s" % p.card_path(i)
    try:
        card = json.load(open(path))
    except ValueError as e:
        return None, "result card is not valid JSON: %s" % e
    missing = [k for k in p.r("required") if k not in card]
    if missing:
        return None, "result card lacks %s" % ", ".join(missing)
    if card["verdict"] not in p.r("verdicts"):
        return None, "verdict %r is not one of %s" % (card["verdict"], ", ".join(p.r("verdicts")))
    if int(card["id"]) != i:
        return None, "result card is for idea %s" % card["id"]
    if card["verdict"] not in p.r("no_code"):
        for pat in p.patterns("needs", i):
            if not list(wt.glob(pat)):
                return None, "missing %s" % pat
    cmd = p.command("check", id=i, card=p.card_path(i))
    if cmd:
        r = subprocess.run(cmd, shell=True, cwd=str(wt), capture_output=True, text=True,
                           env=dict(os.environ, SWARM_IDEA_FILE=str(core.idea_path(i))))
        if r.returncode:
            return None, "the problem's judge refused the card: %s" % (r.stdout + r.stderr).strip()[-300:]
    return card, None


# ------------------------------------------------------------------ one idea

def work_once(lab, name, idea):
    """Test one claimed idea in this role's worktree. Returns the verdict, 'failed', 'retry' or 'usage'."""
    i = idea["id"]
    wt = worktree(lab.root, name, lab.branch)
    hours = lab.opt("idea_hours", 4)
    log("%s takes idea %d: %s" % (name, i, idea["title"]))
    prompt = lab.problem.fill("worker", ID=i, TITLE=idea["title"], WHY=idea["why"], PLAN=idea["plan"],
                              CLUE=idea.get("clue", ""), WORKER=name, HOURS=hours, SWARM=lab.swarm_cmd(),
                              CARD=lab.problem.card_path(i), ALLOWED=", ".join(lab.problem.patterns("allowed", i)),
                              BEST=best_text(lab), GOAL=lab.problem.r("goal"),
                              PARENTS=parents_text(lab, idea.get("parents") or []))
    code, secs, text = run_agent(prompt, wt, lab.logfile(name), lab.agent_env(SWARM_WORKER=name, SWARM_IDEA=str(i)),
                                 hours * 3600)
    card, why = read_card(lab, wt, i)
    sha = score = None
    if card and card["verdict"] not in lab.problem.r("no_code"):
        score, err = score_card(lab, wt, i)
        if err:
            card, why = None, err
    if card:
        try:
            sha = commit_files(wt, lab.problem.patterns("allowed", i), "Idea %d: %s (%s)" % (i, card["title"], card["verdict"]))
        except RuntimeError as e:
            card, why = None, "could not commit: %s" % str(e)[:200]
    if card:
        core.update(i, status="done", done_at=core.now(), verdict=card["verdict"], commit=sha, minutes=round(secs / 60),
                    score=score)
        for s in card.get("follow_ups") or []:
            core.note_suggestion(i, s)
        if card["verdict"] in lab.problem.r("alert"):
            core.alert("idea %d reports %s (%s): see %s on branch swarm/%s" % (i, card["verdict"].upper(), card["title"],
                                                                             lab.problem.card_path(i), name))
        core.record_run(role="worker", name=name, idea=i, secs=round(secs), outcome=card["verdict"], score=score)
        log("%s finished idea %d: %s%s" % (name, i, card["verdict"], "" if score is None else ", score %s" % score))
        return card["verdict"]
    clean(wt)
    if _ended_on_limit(text, secs, "worker", name, i):   # not the idea's fault: put it back as it was
        core.update(i, status="open", attempts=idea["attempts"] - 1, last_error="stopped by a usage limit after %d s" % secs)
        log("%s: idea %d stopped by a usage limit; re-queued without using an attempt" % (name, i))
        return "usage"
    retry = idea["attempts"] < lab.opt("max_attempts", 2)
    core.update(i, status="open" if retry else "failed", last_error="%s (agent exit %s after %d s)" % (why, code, secs))
    core.record_run(role="worker", name=name, idea=i, secs=round(secs), outcome="no-card")
    log("%s: idea %d not completed: %s%s" % (name, i, why, "; re-queued" if retry else "; marked failed"))
    if secs < 120:                       # the agent died at once: wait before trying again
        time.sleep(lab.opt("backoff", 300))
    return "retry" if retry else "failed"


def ideate_once(lab, name, n, status=None):
    """One session that adds up to n ideas. Returns the ids it added."""
    wt = worktree(lab.root, name, lab.branch)
    ideas = core.load_ideas()
    sug = core.home() / "suggestions.jsonl"
    prompt = lab.problem.fill("ideator", N=n, QUEUE=_queue_text(ideas), SWARM=lab.swarm_cmd(),
                              SUGGESTIONS=sug.read_text() if sug.exists() else "(none)", BEST=best_text(lab),
                              GOAL=lab.problem.r("goal"))
    before = {x["id"] for x in ideas}
    env = lab.agent_env(SWARM_WORKER=name)
    if status:
        env["SWARM_PROPOSE_STATUS"] = status
    code, secs, text = run_agent(prompt, wt, lab.logfile(name), env, 2 * 3600)
    clean(wt)
    added = sorted({x["id"] for x in core.load_ideas()} - before)
    if not _ended_on_limit(text, secs, "ideator", name):
        core.record_run(role="ideator", name=name, secs=round(secs), outcome="added %d" % len(added), ideas=added)
    log("%s added %d ideas (agent exit %s, %d s)" % (name, len(added), code, secs))
    return added


def parents_text(lab, ids):
    """Each parent's title, score, plan, result card and files, for {{PARENTS}}."""
    out = []
    for i in ids:
        try:
            x = core.get(i)
        except OSError:
            continue
        files = sorted({str(f.relative_to(lab.root)) for pat in lab.problem.patterns("allowed", i)
                        for f in lab.root.glob(pat) if f.is_file()})
        out.append("### Parent idea %d (score %s): %s\nPlan: %s\nIts files in this checkout: %s" % (
            i, x.get("score"), x["title"], x["plan"], ", ".join(files) or "(none)"))
    return "\n\n".join(out) or "(no parents)"


MUTATE_DEFAULT = Path(__file__).resolve().parent / "prompts" / "mutate.md"


def mutate_once(lab, name, parents):
    """One session that proposes ONE child idea from the given parent ideas (mutation, or crossover if two).
    Returns the ids it added (the child carries `parents`)."""
    wt = worktree(lab.root, name, lab.branch)
    p = lab.problem.prompt_path("mutate")
    template = (p if p and p.exists() else MUTATE_DEFAULT).read_text()
    fields = dict(PROBLEM=lab.problem.name, PARENTS=parents_text(lab, parents), BEST=best_text(lab), SWARM=lab.swarm_cmd(),
                  GOAL=lab.problem.r("goal"), KIND="crossover of these parents" if len(parents) > 1 else "mutation of this parent")
    for k, v in fields.items():
        template = template.replace("{{%s}}" % k, str(v))
    before = {x["id"] for x in core.load_ideas()}
    code, secs, text = run_agent(template, wt, lab.logfile(name),
                                 lab.agent_env(SWARM_WORKER=name, SWARM_PARENTS=",".join(map(str, parents))), 3600)
    clean(wt)
    added = sorted({x["id"] for x in core.load_ideas()} - before)
    if not _ended_on_limit(text, secs, "mutator", name):
        core.record_run(role="mutator", name=name, secs=round(secs), outcome="added %d" % len(added), ideas=added,
                        parents=parents)
    return added


CRITIC_DEFAULT = Path(__file__).resolve().parent / "prompts" / "critic.md"


def review_once(lab, name):
    """One critic session over every 'proposed' idea. Ideas it leaves undecided are opened (the critic may not
    block the swarm). Returns (accepted, rejected) counts."""
    todo = [x for x in core.load_ideas() if x["status"] == "proposed"]
    if not todo:
        return 0, 0
    wt = worktree(lab.root, name, lab.branch)
    p = lab.problem.prompt_path("critic")
    template = (p if p and p.exists() else CRITIC_DEFAULT).read_text()
    done = [x for x in core.load_ideas() if x["status"] in ("merged", "done", "rejected", "parked")]
    fields = dict(PROPOSED="\n\n".join("### %d. %s\nWhy: %s\nPlan: %s" % (x["id"], x["title"], x["why"], x["plan"]) for x in todo),
                  DONE=_queue_text(done), SWARM=lab.swarm_cmd(), PROBLEM=lab.problem.name, N=len(todo))
    for k, v in fields.items():
        template = template.replace("{{%s}}" % k, str(v))
    code, secs, text = run_agent(template, wt, lab.logfile(name), lab.agent_env(SWARM_WORKER=name), 3600)
    clean(wt)
    if _ended_on_limit(text, secs, "critic", name):
        return 0, 0
    acc = rej = 0
    for x in todo:
        st = core.get(x["id"])["status"]
        if st == "proposed":
            core.update(x["id"], status="open", review="not reviewed (critic left it undecided)")
            acc += 1
        elif st == "rejected":
            rej += 1
        else:
            acc += 1
    core.record_run(role="critic", name=name, secs=round(secs), outcome="accepted %d rejected %d" % (acc, rej))
    log("%s reviewed %d ideas: %d accepted, %d rejected" % (name, len(todo), acc, rej))
    return acc, rej


# ------------------------------------------------------------------ merging (no agent)

def _run(cmd, root, i):
    return subprocess.run(cmd, shell=True, cwd=str(root), capture_output=True, text=True,
                          env=dict(os.environ, SWARM_IDEA_FILE=str(core.idea_path(i))))


def merge_one(lab, idea, full_test=False):
    root, p, i = lab.root, lab.problem, idea["id"]
    head = git("rev-parse", "HEAD", cwd=root).stdout.strip()
    r = git(*ident(), "merge", "--no-ff", "--no-edit", "-q", "-m", "Swarm: merge idea %d" % i, idea["commit"], cwd=root, check=False)
    if r.returncode:
        git("merge", "--abort", cwd=root, check=False)
        core.update(i, status="conflict", last_error=(r.stdout + r.stderr).strip()[:400])
        core.alert("idea %d does not merge cleanly into main; left on its branch (commit %s)" % (i, idea["commit"][:8]))
        return False
    for name in ("test",) + (("full_test",) if full_test else ()):
        cmd = p.command(name, id=i, card=p.card_path(i))
        if not cmd:
            continue
        t = _run(cmd, root, i)
        if t.returncode:
            git("reset", "--hard", "-q", head, cwd=root)
            core.update(i, status="test-failed", last_error=(t.stdout + t.stderr)[-400:])
            core.alert("idea %d: %s fails after merging; main left unchanged" % (i, name))
            return False
    cmd = p.command("record", id=i, card=p.card_path(i))
    if cmd:
        t = _run(cmd, root, i)
        if t.returncode:
            git("reset", "--hard", "-q", head, cwd=root)
            core.update(i, status="test-failed", last_error="record: " + (t.stdout + t.stderr)[-380:])
            core.alert("idea %d: the problem's record step failed; main left unchanged" % i)
            return False
    git("add", "-A", cwd=root)
    card = json.load(open(root / p.card_path(i)))
    git(*ident(), "commit", "-q", "-m", "Swarm idea %d: %s (%s)" % (i, card["title"], card["verdict"]), cwd=root, check=False)
    core.update(i, status="merged", merged_at=core.now())
    log("merged idea %d (%s)" % (i, card["verdict"]))
    return True


def merge_ready(lab, count=0):
    root = lab.root
    dirty = git("status", "--porcelain", cwd=root).stdout.strip()
    branch = git("branch", "--show-current", cwd=root).stdout.strip()
    if dirty or branch != lab.branch:
        log("merge: main checkout is %s; not merging" % ("not clean" if dirty else "on branch " + branch))
        return count
    every = lab.opt("full_test_every", 10)
    for idea in core.load_ideas():
        if idea["status"] == "done":
            count += 1
            merge_one(lab, idea, full_test=bool(every) and count % every == 0)
    return count


# ------------------------------------------------------------------ loops

def worker_loop(lab, name, max_ideas=0, status="open"):
    log("worker %s starting" % name)
    done = 0
    while not core.stopping() and not (max_ideas and done >= max_ideas):
        if core.wait_if_paused():
            continue
        idea = core.claim(name, status=status)
        if not idea:
            time.sleep(lab.opt("idle_sleep", 120))
            continue
        try:
            if work_once(lab, name, idea) not in ("usage", "retry", "failed"):
                done += 1
        except RuntimeError as e:
            core.update(idea["id"], status="open", attempts=idea["attempts"] - 1)
            core.alert("worker %s stopped: %s" % (name, e))
            return
    log("worker %s stopping" % name)


def ideator_loop(lab, name="ideator", status=None):
    log("ideator %s starting" % name)
    while not core.stopping():
        if core.wait_if_paused():
            continue
        waiting = sum(1 for x in core.load_ideas() if x["status"] in ("open", "proposed"))
        if waiting >= lab.opt("low_water", 6):
            time.sleep(lab.opt("idle_sleep", 120))
            continue
        try:
            added = ideate_once(lab, name, lab.opt("batch", 10), status=status)
        except RuntimeError as e:
            core.alert("ideator %s stopped: %s" % (name, e))
            return
        if not added and core.paused_for() == 0:
            time.sleep(1800)
    log("ideator %s stopping" % name)


def critic_loop(lab, name="critic"):
    log("critic %s starting" % name)
    while not core.stopping():
        if core.wait_if_paused():
            continue
        if not any(x["status"] == "proposed" for x in core.load_ideas()):
            time.sleep(lab.opt("idle_sleep", 120))
            continue
        try:
            review_once(lab, name)
        except RuntimeError as e:
            core.alert("critic %s stopped: %s" % (name, e))
            return
    log("critic %s stopping" % name)


def merger_loop(lab, name="merge"):
    log("merger starting")
    count = 0
    while True:
        count = merge_ready(lab, count)
        if core.stopping():
            return
        time.sleep(lab.opt("merge_sleep", 300))
