"""Shared state: the idea queue, stop and alert files, usage-limit pauses, CPU slots and the run log.

Everything lives in one directory (SWARM_HOME, default `<problem checkout>/.swarm`), so any number of processes
on one machine can share it. Nothing here knows about any particular problem or setup.

An idea is one JSON file, .swarm/ideas/NNNN.json: id, title, why, plan, clue, status, attempts, parents, and
whatever the roles add (worker, verdict, score, commit, last_error ...). Status moves
proposed -> open -> claimed -> done -> merged, or ends in failed, conflict, test-failed, parked or rejected.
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


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def log(msg):
    print("[%s] %s" % (now(), msg), flush=True)


def set_home(path):
    os.environ["SWARM_HOME"] = str(Path(path).resolve())


def home():
    if not os.environ.get("SWARM_HOME"):
        raise RuntimeError("SWARM_HOME is not set (run through `swarm`, or pass --problem)")
    return Path(os.environ["SWARM_HOME"])


@contextlib.contextmanager
def locked():
    """One process at a time may change the queue."""
    home().mkdir(parents=True, exist_ok=True)
    with open(home() / "lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield                                   # closing the file releases the lock


# ------------------------------------------------------------------ the queue

def idea_path(i):
    return home() / "ideas" / ("%04d.json" % int(i))


def _files():
    return sorted((home() / "ideas").glob("*.json"))


def _read(p):
    return json.loads(p.read_text())


def load_ideas():
    return [_read(p) for p in _files()]


def get(i):
    return _read(idea_path(i))


def max_id():
    return max((int(p.stem) for p in _files()), default=0)


def save(idea):
    p = idea_path(idea["id"])
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(idea, indent=1, ensure_ascii=False))
    os.replace(tmp, p)


def norm(title):
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


def propose(title, why, plan, clue="", by="human", problem=None, status=None, parents=None):
    """Add an idea. Returns (id, None), or (None, reason) if it repeats a queued title.
    A setup can set defaults for the ideas its agents propose through SWARM_PROPOSE, a JSON object such as
    {"status": "proposed"} (the critic setup) or {"parents": [3, 5]} (the evolve setup)."""
    defaults = json.loads(os.environ.get("SWARM_PROPOSE") or "{}")
    with locked():
        ideas = load_ideas()
        for x in ideas:
            if norm(x["title"]) == norm(title):
                return None, "same title as idea %s" % x["id"]
        used = [max_id()]
        if problem is not None:
            used.append(int(problem.cfg["ideas"]["start_id"]) - 1)
            used += [int(m.group()) for pat in problem.cfg["ideas"]["id_globs"] for p in problem.root.glob(pat)
                     for m in [re.match(r"\d+", p.name)] if m]
        i = max(used) + 1
        save({"id": i, "title": title.strip(), "why": why.strip(), "plan": plan.strip(), "clue": (clue or "").strip(),
              "status": status or defaults.get("status", "open"), "proposed_by": by, "proposed_at": now(),
              "attempts": 0, "parents": parents or defaults.get("parents", [])})
        return i, None


def claim(worker, status="open", pick=None):
    """Give the lowest-numbered idea with this status (and passing `pick`) to this worker."""
    with locked():
        for p in _files():
            x = _read(p)
            if x["status"] == status and (pick is None or pick(x)):
                x.update(status="claimed", worker=worker, claimed_at=now(), attempts=x.get("attempts", 0) + 1)
                save(x)
                return x
    return None


def update(i, **fields):
    with locked():
        x = get(i)
        x.update(fields)
        save(x)
        return x


def requeue(idea, error):
    """Put a claimed idea back in the queue without using up one of its attempts."""
    return update(idea["id"], status="open", attempts=max(0, idea.get("attempts", 1) - 1), last_error=error)


def scored(problem, statuses=("done", "merged")):
    """Ideas with a judge's score, best first: the population for evolutionary setups."""
    xs = [x for x in load_ideas() if x["status"] in statuses and isinstance(x.get("score"), (int, float))]
    return sorted(xs, key=lambda x: x["score"], reverse=problem.r("goal") != "min")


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
    hour = hour % 12 + (12 if ampm == "pm" else 0) if ampm else hour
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
    until = time.time() + max(secs, paused_for())
    with locked():
        (home() / "limit_until").write_text("%d %s\n" % (until, kind))
    log("usage %s: no new sessions until %s" % (kind, datetime.fromtimestamp(until, timezone.utc).strftime("%Y-%m-%dT%H:%MZ")))
    if kind == "login":
        alert("agent login failed: log in again, the swarm retries every 30 min")


def wait_if_paused():
    """Sleep in short steps while a usage pause is on. Returns True if it slept."""
    left = paused_for()
    if left:
        time.sleep(min(left, 300))
    return bool(left)


# ------------------------------------------------------------------ CPU slots

def run_in_slot(cmd):
    """Run cmd while holding one of SWARM_SLOTS locks, so heavy searches do not pile up on the cores."""
    d = home() / "slots"
    d.mkdir(parents=True, exist_ok=True)
    while True:
        for k in range(int(os.environ.get("SWARM_SLOTS", 1))):
            with open(d / ("%d.lock" % k), "w") as f:
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    continue
                return subprocess.call(cmd)
        time.sleep(5)


# ------------------------------------------------------------------ the run log (for comparing setups)

def record_run(**fields):
    """One line per agent session (or event): which setup and role, how long, how it ended. `swarm report` reads it."""
    fields = dict(t=now(), setup=os.environ.get("SWARM_SETUP", "?"), agent=os.environ.get("SWARM_AGENT_NAME", ""), **fields)
    with open(home() / "runs.jsonl", "a") as f:
        f.write(json.dumps(fields, ensure_ascii=False) + "\n")


def load_runs():
    p = home() / "runs.jsonl"
    rows = []
    for line in (p.read_text().splitlines() if p.exists() else []):
        with contextlib.suppress(ValueError):
            rows.append(json.loads(line))
    return rows
