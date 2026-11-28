"""swarm: run many headless agent sessions on one problem repository, with a pluggable setup. See `swarm -h`.

The problem is the git repository at --problem (default: $SWARM_PROBLEM, else the current directory); it must have
a swarm.toml. State lives in $SWARM_HOME (default <problem>/.swarm).
"""
import argparse
import json
import os
import signal
import subprocess
import sys

from . import agents, core, gitops, roles, scaffold, setups
from .manifest import Problem


def find_problem(arg):
    root = gitops.main_root(arg or os.environ.get("SWARM_PROBLEM") or os.getcwd())
    p = Problem(root)
    core.set_home(os.environ.get("SWARM_HOME") or root / ".swarm")
    g = p.cfg["git"]
    if g["name"] and g["email"]:
        gitops.IDENTITY[:] = ["-c", "user.name=" + g["name"], "-c", "user.email=" + g["email"]]
    return p


def state():
    """What `swarm up` started: the setup, its options and the agent."""
    f = core.home() / "setup.json"
    return json.loads(f.read_text()) if f.exists() else {"setup": "classic", "opts": {}}


def lab(p):
    st = state()
    return roles.Lab(p, setups.load(st["setup"]).NAME, st["opts"])


def cmd_init(p, a):
    h = core.home()
    for d in ("ideas", "logs", "slots", "wt"):
        (h / d).mkdir(parents=True, exist_ok=True)
    (h / ".gitignore").write_text("*\n")           # keeps the state directory out of git, wherever it is
    seed = p.cfg["ideas"]["seed"]
    if seed and not core.load_ideas():
        for s in json.loads((p.root / seed).read_text()):
            i, why = core.propose(s["title"], s["why"], s["plan"], s.get("clue", ""), by="seed", problem=p, status="open")
            print("seeded idea %s: %s" % (i, s["title"]) if i else "skipped: %s" % why)
    print("problem %s at %s; swarm home %s" % (p.name, p.root, h))


def cmd_up(p, a):
    cmd_init(p, a)
    h = core.home()
    for f in ("STOP", "pids"):
        (h / f).unlink(missing_ok=True)
    mod = setups.load(a.setup)
    opts = dict(item.split("=", 1) for item in a.set or [])
    opts["workers"] = a.workers
    name, cmd = agents.resolve(a.agent)
    (h / "setup.json").write_text(json.dumps({"setup": a.setup, "opts": opts, "agent": name, "agent_cmd": cmd,
                                              "slots": a.slots, "started": core.now()}, indent=1))
    os.environ.update(SWARM_SLOTS=str(a.slots), SWARM_AGENT=" ".join(cmd), SWARM_AGENT_NAME=name, SWARM_SETUP=mod.NAME,
                      PYTHONPATH=agents.pythonpath())
    core.record_run(event="up", opts=opts)
    for proc, role in mod.processes(opts):
        out = open(h / "logs" / (proc + ".out"), "a")
        child = subprocess.Popen([sys.executable, "-m", "swarmlab", "--problem", str(p.root), "role", role, proc],
                                 cwd=str(p.root), stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                 start_new_session=True)
        with open(h / "pids", "a") as f:
            f.write("%d %s\n" % (child.pid, proc))
        print("started %s as %s (pid %d)" % (proc, role, child.pid))
    print("setup %s, agent %s; logs in %s/logs; stop with: swarm down" % (mod.NAME, name, h))


def cmd_role(p, a):
    st = state()
    mod = setups.load(st["setup"])
    if a.role not in mod.ROLES:
        raise SystemExit("setup %s has no role %r (has: %s)" % (mod.NAME, a.role, ", ".join(mod.ROLES)))
    for k, v in (("SWARM_SETUP", mod.NAME), ("SWARM_AGENT", " ".join(st.get("agent_cmd", []))),
                 ("SWARM_AGENT_NAME", st.get("agent", ""))):
        if v:
            os.environ.setdefault(k, v)

    def on_term(signum, frame):              # `swarm down --now`: take the running agent session down too
        agents.kill_current()
        for x in core.load_ideas():          # and put its idea back (no lock: we may have interrupted a locked section)
            if x["status"] == "claimed" and x.get("worker") == a.name:
                core.save(dict(x, status="open", attempts=max(0, x["attempts"] - 1), last_error="stopped by swarm down --now"))
        os._exit(1)
    signal.signal(signal.SIGTERM, on_term)
    mod.ROLES[a.role](roles.Lab(p, mod.NAME, st["opts"]), a.name)


def cmd_status(p, a):
    ideas = core.load_ideas()
    counts = {}
    for x in ideas:
        counts[x["status"]] = counts.get(x["status"], 0) + 1
    st = state()
    print("problem %s   setup %s   agent %s%s" % (p.name, st["setup"], st.get("agent", "?"),
                                                "   (STOP requested)" if core.stopping() else ""))
    print("ideas: " + (", ".join("%d %s" % (v, k) for k, v in sorted(counts.items())) or "none"))
    if core.paused_for():
        print("PAUSED for a usage limit: about %d min left" % (core.paused_for() // 60 + 1))
    show = ideas if a.all else [x for x in ideas if x["status"] not in ("merged", "parked", "rejected")]
    for x in show:
        extra = x.get("worker", "")
        if x["status"] in ("done", "merged"):
            extra += "  %s  %s min" % (x.get("verdict", ""), x.get("minutes", "?"))
        elif x.get("last_error"):
            extra += "  !! " + x["last_error"][:90]
        print("  %4d  %-11s %-62s %s" % (x["id"], x["status"], x["title"][:62], extra))
    if len(show) < len(ideas):
        print("  (%d merged/parked/rejected not shown; --all shows them)" % (len(ideas) - len(show)))
    al = core.home() / "ALERT"
    if al.exists():
        print("\nALERTS:\n" + "\n".join(al.read_text().splitlines()[-10:]))


def cmd_report(p, a):
    """Compare setups by what they produced per agent-hour and per million tokens, from the run log."""
    runs = [r for r in core.load_runs() if "role" in r]
    if not runs:
        print("no agent sessions logged yet")
        return
    by = {}
    for r in runs:
        by.setdefault(r.get("setup", "?"), []).append(r)
    row = "%-10s %8s %8s %8s %8s %8s %8s %9s %10s  %s"
    print(row % ("setup", "sessions", "agent-h", "Mtok", "ideas+", "results", "no-card", "Mtok/res", "best", "verdicts"))
    for s, rs in sorted(by.items()):
        hours = sum(r.get("secs", 0) for r in rs) / 3600
        mtok = sum(r.get("tokens_in", 0) + r.get("tokens_out", 0) for r in rs) / 1e6
        res = [r for r in rs if r["role"] == "worker" and r["outcome"] in p.r("verdicts")]
        verdicts = {}
        for r in res:
            verdicts[r["outcome"]] = verdicts.get(r["outcome"], 0) + 1
        scores = [r["score"] for r in res if isinstance(r.get("score"), (int, float))]
        best = (min if p.r("goal") == "min" else max)(scores) if scores else None
        hits = [r for r in res if r["outcome"] in p.r("alert")]
        print(row % (s, len(rs), "%.1f" % hours, "%.1f" % mtok, sum(len(r.get("ideas") or []) for r in rs),
                     len(res), sum(r["outcome"] == "no-card" for r in rs), "%.2f" % (mtok / len(res)) if res else "-",
                     "-" if best is None else "%g" % best, ", ".join("%d %s" % (n, k) for k, n in sorted(verdicts.items())))
              + ("   FIRST %s at %s" % (hits[0]["outcome"], hits[0]["t"]) if hits else ""))
    who = {}
    for x in core.load_ideas():
        who.setdefault(x.get("proposed_by") or "?", []).append(x)
    if len(who) > 1:                                   # which source of ideas gets furthest
        print("\n%-14s %6s %9s %7s  %s" % ("proposed by", "ideas", "rejected", "tested", "verdicts"))
        for by_, xs in sorted(who.items()):
            verdicts = {}
            for x in xs:
                if x.get("verdict"):
                    verdicts[x["verdict"]] = verdicts.get(x["verdict"], 0) + 1
            print("%-14s %6d %9d %7d  %s" % (by_, len(xs), sum(x["status"] == "rejected" for x in xs),
                                             sum(verdicts.values()), ", ".join("%d %s" % (n, k) for k, n in sorted(verdicts.items()))))
    limits = sum(r["outcome"].startswith("usage-") for r in runs)
    if limits:
        print("\n%d sessions ended on a usage limit (not counted against any idea)" % limits)


def cmd_down(p, a):
    h = core.home()
    (h / "STOP").write_text(core.now() + "\n")
    print("STOP written: each role finishes what it is doing, then exits.")
    if a.now and (h / "pids").exists():
        for line in (h / "pids").read_text().split():
            if line.isdigit():
                try:
                    os.killpg(int(line), signal.SIGTERM)
                except (ProcessLookupError, PermissionError):
                    pass
        print("all swarm processes and their agent sessions stopped; their ideas are back in the queue")


def cmd_merge(p, a):
    (roles.merger if a.loop else roles.merge_ready)(lab(p))


def cmd_propose(p, a):
    i, why = core.propose(a.title, a.why, a.plan, a.clue, by=os.environ.get("SWARM_WORKER", "human"), problem=p,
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
    core.update(a.id, status="open" if a.accept else "rejected", review=a.reason,
                reviewed_by=os.environ.get("SWARM_WORKER", "human"))
    print("idea %d %s" % (a.id, "accepted" if a.accept else "rejected"))


def cmd_reopen(p, a):
    for x in core.load_ideas():
        if x["status"] in (("claimed", "failed", "conflict", "test-failed") if a.all else ("claimed",)):
            core.update(x["id"], status="open")
            print("re-opened idea %d" % x["id"])


def cmd_slot(p, a):
    return core.run_in_slot(a.command[1:] if a.command[:1] == ["--"] else a.command)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="swarm", description=__doc__)
    ap.add_argument("--problem", help="the problem repository (default $SWARM_PROBLEM or the current directory)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def command(name, fn, help, *args):
        c = sub.add_parser(name, help=help)
        c.set_defaults(fn=fn)
        for flags, kw in args:
            c.add_argument(*flags, **kw)
    flag = {"action": "store_true"}
    command("up", cmd_up, "start a setup's processes, detached",
            (["--setup"], {"default": "classic", "help": "%s, or a path to your own setup .py" % ", ".join(setups.BUILTIN)}),
            (["--workers"], {"type": int, "default": 3}),
            (["--agent"], {"help": "preset (%s) or a full command" % ", ".join(agents.PRESETS)}),
            (["--slots"], {"type": int, "default": 1, "help": "heavy searches allowed at once"}),
            (["--set"], {"action": "append", "metavar": "KEY=VALUE", "help": "setup options, e.g. low_water=12"}))
    command("status", cmd_status, "the queue, who has what, alerts", (["--all"], flag))
    command("report", cmd_report, "compare setups by the run log")
    command("down", cmd_down, "stop after the current session", (["--now"], {**flag, "help": "kill everything now"}))
    command("init", cmd_init, "create the state directory and load the seed ideas")
    command("merge", cmd_merge, "merge finished ideas into main", (["--loop"], flag))
    command("propose", cmd_propose, "add an idea", (["--title"], {"required": True}), (["--why"], {"required": True}),
            (["--plan"], {"required": True}), (["--clue"], {"default": ""}),
            (["--parent"], {"type": int, "action": "append", "help": "an idea this one derives from (repeatable)"}))
    command("review", cmd_review, "accept or reject a proposed idea (the critic's command)", (["id"], {"type": int}),
            (["--accept"], flag), (["--reject"], flag), (["--reason"], {"default": ""}))
    command("reopen", cmd_reopen, "put claimed ideas (--all: also failed ones) back in the queue", (["--all"], flag))
    command("slot", cmd_slot, "run a heavy command in a CPU slot: swarm slot -- CMD", (["command"], {"nargs": argparse.REMAINDER}))
    command("role", cmd_role, "run one role in the foreground (what `up` starts)", (["role"], {}), (["name"], {}))
    command("new", lambda p, a: scaffold.new(a.path, a.kind, a.name, a.description), "make a problem repository from a template",
            (["path"], {}), (["--kind"], {"choices": ("research", "optimize"), "default": "research"}),
            (["--name"], {}), (["--description"], {"default": ""}))
    command("doctor", lambda p, a: 1 if scaffold.doctor(a.problem or os.environ.get("SWARM_PROBLEM") or os.getcwd(), a.quick) else 0,
            "check that a problem repository is wired up correctly", (["--quick"], {**flag, "help": "skip the selftest"}))
    a = ap.parse_args(argv)
    return a.fn(None if a.cmd in ("new", "doctor") else find_problem(a.problem), a)
