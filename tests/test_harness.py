"""swarmlab end to end on the toy problem with a fake agent (no model, no credits).

Run: python3 tests/test_harness.py   (or pytest)
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO))

from swarmlab import core, roles, setups  # noqa: E402
from swarmlab.cli import find_problem  # noqa: E402
from swarmlab.manifest import parse_toml  # noqa: E402

FAKE = "%s %s" % (sys.executable, HERE / "fake_agent.py")


def toy(example="toy-cipher"):
    """A fresh git copy of an example problem, with the swarm home inside it."""
    tmp = Path(tempfile.mkdtemp()) / example
    shutil.copytree(REPO / "examples" / example, tmp)
    for c in (["init", "-q"], ["symbolic-ref", "HEAD", "refs/heads/main"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "toy"]):
        subprocess.run(["git"] + c, cwd=tmp, check=True)
    os.environ.pop("SWARM_HOME", None)
    os.environ["SWARM_AGENT"] = FAKE
    os.environ["PYTHONPATH"] = str(REPO)
    os.environ.pop("FAKE_MODE", None)
    p = find_problem(str(tmp))
    from swarmlab.cli import cmd_init
    cmd_init(p, None)
    return p, roles.Lab(p, "classic", {"backoff": 0, "idle_sleep": 0})


def git_files(root, ref):
    return subprocess.run(["git", "ls-tree", "-r", "--name-only", ref], cwd=root, capture_output=True, text=True).stdout.split()


def test_manifest_parser_matches_tomllib():
    text = (REPO / "examples" / "toy-cipher" / "swarm.toml").read_text()
    from swarmlab import manifest
    import builtins
    real_import = builtins.__import__

    def no_tomllib(name, *a, **k):
        if name == "tomllib":
            raise ImportError
        return real_import(name, *a, **k)
    builtins.__import__ = no_tomllib
    try:
        ours = manifest.parse_toml(text)
    finally:
        builtins.__import__ = real_import
    assert ours["result"]["verdicts"] == ["solved", "dead", "untestable", "duplicate"]
    assert ours["commands"]["test"].startswith("for f in")
    try:
        import tomllib
        assert ours == tomllib.loads(text)
    except ImportError:
        pass
    assert parse_toml('[a]\nx = [\n "1", # c\n "2",\n]\ny = 3\nz = true\n') == {"a": {"x": ["1", "2"], "y": 3, "z": True}}


def test_classic_round_trip_with_judge_and_merge():
    p, lab = toy()
    ideas = core.load_ideas()
    assert [x["title"] for x in ideas] == ["Atbash", "Caesar shifts on the text read backwards"]
    for _ in range(2):
        assert roles.work_once(lab, "w1", core.claim("w1")) in ("dead", "solved")
    a, b = core.load_ideas()
    assert (a["status"], a["verdict"], b["verdict"]) == ("done", "dead", "solved")
    branch = git_files(p.root, "swarm/w1")
    assert "attempts/2_try.py" in branch and "results/2.json" in branch
    assert "junk_outside_allowed.txt" not in branch                     # files outside the allowed list are dropped
    assert "SOLVED" in (core.home() / "ALERT").read_text()
    roles.merge_ready(lab)
    assert [x["status"] for x in core.load_ideas()] == ["merged", "merged"]
    board = (p.root / "results" / "BOARD.md").read_text()
    assert "| 1 | Atbash | dead |" in board and "| 2 |" in board and "solved" in board
    runs = [r for r in core.load_runs() if r.get("role") == "worker"]
    assert [r["outcome"] for r in runs] == ["dead", "solved"]
    assert "try something else" in (core.home() / "suggestions.jsonl").read_text()


def test_judge_refuses_a_false_solve():
    p, lab = toy()
    os.environ["FAKE_MODE"] = "wrong"
    core.claim("w1")
    x = core.claim("w1")                                             # idea 2, which the fake agent "solves" wrongly
    assert roles.work_once(lab, "w1", x) == "retry"
    x = core.get(2)
    assert x["status"] == "open" and "judge refused" in x["last_error"]
    assert not (core.home() / "ALERT").exists()


def test_usage_limit_requeues_without_an_attempt_and_pauses():
    p, lab = toy()
    os.environ["FAKE_MODE"] = "limit"
    assert roles.work_once(lab, "w1", core.claim("w1")) == "usage"
    x = core.get(1)
    assert x["status"] == "open" and x["attempts"] == 0
    assert core.paused_for() > 0


def test_limit_messages():
    at = datetime(2026, 11, 20, 17, 15, tzinfo=timezone.utc)                 # 18:15 in Budapest
    assert core.limit_wait("You've hit your 5-hour limit · resets 7pm (Europe/Budapest)", at) == ("limit", 45 * 60 + 180)
    assert core.limit_wait("hit your 5-hour limit · resets 9:20pm (America/New_York)", at) == ("limit", 545 * 60 + 180)
    assert core.limit_wait("You've hit your 5-hour limit · resets 6pm (Europe/Budapest)", at)[1] > 23 * 3600
    assert core.limit_wait("You've reached your Fable limit. Switch to another model", at) == ("limit", 1800)
    assert core.limit_wait("Failed to authenticate. API Error: 401 OAuth access token is invalid.", at) == ("login", 1800)
    assert core.limit_wait("dead-in-scope: the key-length limit of idea 99 was reached at 8", at) == (None, 0)


def test_critic_setup_gates_new_ideas():
    p, lab = toy()
    added = roles.ideate_once(lab, "ideator", 2, status="proposed")
    assert len(added) == 2 and all(core.get(i)["status"] == "proposed" for i in added)
    assert core.claim("w1", pick=lambda x: x["id"] in added) is None    # workers cannot take unreviewed ideas
    assert roles.review_once(lab, "critic") == (1, 1)
    assert [core.get(i)["status"] for i in added] == ["open", "rejected"]


def test_solo_setup_invents_then_tests():
    p, lab = toy()
    for x in core.load_ideas():
        core.update(x["id"], status="parked")                          # empty queue: solo must invent its own
    mod = setups.load("solo")
    assert [r for _, r in mod.processes({"workers": 2})] == ["solo", "solo", "merge"]
    calls = {"n": 0}
    real = core.stopping

    def stop_after_one():
        calls["n"] += 1
        return calls["n"] > 1
    core.stopping = stop_after_one
    try:
        mod.ROLES["solo"](lab, "s1")
    finally:
        core.stopping = real
    mine = [x for x in core.load_ideas() if x.get("worker") == "s1"]
    assert len(mine) == 1 and mine[0]["status"] == "done" and mine[0]["proposed_by"] == "s1-idea"


def test_setups_load_from_a_file_and_cli_works():
    p, lab = toy()
    f = Path(tempfile.mkdtemp()) / "my_setup.py"
    f.write_text("NAME='mine'\nHELP='x'\ndef processes(o): return [('a','worker')]\nROLES={'worker': lambda lab, n: None}\n")
    assert setups.load(str(f)).NAME == "mine"
    env = dict(os.environ, PYTHONPATH=str(REPO))
    for args in (["status"], ["setups"], ["report"], ["selftest"]):
        r = subprocess.run([sys.executable, "-m", "swarmlab", "--problem", str(p.root)] + args, capture_output=True, text=True, env=env)
        assert r.returncode == 0, (args, r.stdout, r.stderr)
    r = subprocess.run([sys.executable, "-m", "swarmlab", "--problem", str(p.root), "propose", "--title", "Atbash", "--why", "w",
                        "--plan", "p"], capture_output=True, text=True, env=env)
    assert r.returncode == 1 and "same title" in r.stdout


def test_scores_come_from_the_judge_and_evolve_breeds_children():
    import random
    p, lab = toy("knapsack")
    for _ in range(2):
        assert roles.work_once(lab, "w1", core.claim("w1")) == "scored"
    scores = [core.get(i)["score"] for i in (1, 2)]
    assert all(isinstance(s, float) and s > 0 for s in scores)
    roles.merge_ready(lab)
    assert "| %g |" % max(scores) in (p.root / "results" / "LEADERBOARD.md").read_text().replace(".0 |", " |")
    mod = setups.load("evolve")
    rng = random.Random(1)
    lab.opts.update(fresh=0, crossover=1.0)
    assert mod.evolve_step(lab, "e1", rng) == "scored"
    child = core.load_ideas()[-1]
    assert sorted(child["parents"]) == [1, 2] and isinstance(child["score"], float)
    roles.merge_ready(lab)
    assert [x["status"] for x in core.load_ideas()] == ["merged"] * 3
    mut = [r for r in core.load_runs() if r.get("role") == "mutator"]
    assert mut and sorted(mut[0]["parents"]) == [1, 2]


def test_hook_commands_keep_other_braces():
    p, lab = toy()
    p.cfg["commands"]["test"] = "echo ${HOME} {id} | awk '{print $2}'"
    assert p.command("test", id=7) == "echo ${HOME} 7 | awk '{print $2}'"


def test_new_and_doctor():
    import io
    import contextlib
    from swarmlab import scaffold
    for kind in ("research", "optimize"):
        d = Path(tempfile.mkdtemp()) / ("p_" + kind)
        with contextlib.redirect_stdout(io.StringIO()):
            scaffold.new(str(d), kind, description="test problem")
        subprocess.run(["git", "add", "-A"], cwd=d, check=True)
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "s"], cwd=d, check=True)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert scaffold.doctor(d) == 0, out.getvalue()
        assert "ready" in out.getvalue()
        txt = (d / "swarm.toml").read_text()
        (d / "swarm.toml").write_text(txt.replace('allowed = [', 'allowed = ["swarm.toml", ', 1))
        with contextlib.redirect_stdout(io.StringIO()):
            assert scaffold.doctor(d) > 0                    # letting workers edit the manifest is refused


if __name__ == "__main__":
    n = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok ", name)
            n += 1
    print("all %d passed" % n)
