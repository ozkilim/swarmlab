"""The building blocks setups are made of.

    session(lab, name, kind, ...)   ONE agent session: worktree, prompt, run, usage-limit check. Everything below
                                    uses it; a new role usually needs only this.
    work_once(lab, name, idea)      a worker tests one idea and leaves a result card, which the judge checks
    ideate_once(lab, name, n)       an ideator adds up to n ideas
    mutate_once(lab, name, parents) proposes one child of the parent ideas (evolutionary setups)
    review_once(lab, name)          a critic accepts or rejects every proposed idea
    merge_ready(lab)                merges finished ideas into main (no agent)
    loop(lab, name, step)           repeats step() until STOP, waiting out usage limits

and the roles the built-in setups use: worker, ideator, critic, merger.
"""
import json
import sys
import time

from . import core
from .agents import cost, pythonpath, run_agent
from .core import log
from .gitops import clean, commit_files, git, worktree


class Lab:
    """Everything a role needs: the problem, its main checkout, the setup's name and its options."""

    def __init__(self, problem, setup="classic", opts=None):
        self.problem, self.root, self.setup = problem, problem.root, setup
        self.opts = dict(opts or {})
        self.branch = problem.cfg["git"]["branch"]        # results are merged into this branch

    def opt(self, key, default):
        """A setup option (`swarm up --set key=value`), converted to the default's type."""
        return type(default)(self.opts.get(key, default))


class Session:
    def __init__(self, wt, code, secs, text, limited, spent):
        self.wt, self.code, self.secs, self.text, self.limited = wt, code, secs, text, limited
        self.log = dict(secs=round(secs), **spent)       # what the run log records about this session


# Appended to every prompt: a session pays for its whole context again on every turn, so what it reads and
# prints is what it costs.
THRIFT = """

Cost: every turn of this session re-reads everything so far, so keep the context small. Read only the files and
line ranges you need, and never the same file twice. Cut long command output (`| tail -20`, `| head`, grep).
Batch shell steps into one command. Stop as soon as your task is done: no summaries, no extra checks."""


def session(lab, name, kind, fields, env=None, hours=1, idea=None, keep=False):
    """Run one agent session of this kind (worker, ideator, critic, mutate, or any prompt the problem or the
    harness has) in this role's worktree. A session that ended on a usage limit pauses every role.
    The worktree is cleaned afterwards unless `keep` (a worker's files are still needed)."""
    p = lab.problem
    wt = worktree(lab.root, name, lab.branch)
    prompt = p.fill(kind, PROBLEM=p.name, SWARM="%s -m swarmlab" % sys.executable, GOAL=p.r("goal"),
                    BEST=best_text(lab), **fields) + THRIFT
    env = dict(env or {}, SWARM_WORKER=name, SWARM_PROBLEM=str(lab.root), SWARM_SETUP=lab.setup, PYTHONPATH=pythonpath())
    d = core.home() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    agent = lab.opts.get(kind + "_agent")                # e.g. --set worker_agent=haiku --set ideator_agent=opus
    if kind.startswith("ideator."):                      # a panel member: its own agent from swarm.toml, if it has one
        agent = agent or p.ideators().get(kind[8:], {}).get("agent") or lab.opts.get("ideator_agent")
    code, secs, output = run_agent(prompt, wt, d / ("%s.log" % name), env, hours * 3600, agent)
    text, spent = cost(output)
    if not keep:
        clean(wt)
    usage, wait = core.limit_wait(text)
    if usage:
        core.record_run(role=kind, name=name, idea=idea, outcome="usage-" + usage, secs=round(secs), **spent)
        core.pause(usage, wait)
    return Session(wt, code, secs, text, usage, spent)


def best_text(lab, k=5):
    """The k best scored ideas so far, for {{BEST}}."""
    return "\n".join("- idea %d, score %s: %s. Plan: %s" % (x["id"], x["score"], x["title"], x["plan"][:300])
                     for x in core.scored(lab.problem)[:k]) or "(no scored ideas yet)"


def queue_text(ideas):
    return "\n".join("- %s [%s%s] %s" % (x["id"], x["status"], " " + x["verdict"] if x.get("verdict") else "", x["title"])
                     for x in ideas) or "(empty)"


def parents_text(lab, ids):
    """Each parent's title, score, plan and files, for {{PARENTS}}."""
    out = []
    for i in ids:
        x = core.get(i)
        files = sorted({str(f.relative_to(lab.root)) for pat in lab.problem.patterns("allowed", i)
                        for f in lab.root.glob(pat) if f.is_file()})
        out.append("### Parent idea %d (score %s): %s\nPlan: %s\nIts files in this checkout: %s" % (
            i, x.get("score"), x["title"], x["plan"], ", ".join(files) or "(none)"))
    return "\n\n".join(out) or "(no parents)"


# ------------------------------------------------------------------ one idea

def judge(lab, wt, i):
    """(card, score, None) if the worker left a valid result card, else (None, None, why not).
    The harness checks the generic rules; the problem's check and score hooks (its judge) have the last word."""
    p = lab.problem
    path = wt / p.card_path(i)
    try:
        card = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        return None, None, "no valid result card %s (%s)" % (p.card_path(i), e)
    missing = [k for k in p.r("required") if k not in card]
    if missing:
        return None, None, "result card lacks %s" % ", ".join(missing)
    if card["verdict"] not in p.r("verdicts"):
        return None, None, "verdict %r is not one of %s" % (card["verdict"], ", ".join(p.r("verdicts")))
    if int(card["id"]) != i:
        return None, None, "result card is for idea %s" % card["id"]
    if card["verdict"] in p.r("no_code"):
        return card, None, None
    for pat in p.patterns("needs", i):
        if next(wt.glob(pat), None) is None:
            return None, None, "missing %s" % pat
    r = p.hook("check", wt, i, core.idea_path(i))
    if r and r.returncode:
        return None, None, "the problem's judge refused the card: %s" % (r.stdout + r.stderr).strip()[-300:]
    r = p.hook("score", wt, i, core.idea_path(i))
    if r is None:
        return card, None, None
    try:
        if r.returncode == 0:
            return card, float(r.stdout.split()[-1]), None
    except (ValueError, IndexError):
        pass
    return None, None, "the problem's score hook gave no number: %s" % (r.stdout + r.stderr).strip()[-300:]


def work_once(lab, name, idea):
    """Test one claimed idea. Returns the verdict, or 'usage', 'retry' or 'failed'."""
    i, p = idea["id"], lab.problem
    hours = lab.opt("idea_hours", 4)
    log("%s takes idea %d: %s" % (name, i, idea["title"]))
    try:
        s = session(lab, name, "worker", dict(
            ID=i, TITLE=idea["title"], WHY=idea["why"], PLAN=idea["plan"], CLUE=idea.get("clue", ""), WORKER=name,
            HOURS=hours, CARD=p.card_path(i), ALLOWED=", ".join(p.patterns("allowed", i)),
            PARENTS=parents_text(lab, idea.get("parents") or [])), {"SWARM_IDEA": str(i)}, hours, i, keep=True)
    except RuntimeError as e:                       # no usable worktree: give the idea back, then stop this role
        core.requeue(idea, str(e)[:300])
        raise
    card, score, why = judge(lab, s.wt, i)
    if card:
        try:
            sha = commit_files(s.wt, p.patterns("allowed", i), "Idea %d: %s (%s)" % (i, card["title"], card["verdict"]))
        except RuntimeError as e:
            card, why = None, "could not commit: %s" % str(e)[:200]
    if card:
        core.update(i, status="done", done_at=core.now(), verdict=card["verdict"], commit=sha,
                    minutes=round(s.secs / 60), score=score)
        for text in card.get("follow_ups") or []:
            core.note_suggestion(i, text)
        if card["verdict"] in p.r("alert"):
            core.alert("idea %d reports %s (%s): see %s on branch swarm/%s" % (
                i, card["verdict"].upper(), card["title"], p.card_path(i), name))
        core.record_run(role="worker", name=name, idea=i, outcome=card["verdict"], score=score, **s.log)
        log("%s finished idea %d: %s%s" % (name, i, card["verdict"], "" if score is None else ", score %g" % score))
        return card["verdict"]
    clean(s.wt)
    if s.limited:                                   # not the idea's fault: put it back as it was
        core.requeue(idea, "stopped by a usage limit after %d s" % s.secs)
        return "usage"
    retry = idea["attempts"] < lab.opt("max_attempts", 2)
    core.update(i, status="open" if retry else "failed", last_error="%s (agent exit %s after %d s)" % (why, s.code, s.secs))
    core.record_run(role="worker", name=name, idea=i, outcome="no-card", **s.log)
    log("%s: idea %d not completed: %s%s" % (name, i, why, "; re-queued" if retry else "; marked failed"))
    if s.secs < 120:                                # the agent died at once: wait before trying again
        time.sleep(lab.opt("backoff", 300))
    return "retry" if retry else "failed"


def propose_session(lab, name, kind, fields, propose=None):
    """A session whose agent adds ideas with `swarm propose` (defaults for them in `propose`). Returns their ids."""
    before = core.max_id()
    s = session(lab, name, kind, fields, {"SWARM_PROPOSE": json.dumps(propose or {})}, hours=2)
    added = list(range(before + 1, core.max_id() + 1))
    if not s.limited:
        core.record_run(role=kind, name=name, outcome="added %d" % len(added), ideas=added, **s.log,
                        **({"parents": propose["parents"]} if propose and "parents" in propose else {}))
    log("%s added %d ideas (agent exit %s, %d s)" % (name, len(added), s.code, s.secs))
    return added


def ideate_once(lab, name, n, status=None, kind="ideator"):
    """One ideator session that adds up to n ideas (as `status`, default open). Returns the ids it added.
    `kind` picks the prompt: "ideator", or "ideator.NAME" for a member of the problem's panel."""
    sug = core.home() / "suggestions.jsonl"
    return propose_session(lab, name, kind, dict(
        N=n, QUEUE=queue_text(core.load_ideas()),
        SUGGESTIONS="\n".join(sug.read_text().splitlines()[-50:]) if sug.exists() else "(none)"),
        {"status": status} if status else None)


def panel_round(lab, status=None):
    """One session of every ideator in the problem's panel ([ideators.NAME]), one after another, each in its own
    worktree and under its own name (so every idea records who proposed it). Returns the ids added."""
    added = []
    for n, c in lab.problem.ideators().items():
        if core.stopping() or core.paused_for():
            break
        added += ideate_once(lab, n, int(c.get("batch", lab.opt("batch", 3))), status, "ideator." + n)
    return added


def mutate_once(lab, name, parents):
    """One session that proposes ONE child of the parent ideas (mutation, or crossover of two). Returns its id(s)."""
    kind = "crossover of these parents" if len(parents) > 1 else "mutation of this parent"
    return propose_session(lab, name, "mutate", dict(PARENTS=parents_text(lab, parents), KIND=kind),
                           {"parents": parents})


def review_once(lab, name):
    """One critic session over every proposed idea. Ideas it leaves undecided are opened (a critic may not block
    the swarm). Returns (accepted, rejected)."""
    ideas = core.load_ideas()
    todo = [x for x in ideas if x["status"] == "proposed"]
    if not todo:
        return 0, 0
    done = [x for x in ideas if x["status"] in ("merged", "done", "rejected", "parked")]
    s = session(lab, name, "critic", dict(N=len(todo), DONE=queue_text(done), PROPOSED="\n\n".join(
        "### %d. %s\nWhy: %s\nPlan: %s" % (x["id"], x["title"], x["why"], x["plan"]) for x in todo)))
    if s.limited:
        return 0, 0
    rejected = 0
    for x in todo:
        status = core.get(x["id"])["status"]
        rejected += status == "rejected"
        if status == "proposed":
            core.update(x["id"], status="open", review="not reviewed (critic left it undecided)")
    accepted = len(todo) - rejected
    core.record_run(role="critic", name=name, outcome="accepted %d rejected %d" % (accepted, rejected), **s.log)
    log("%s reviewed %d ideas: %d accepted, %d rejected" % (name, len(todo), accepted, rejected))
    return accepted, rejected


# ------------------------------------------------------------------ merging (no agent)

def merge_one(lab, idea, full_test=False):
    root, p, i = lab.root, lab.problem, idea["id"]
    head = git("rev-parse", "HEAD", cwd=root).stdout.strip()
    r = git("merge", "--no-ff", "--no-edit", "-q", "-m", "Swarm: merge idea %d" % i, idea["commit"], cwd=root, check=False)
    if r.returncode:
        git("merge", "--abort", cwd=root, check=False)
        core.update(i, status="conflict", last_error=(r.stdout + r.stderr).strip()[:400])
        core.alert("idea %d does not merge cleanly into main; left on its branch (commit %s)" % (i, idea["commit"][:8]))
        return False
    for hook in ("test", "full_test", "record") if full_test else ("test", "record"):
        t = p.hook(hook, root, i, core.idea_path(i))
        if t and t.returncode:
            git("reset", "--hard", "-q", head, cwd=root)
            core.update(i, status="test-failed", last_error="%s: %s" % (hook, (t.stdout + t.stderr)[-400:]))
            core.alert("idea %d: the %s hook fails after merging; main left unchanged" % (i, hook))
            return False
    card = json.loads((root / p.card_path(i)).read_text())
    git("add", "-A", cwd=root)
    git("commit", "-q", "-m", "Swarm idea %d: %s (%s)" % (i, card["title"], card["verdict"]), cwd=root, check=False)
    core.update(i, status="merged", merged_at=core.now())
    log("merged idea %d (%s)" % (i, card["verdict"]))
    return True


def merge_ready(lab, count=0):
    """Merge every finished idea into main, if main is clean and checked out. Returns the running merge count."""
    ready = [x for x in core.load_ideas() if x["status"] == "done"]
    if not ready:
        return count
    status = git("status", "--porcelain", "--branch", cwd=lab.root).stdout.splitlines()
    branch = status[0][3:].split("...")[0]
    if len(status) > 1 or branch != lab.branch:
        log("merge: main checkout is %s; not merging" % ("not clean" if len(status) > 1 else "on branch " + branch))
        return count
    every = lab.opt("full_test_every", 10)
    for idea in ready:
        count += 1
        merge_one(lab, idea, full_test=bool(every) and count % every == 0)
    return count


# ------------------------------------------------------------------ loops and the built-in roles

def loop(lab, name, step):
    """Repeat step() until STOP, waiting out usage pauses. step() returns False when there was nothing to do
    (then the loop sleeps idle_sleep seconds). A RuntimeError (e.g. a broken worktree) stops the role with an alert."""
    log("%s starting" % name)
    while not core.stopping():
        if core.wait_if_paused():
            continue
        try:
            busy = step()
        except RuntimeError as e:
            core.alert("%s stopped: %s" % (name, e))
            return
        if not busy:
            time.sleep(lab.opt("idle_sleep", 120))
    log("%s stopping" % name)


def claim_and_work(lab, name, propose=None):
    """Take an open idea (or, if none and `propose` is given, call propose() and take what it added) and test it."""
    idea = core.claim(name)
    if not idea and propose:
        added = propose()
        idea = core.claim(name, pick=lambda x: x["id"] in added) if added else None
    if not idea:
        return False
    work_once(lab, name, idea)
    return True


def worker(lab, name):
    loop(lab, name, lambda: claim_and_work(lab, name))


def ideator(lab, name, status=None):
    def step():
        if sum(x["status"] in ("open", "proposed") for x in core.load_ideas()) >= lab.opt("low_water", 6):
            return False
        if not ideate_once(lab, name, lab.opt("batch", 10), status) and not core.paused_for():
            time.sleep(1800)                        # a session that adds nothing: wait longer before the next
        return True
    loop(lab, name, step)


def panel(lab, name, status=None):
    """The problem's panel of ideators: a full round whenever the queue runs low, so each round has the same share
    from every member. A problem without a panel gets the plain ideator."""
    if not lab.problem.ideators():
        return ideator(lab, name, status)

    def step():
        if sum(x["status"] in ("open", "proposed") for x in core.load_ideas()) >= lab.opt("low_water", 6):
            return False
        if not panel_round(lab, status) and not core.paused_for():
            time.sleep(1800)
        return True
    loop(lab, name, step)


def critic(lab, name):
    loop(lab, name, lambda: review_once(lab, name) != (0, 0))


def merger(lab, name="merge"):
    log("merger starting")
    count = 0
    while True:
        count = merge_ready(lab, count)
        if core.stopping():
            return
        time.sleep(lab.opt("merge_sleep", 300))
