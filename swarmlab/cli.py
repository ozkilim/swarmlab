"""swarm: run many headless agent sessions on one problem repository, with a pluggable setup.

  swarm --problem PATH init                      create .swarm/ and load the problem's seed ideas
  swarm up --setup classic --workers 3 --agent fable [--slots 2] [--set low_water=12]
  swarm status | report | setups                 queue, comparison of setups by the run log, built-in setups
  swarm down [--now]                             stop after the current session (or kill now)
  swarm merge [--loop]                           merge finished ideas into main
  swarm propose --title .. --why .. --plan .. [--clue ..]
  swarm review ID --accept|--reject --reason ..  (the critic's command)
  swarm reopen [--all] | slot -- CMD | selftest
  swarm new PATH --kind research|optimize        make a new problem repository from a template
  swarm doctor                                   check that a problem repository is wired up correctly
  swarm role ROLE NAME                           run one role in the foreground (what `up` starts)

The problem is the git repository at --problem (default: $SWARM_PROBLEM, else the current directory); it must have
a swarm.toml. State lives in $SWARM_HOME (default <problem>/.swarm).
"""
import argparse
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

from . import agents, core, gitops, roles, scaffold, setups
from .manifest import Problem

PKG_PARENT = str(Path(__file__).resolve().parent.parent)


def find_problem(arg):
    start = Path(arg or os.environ.get("SWARM_PROBLEM") or os.getcwd()).resolve()
    root = gitops.main_root(start)
    p = Problem(root)
    core.set_home(os.environ.get("SWARM_HOME") or root / ".swarm")
    g = p.cfg.get("git", {})
    if g.get("name") and g.get("email"):
        gitops.GIT_ID[:] = ["-c", "user.name=" + g["name"], "-c", "user.email=" + g["email"]]
    return p


def setup_state():
    f = core.home() / "setup.json"
    return json.load(open(f)) if f.exists() else {"setup": "classic", "opts": {}}


def cmd_init(p, a):
    h = core.home()
    for d in ("ideas", "logs", "slots", "wt"):
        (h / d).mkdir(parents=True, exist_ok=True)
    try:                                           # keep the state directory out of git
        rel = h.relative_to(p.root)
        excl = p.root / ".git" / "info" / "exclude"
        excl.parent.mkdir(parents=True, exist_ok=True)
        lines = excl.read_text().splitlines() if excl.exists() else []
        if "/%s/" % rel not in lines:
            excl.write_text("\n".join(lines + ["/%s/" % rel]) + "\n")
    except ValueError:
        pass
    seed = p.cfg["ideas"].get("seed")
    if seed and not core.load_ideas():
        for s in json.load(open(p.root / seed)):
            i, why = core.propose(s["title"], s["why"], s["plan"], s.get("clue", ""), by="seed", problem=p, status="open")
            print("seeded idea %s: %s" % (i, s["title"]) if i else "skipped: %s" % why)
    print("problem %s at %s; swarm home %s" % (p.name, p.root, h))


def spawn(p, role, name):
    h = core.home()
    out = open(h / "logs" / (name + ".out"), "a")
    env = dict(os.environ, PYTHONPATH=PKG_PARENT + (os.pathsep + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else ""))
    proc = subprocess.Popen([sys.executable, "-m", "swarmlab", "--problem", str(p.root), "role", role, name],
                            cwd=str(p.root), stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                            start_new_session=True, env=env)
    with open(h / "pids", "a") as f:
        f.write("%d %s\n" % (proc.pid, name))
    print("started %s as %s (pid %d)" % (name, role, proc.pid))


def parse_sets(items):
    opts = {}
    for it in items or []:
        k, sep, v = it.partition("=")
        if not sep:
            raise SystemExit("--set needs key=value, got %r" % it)
        opts[k.strip()] = v.strip()
    return opts


def cmd_up(p, a):
    cmd_init(p, a)
    h = core.home()
    for f in ("STOP", "pids"):
        if (h / f).exists():
            (h / f).unlink()
    mod = setups.load(a.setup)
    opts = dict(parse_sets(a.set), workers=a.workers)
    name, cmd = agents.resolve(a.agent)
    state = {"setup": a.setup, "setup_name": mod.NAME, "opts": opts, "agent": name, "agent_cmd": cmd,
             "slots": a.slots, "started": core.now()}
    (h / "setup.json").write_text(json.dumps(state, indent=1))
    os.environ.update(SWARM_SLOTS=str(a.slots), SWARM_AGENT=" ".join(cmd), SWARM_AGENT_NAME=name, SWARM_SETUP=mod.NAME)
    with open(h / "runs.jsonl", "a") as f:
        f.write(json.dumps({"t": core.now(), "event": "up", "setup": mod.NAME, "opts": opts, "agent": name}) + "\n")
    for name_, role in mod.processes(opts):
        spawn(p, role, name_)
    print("setup %s, agent %s; logs in %s/logs; stop with: swarm down" % (mod.NAME, name, h))


def cmd_role(p, a):
    st = setup_state()
    mod = setups.load(st["setup"])
    if a.role not in mod.ROLES:
        raise SystemExit("setup %s has no role %r (has: %s)" % (mod.NAME, a.role, ", ".join(mod.ROLES)))
    os.environ.setdefault("SWARM_SETUP", mod.NAME)
    if st.get("agent_cmd"):
        os.environ.setdefault("SWARM_AGENT", " ".join(st["agent_cmd"]))
        os.environ.setdefault("SWARM_AGENT_NAME", st.get("agent", ""))
    lab = roles.Lab(p, mod.NAME, st.get("opts"))

    def on_term(signum, frame):              # `swarm down --now`: take the running agent session down with us
        agents.kill_current()
        for x in core.load_ideas():          # its idea goes back in the queue without using an attempt
            if x["status"] == "claimed" and x.get("worker") == a.name:
                x.update(status="open", attempts=max(0, x.get("attempts", 1) - 1), last_error="stopped by swarm down --now")
                core.save(x)                 # no lock: the handler may have interrupted a locked section
        os._exit(1)
    signal.signal(signal.SIGTERM, on_term)
    return mod.ROLES[a.role](lab, a.name)


def cmd_status(p, a):
    ideas = core.load_ideas()
    counts = {}
    for x in ideas:
        counts[x["status"]] = counts.get(x["status"], 0) + 1
    st = setup_state()
    print("problem %s   setup %s   agent %s%s" % (p.name, st.get("setup_name", st.get("setup")), st.get("agent", "?"),
                                                "   (STOP requested)" if core.stopping() else ""))
    print("ideas: " + (", ".join("%d %s" % (v, k) for k, v in sorted(counts.items())) or "none"))
    left = core.paused_for()
    if left:
        print("PAUSED for a usage limit: about %d min left" % (left // 60 + 1))
    show = ideas if a.all else [x for x in ideas if x["status"] not in ("merged", "parked", "rejected")]
    for x in show:
        extra = x.get("worker", "")
        if x["status"] in ("done", "merged"):
            extra += "  %s  %s min" % (x.get("verdict", ""), x.get("minutes", "?"))
        if x.get("last_error") and x["status"] not in ("done", "merged"):
            extra += "  !! " + x["last_error"][:90]
        print("  %4d  %-11s %-62s %s" % (x["id"], x["status"], x["title"][:62], extra))
    if not a.all and len(show) < len(ideas):
        print("  (%d merged/parked/rejected not shown; --all shows them)" % (len(ideas) - len(show)))
    al = core.home() / "ALERT"
    if al.exists():
        print("\nALERTS:\n" + "\n".join(al.read_text().splitlines()[-10:]))


def cmd_report(p, a):
    """Compare setups by what they produced per agent-hour, from the run log."""
    runs = [r for r in core.load_runs() if "role" in r]
    if not runs:
        print("no agent sessions logged yet")
        return
    alert_v = set(p.r("alert"))
    by = {}
    for r in runs:
        by.setdefault(r.get("setup", "?"), []).append(r)
    print("%-10s %8s %8s %8s %8s %8s %9s %10s  %s" % ("setup", "sessions", "agent-h", "ideas+", "results", "no-card",
                                                      "h/result", "best", "verdicts"))
    for s, rs in sorted(by.items()):
        hours = sum(r.get("secs", 0) for r in rs) / 3600
        res = [r for r in rs if r["role"] == "worker" and r["outcome"] in p.r("verdicts")]
        nocard = sum(1 for r in rs if r["outcome"] == "no-card")
        added = sum(len(r.get("ideas") or []) for r in rs if r["role"] in ("ideator", "mutator"))
        v = {}
        for r in res:
            v[r["outcome"]] = v.get(r["outcome"], 0) + 1
        hits = [r for r in res if r["outcome"] in alert_v]
        best = None
        for r in res:
            if isinstance(r.get("score"), (int, float)) and (best is None or p.better(r["score"], best)):
                best = r["score"]
        print("%-10s %8d %8.1f %8d %8d %8d %9s %10s  %s%s" % (
            s, len(rs), hours, added, len(res), nocard, "%.2f" % (hours / len(res)) if res else "-",
            "-" if best is None else "%g" % best,
            ", ".join("%d %s" % (n, k) for k, n in sorted(v.items())),
            ("   FIRST %s at %s" % (hits[0]["outcome"], hits[0]["t"])) if hits else ""))
    limits = sum(1 for r in runs if r["outcome"].startswith("usage-"))
    if limits:
        print("\n%d sessions ended on a usage limit (not counted against any idea)" % limits)


def cmd_down(p, a):
    h = core.home()
    (h / "STOP").write_text(core.now() + "\n")
    print("STOP written: each role finishes what it is doing, then exits.")
    if a.now and (h / "pids").exists():
        for line in (h / "pids").read_text().split("\n"):
            if line.strip():
                try:
                    os.killpg(int(line.split()[0]), signal.SIGTERM)
                except (ProcessLookupError, PermissionError):
                    pass
        print("all swarm processes signalled; ideas left 'claimed' can be re-opened with: swarm reopen")


def cmd_merge(p, a):
    lab = roles.Lab(p, setup_state().get("setup_name", "classic"), setup_state().get("opts"))
    if a.loop:
        return roles.merger_loop(lab)
    roles.merge_ready(lab)


def cmd_propose(p, a):
    i, why = core.propose(a.title, a.why, a.plan, a.clue or "", by=os.environ.get("SWARM_WORKER", "human"), problem=p,
                          parents=a.parent)
    print("added idea %d" % i if i else "not added: %s" % why)
    return 0 if i else 1


def cmd_review(p, a):
    if a.accept == a.reject:
        raise SystemExit("give exactly one of --accept / --reject")
    x = core.get(a.id)
    if x["status"] != "proposed":
        print("idea %d is %s, not proposed; unchanged" % (a.id, x["status"]))
        return 1
    core.update(a.id, status="open" if a.accept else "rejected", review=a.reason or "",
                reviewed_by=os.environ.get("SWARM_WORKER", "human"))
    print("idea %d %s" % (a.id, "accepted" if a.accept else "rejected"))


def cmd_reopen(p, a):
    for x in core.load_ideas():
        if x["status"] in (("claimed", "failed", "conflict", "test-failed") if a.all else ("claimed",)):
            core.update(x["id"], status="open")
            print("re-opened idea %d" % x["id"])


def cmd_setups(p, a):
    for n in setups.BUILTIN:
        m = setups.load(n)
        print("%-8s %s" % (n, m.HELP))


def cmd_selftest(p, a):
    cmd = p.command("selftest")
    if not cmd:
        print("the problem defines no selftest")
        return 0
    return subprocess.call(cmd, shell=True, cwd=str(p.root))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="swarm", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--problem", help="the problem repository (default $SWARM_PROBLEM or the current directory)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    s = sub.add_parser("status")
    s.add_argument("--all", action="store_true")
    sub.add_parser("report")
    sub.add_parser("setups")
    sub.add_parser("selftest")
    u = sub.add_parser("up")
    u.add_argument("--setup", default="classic", help="built-in name or path to a setup .py")
    u.add_argument("--workers", type=int, default=3)
    u.add_argument("--agent", default=None, help="preset (%s) or a full command" % ", ".join(agents.PRESETS))
    u.add_argument("--slots", type=int, default=1, help="heavy searches allowed at once")
    u.add_argument("--set", action="append", metavar="KEY=VALUE", help="setup options, e.g. low_water=12 batch=8")
    d = sub.add_parser("down")
    d.add_argument("--now", action="store_true")
    m = sub.add_parser("merge")
    m.add_argument("--loop", action="store_true")
    pr = sub.add_parser("propose")
    for f in ("title", "why", "plan"):
        pr.add_argument("--" + f, required=True)
    pr.add_argument("--clue")
    pr.add_argument("--parent", type=int, action="append", help="idea this one is derived from (repeatable)")
    rv = sub.add_parser("review")
    rv.add_argument("id", type=int)
    rv.add_argument("--accept", action="store_true")
    rv.add_argument("--reject", action="store_true")
    rv.add_argument("--reason", default="")
    ro = sub.add_parser("reopen")
    ro.add_argument("--all", action="store_true")
    sl = sub.add_parser("slot")
    sl.add_argument("command", nargs=argparse.REMAINDER)
    nw = sub.add_parser("new", help="make a new problem repository from a template")
    nw.add_argument("path")
    nw.add_argument("--kind", choices=("research", "optimize"), default="research")
    nw.add_argument("--name")
    nw.add_argument("--description", default="")
    dc = sub.add_parser("doctor", help="check that a problem repository is wired up correctly")
    dc.add_argument("--quick", action="store_true", help="skip the selftest hook")
    rl = sub.add_parser("role")
    rl.add_argument("role")
    rl.add_argument("name")
    a = ap.parse_args(argv)
    if a.cmd == "new":
        return scaffold.new(a.path, a.kind, a.name, a.description)
    if a.cmd == "doctor":
        return 1 if scaffold.doctor(a.problem or os.environ.get("SWARM_PROBLEM") or os.getcwd(), quick=a.quick) else 0
    p = find_problem(a.problem)
    if a.cmd == "slot":
        cmd = a.command[1:] if a.command[:1] == ["--"] else a.command
        return core.run_in_slot(cmd)
    return {"init": cmd_init, "status": cmd_status, "report": cmd_report, "setups": cmd_setups, "up": cmd_up,
            "down": cmd_down, "merge": cmd_merge, "propose": cmd_propose, "review": cmd_review, "reopen": cmd_reopen,
            "role": cmd_role, "selftest": cmd_selftest}[a.cmd](p, a)
