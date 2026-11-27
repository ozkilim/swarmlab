"""Shared state: the idea queue, locks, stop and alert files, usage-limit pauses, CPU slots and the run log.

Everything lives in one directory (SWARM_HOME, default `<problem checkout>/.swarm`), so any number of processes
on one machine can share it. Nothing here knows about any particular problem.
"""
import contextlib
import fcntl
import json
import os
import re
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

STATUSES = ("proposed", "open", "claimed", "done", "merged", "failed", "conflict", "test-failed", "parked", "rejected")


def env_int(name, default):
    return int(os.environ.get(name, default))


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def log(msg):
    print("[%s] %s" % (now(), msg), flush=True)


_HOME = None


def set_home(path):
    global _HOME
    _HOME = Path(path).resolve()
    os.environ["SWARM_HOME"] = str(_HOME)


def home():
    if _HOME is not None:
        return _HOME
    h = os.environ.get("SWARM_HOME") or os.environ.get("KRYPTOS_SWARM_HOME")
    if not h:
        raise RuntimeError("SWARM_HOME is not set (run through `swarm`, or pass --problem)")
    return Path(h)


@contextlib.contextmanager
def locked():
    """One process at a time may change the queue."""
    h = home()
    h.mkdir(parents=True, exist_ok=True)
    with open(h / "lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


# ------------------------------------------------------------------ the queue

def idea_path(i):
    return home() / "ideas" / ("%04d.json" % int(i))


def load_ideas():
    d = home() / "ideas"
    return [json.load(open(p)) for p in sorted(d.glob("*.json"))] if d.exists() else []


def get(i):
    return json.load(open(idea_path(i)))


def save(idea):
    p = idea_path(idea["id"])
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(idea, indent=1, ensure_ascii=False))
    os.replace(tmp, p)


def norm(title):
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


def next_id(ideas, problem=None):
    used = [int(x["id"]) for x in ideas]
    if problem is not None:
        used.append(int(problem.cfg["ideas"].get("start_id", 1)) - 1)
        for pat in problem.cfg["ideas"].get("id_globs", []):
            for p in problem.root.glob(pat):
                m = re.match(r"\d+", p.name)
                if m:
                    used.append(int(m.group()))
    return max(used, default=0) + 1


def propose(title, why, plan, clue="", by="human", problem=None, status=None, parents=None):
    """Add an idea. Returns (id, None), or (None, reason) if it repeats a queued idea.
    New ideas are 'open' unless the setup asks for review first (SWARM_PROPOSE_STATUS=proposed)."""
    status = status or os.environ.get("SWARM_PROPOSE_STATUS", "open")
    if parents is None and os.environ.get("SWARM_PARENTS"):       # set by the evolve setup for its child ideas
        parents = [int(x) for x in os.environ["SWARM_PARENTS"].split(",") if x]
    with locked():
        ideas = load_ideas()
        for x in ideas:
            if norm(x["title"]) == norm(title):
                return None, "same title as idea %s" % x["id"]
        i = next_id(ideas, problem)
        save({"id": i, "title": title.strip(), "why": why.strip(), "plan": plan.strip(), "clue": (clue or "").strip(),
              "status": status, "proposed_by": by, "proposed_at": now(), "attempts": 0, "parents": parents or []})
        return i, None


def claim(worker, status="open", pick=None):
    """Give the lowest-numbered idea with this status to this worker (atomic). `pick` may narrow the choice."""
    with locked():
        for x in load_ideas():
            if x["status"] == status and (pick is None or pick(x)):
                x.update(status="claimed", worker=worker, claimed_at=now(), attempts=x.get("attempts", 0) + 1)
                save(x)
                return x
    return None


def scored(problem, statuses=("done", "merged")):
    """Ideas with a judge's score, best first (the population for evolutionary setups)."""
    xs = [x for x in load_ideas() if x["status"] in statuses and isinstance(x.get("score"), (int, float))]
    return sorted(xs, key=lambda x: x["score"], reverse=problem.r("goal") != "min")


def update(i, **fields):
    with locked():
        x = get(i)
        x.update(fields)
        save(x)
        return x


def alert(msg):
    with open(home() / "ALERT", "a") as f:
        f.write("[%s] %s\n" % (now(), msg))
    log("ALERT: " + msg)


def stopping():
    return (home() / "STOP").exists()


def note_suggestion(from_idea, text):
    with open(home() / "suggestions.jsonl", "a") as f:
        f.write(json.dumps({"from_idea": from_idea, "suggestion": text}, ensure_ascii=False) + "\n")


# ------------------------------------------------------------------ usage limits and login failures

LIMIT_RE = re.compile(r"hit your [\w-]+ limit|reached your [\w-]+ limit|usage limit (?:was |has been )?reached", re.I)
AUTH_RE = re.compile(r"Failed to authenticate|OAuth access token is invalid|Please run /login|Invalid API key", re.I)
RESET_RE = re.compile(r"resets\s+(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*(?:\(([\w/+-]+)\))?", re.I)


def limit_wait(text, at=None):
    """Did this session end on a usage limit or a login failure? Returns (kind, seconds to wait) or (None, 0).
    A limit that names its reset time ("resets 7pm (Europe/Budapest)") waits until 3 minutes after it; otherwise 30 min."""
    tail = text[-4000:]
    if AUTH_RE.search(tail):
        return "login", 1800
    if not LIMIT_RE.search(tail):
        return None, 0
    m = RESET_RE.search(tail)
    if not m:
        return "limit", 1800
    hour, minute, ampm, zone = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower(), m.group(4)
    if ampm == "pm" and hour < 12:
        hour += 12
    if ampm == "am" and hour == 12:
        hour = 0
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(zone) if zone else timezone.utc
    except Exception:
        return "limit", 1800
    cur = (at or datetime.now(timezone.utc)).astimezone(tz)
    reset = cur.replace(hour=hour % 24, minute=minute, second=0, microsecond=0)
    if reset <= cur:
        reset = reset.fromtimestamp(reset.timestamp() + 86400, tz)
    return "limit", int((reset - cur).total_seconds()) + 180


def paused_for():
    """Seconds left before any role may start a new agent session (shared by all roles)."""
    try:
        return max(0, int(float((home() / "limit_until").read_text().split()[0]) - time.time()))
    except (OSError, ValueError, IndexError):
        return 0


def pause(kind, secs):
    """Hold every role until the limit resets (keeps the later time if one is already set)."""
    until = max(time.time() + secs, time.time() + paused_for())
    with locked():
        (home() / "limit_until").write_text("%d %s\n" % (until, kind))
    log("usage %s: no new sessions until %s" % (kind, datetime.fromtimestamp(until, timezone.utc).strftime("%Y-%m-%dT%H:%MZ")))
    if kind == "login":
        alert("agent login failed: log in again, the swarm retries every 30 min")


def wait_if_paused():
    """Sleep in short steps while a usage pause is on. Returns True if it slept."""
    left = paused_for()
    if not left:
        return False
    time.sleep(min(left, 300))
    return True


# ------------------------------------------------------------------ CPU slots

def run_in_slot(cmd):
    """Run cmd while holding one of SWARM_SLOTS locks, so heavy searches do not pile up on the cores."""
    d = home() / "slots"
    d.mkdir(parents=True, exist_ok=True)
    n = env_int("SWARM_SLOTS", 1)
    while True:
        for k in range(n):
            f = open(d / ("%d.lock" % k), "w")
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                f.close()
                continue
            try:
                return subprocess.call(cmd)
            finally:
                fcntl.flock(f, fcntl.LOCK_UN)
                f.close()
        time.sleep(5)


# ------------------------------------------------------------------ the run log (for comparing setups)

def record_run(**fields):
    """One line per agent session: which setup and role, how long, how it ended. `swarm report` reads it."""
    fields = dict({"t": now(), "setup": os.environ.get("SWARM_SETUP", "?"), "agent": os.environ.get("SWARM_AGENT_NAME", "")},
                  **fields)
    with open(home() / "runs.jsonl", "a") as f:
        f.write(json.dumps(fields, ensure_ascii=False) + "\n")


def load_runs():
    p = home() / "runs.jsonl"
    if not p.exists():
        return []
    out = []
    for line in p.read_text().splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out
