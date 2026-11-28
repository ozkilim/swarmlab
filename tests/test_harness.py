"""swarmlab end to end on the example problems with a fake agent (no model, no credits).

Run: python3 tests/test_harness.py   (or pytest)
"""
import contextlib
import io
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO))

from swarmlab import agents, core, roles, scaffold, setups  # noqa: E402
from swarmlab.cli import cmd_init, find_problem  # noqa: E402
from swarmlab.gitops import git  # noqa: E402
from swarmlab.manifest import parse_subset  # noqa: E402


def commit_all(d):
    for args in (["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "setup"]):
        git(*args, cwd=d)


def example(name="toy-cipher"):
    """A fresh git copy of an example problem, initialised, with the fake agent as the swarm's agent."""
    d = Path(tempfile.mkdtemp()) / name
    shutil.copytree(REPO / "examples" / name, d)
    git("init", "-q", cwd=d)
    git("symbolic-ref", "HEAD", "refs/heads/main", cwd=d)
    commit_all(d)
    os.environ.pop("SWARM_HOME", None)
    os.environ.pop("FAKE_MODE", None)
    os.environ.update(SWARM_AGENT="%s %s" % (sys.executable, HERE / "fake_agent.py"), PYTHONPATH=str(REPO))
    p = find_problem(str(d))
    with contextlib.redirect_stdout(io.StringIO()):
        cmd_init(p, None)
    return p, roles.Lab(p, "classic", {"backoff": 0, "idle_sleep": 0})


def test_fallback_toml_parser():
    text = (REPO / "examples" / "toy-cipher" / "swarm.toml").read_text()
    ours = parse_subset(text)
    assert ours["result"]["verdicts"] == ["solved", "dead", "untestable", "duplicate"]
    assert ours["commands"]["test"].startswith("for f in")
    with contextlib.suppress(ImportError):
        import tomllib
        assert ours == tomllib.loads(text)
    assert parse_subset('[a]\nx = [\n "1", # c\n "2",\n]\ny = 3\nz = true\n') == {"a": {"x": ["1", "2"], "y": 3, "z": True}}


def test_classic_round_trip_with_judge_and_merge():
    p, lab = example()
    assert [x["title"] for x in core.load_ideas()] == ["Atbash", "Caesar shifts on the text read backwards"]
    assert [roles.work_once(lab, "w1", core.claim("w1")) for _ in range(2)] == ["dead", "solved"]
    branch = git("ls-tree", "-r", "--name-only", "swarm/w1", cwd=p.root).stdout.split()
    assert "attempts/2_try.py" in branch and "results/2.json" in branch
    assert "junk_outside_allowed.txt" not in branch                     # files outside the allowed list are dropped
    assert "SOLVED" in (core.home() / "ALERT").read_text()
    roles.merge_ready(lab)
    assert [x["status"] for x in core.load_ideas()] == ["merged", "merged"]
    board = (p.root / "results" / "BOARD.md").read_text()
    assert "| 1 | Atbash | dead |" in board and "| 2 | Caesar shifts on the text read backwards | solved |" in board
    assert [r["outcome"] for r in core.load_runs() if r.get("role") == "worker"] == ["dead", "solved"]
    assert "try something else" in (core.home() / "suggestions.jsonl").read_text()


def test_judge_refuses_a_false_solve():
    p, lab = example()
    os.environ["FAKE_MODE"] = "wrong"
    core.claim("w1")
    assert roles.work_once(lab, "w1", core.claim("w1")) == "retry"   # idea 2, which the fake agent "solves" wrongly
    x = core.get(2)
    assert x["status"] == "open" and "judge refused" in x["last_error"]
    assert not (core.home() / "ALERT").exists()


def test_usage_limit_requeues_without_an_attempt_and_pauses():
    p, lab = example()
    os.environ["FAKE_MODE"] = "limit"
    assert roles.work_once(lab, "w1", core.claim("w1")) == "usage"
    x = core.get(1)
    assert x["status"] == "open" and x["attempts"] == 0 and core.paused_for() > 0


def test_limit_messages():
    at = datetime(2026, 11, 20, 17, 15, tzinfo=timezone.utc)                 # 18:15 in Budapest
    assert core.limit_wait("You've hit your 5-hour limit · resets 7pm (Europe/Budapest)", at) == ("limit", 45 * 60 + 180)
    assert core.limit_wait("hit your 5-hour limit · resets 9:20pm (America/New_York)", at) == ("limit", 545 * 60 + 180)
    assert core.limit_wait("You've hit your 5-hour limit · resets 6pm (Europe/Budapest)", at)[1] > 23 * 3600
    assert core.limit_wait("You've reached your Fable limit. Switch to another model", at) == ("limit", 1800)
    assert core.limit_wait("Failed to authenticate. API Error: 401 OAuth access token is invalid.", at) == ("login", 1800)
    assert core.limit_wait("dead-in-scope: the key-length limit of idea 99 was reached at 8", at) == (None, 0)


def test_critic_setup_gates_new_ideas():
    p, lab = example()
    added = roles.ideate_once(lab, "ideator", 2, status="proposed")
    assert len(added) == 2 and all(core.get(i)["status"] == "proposed" for i in added)
    assert core.claim("w1", pick=lambda x: x["id"] in added) is None    # workers cannot take unreviewed ideas
    assert roles.review_once(lab, "critic") == (1, 1)
    assert [core.get(i)["status"] for i in added] == ["open", "rejected"]


def test_panel_of_ideators_from_the_manifest():
    p, _ = example()
    for n in ("artist", "analyst"):
        (p.root / "swarm" / (n + ".md")).write_text("You are the idea generator called %s. Add up to {{N}} ideas.\n{{QUEUE}}\n" % n)
    with open(p.root / "swarm.toml", "a") as f:
        f.write('\n[ideators.artist]\nprompt = "swarm/artist.md"\nbatch = 1\n\n[ideators.analyst]\nprompt = "swarm/analyst.md"\nagent = ""\n')
    commit_all(p.root)
    p = find_problem(str(p.root))
    assert list(p.ideators()) == ["artist", "analyst"] and p.prompt_path("ideator.artist").name == "artist.md"
    flat = parse_subset((p.root / "swarm.toml").read_text())
    assert flat["ideators.artist"] == {"prompt": "swarm/artist.md", "batch": 1}
    mod = setups.load("panel")
    assert ("panel", "panel") in mod.processes({"workers": 1}) and ("critic", "critic") not in mod.processes({"critic": "0"})
    added = roles.panel_round(roles.Lab(p, "panel", {"backoff": 0, "idle_sleep": 0}), status="proposed")
    assert [core.get(i)["proposed_by"] for i in added] == ["artist", "analyst", "analyst"]     # batch 1, then the fake's 2
    assert all(core.get(i)["status"] == "proposed" for i in added)
    assert scaffold.doctor(p.root, quick=True) == 0


def test_llm_backend_reads_and_proposes_through_tools(tmp_path=None):
    """swarmlab.llm against a fake Ollama: it reads a file, proposes an idea with the swarm tool and is refused a third command."""
    import http.server
    import threading
    from swarmlab import llm
    p, _ = example()
    replies = [[("read_file", {"path": "swarm.toml", "lines": 3})],
               [("swarm", {"args": ["propose", "--title", "From a local model", "--why", "w", "--plan", "p"]}),
                ("swarm", {"args": ["down", "--now"]}), ("read_file", {"path": "../../etc/passwd"})], []]
    seen = []

    class Fake(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append(body)
            calls = replies[len(seen) - 1]
            msg = {"role": "assistant", "content": "" if calls else "finished",
                   "tool_calls": [{"function": {"name": n, "arguments": a}} for n, a in calls]}
            out = json.dumps({"message": msg, "prompt_eval_count": 10, "eval_count": 2}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *a):
            pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    env = dict(os.environ, SWARM_PROBLEM=str(p.root), SWARM_HOME=str(core.home()), SWARM_WORKER="localmodel",
               PYTHONPATH=agents.pythonpath())
    before = core.max_id()
    r = subprocess.run([sys.executable, "-m", "swarmlab.llm", "--url", "http://127.0.0.1:%d" % srv.server_port, "--model", "m"],
                       cwd=str(p.root), input="Add one idea.", capture_output=True, text=True, env=env)
    srv.shutdown()
    assert r.returncode == 0, r.stdout + r.stderr
    text, spent = agents.cost(r.stdout)
    assert spent["turns"] == 3 and spent["tokens_in"] == 30 and spent["usd"] == 0
    assert core.max_id() == before + 1 and core.get(before + 1)["proposed_by"] == "localmodel"
    results = [m["content"] for m in seen[-1]["messages"] if m["role"] == "tool"]
    assert results[0].startswith("swarm.toml, lines 1-3") and "refused" in results[2] and "outside the checkout" in results[3]
    assert seen[0]["options"]["num_ctx"] == 32768 and agents.resolve("local")[1][-2:] == ["-m", "swarmlab.llm"]


def test_solo_setup_invents_then_tests():
    p, lab = example()
    for x in core.load_ideas():
        core.update(x["id"], status="parked")                          # empty queue: solo must invent its own
    mod = setups.load("solo")
    assert [r for _, r in mod.processes({"workers": 2})] == ["solo", "solo", "merge"]
    with mock.patch.object(core, "stopping", side_effect=[False, True]):
        mod.ROLES["solo"](lab, "s1")
    mine = [x for x in core.load_ideas() if x.get("worker") == "s1"]
    assert len(mine) == 1 and mine[0]["status"] == "done" and mine[0]["proposed_by"] == "s1-idea"


def test_evolve_scores_come_from_the_judge_and_children_have_parents():
    p, lab = example("knapsack")
    assert [roles.work_once(lab, "w1", core.claim("w1")) for _ in range(2)] == ["scored", "scored"]
    scores = [core.get(i)["score"] for i in (1, 2)]
    assert all(isinstance(s, float) and s > 0 for s in scores)
    roles.merge_ready(lab)
    assert "| %s |" % max(scores) in (p.root / "results" / "LEADERBOARD.md").read_text()
    mod = setups.load("evolve")
    lab.opts.update(fresh=0, crossover=1.0)
    rng = random.Random(1)
    assert roles.claim_and_work(lab, "e1", lambda: mod.propose_child(lab, "e1", rng))
    child = core.load_ideas()[-1]
    assert sorted(child["parents"]) == [1, 2] and isinstance(child["score"], float)
    roles.merge_ready(lab)
    assert [x["status"] for x in core.load_ideas()] == ["merged"] * 3
    assert [sorted(r["parents"]) for r in core.load_runs() if r.get("role") == "mutate"] == [[1, 2]]


def test_cli_setup_files_and_hook_braces():
    p, lab = example()
    f = Path(tempfile.mkdtemp()) / "my_setup.py"
    f.write_text("NAME='mine'\nHELP='x'\ndef processes(o): return [('a','worker')]\nROLES={'worker': lambda lab, n: None}\n")
    assert setups.load(str(f)).NAME == "mine"
    swarm = [sys.executable, "-m", "swarmlab", "--problem", str(p.root)]
    for args in (["status"], ["report"], ["doctor"]):
        r = subprocess.run(swarm + args, capture_output=True, text=True)
        assert r.returncode == 0, (args, r.stdout, r.stderr)
    r = subprocess.run(swarm + ["propose", "--title", "Atbash", "--why", "w", "--plan", "p"], capture_output=True, text=True)
    assert r.returncode == 1 and "same title" in r.stdout
    p.cfg["commands"]["test"] = "echo ${HOME} {id} | awk '{print $2}'"
    assert p.command("test", 7) == "echo ${HOME} 7 | awk '{print $2}'"


def test_session_cost_from_stream_json():
    from swarmlab.agents import PRESETS, cost
    assert "--safe-mode" in PRESETS["haiku"] and "--tools" in PRESETS["haiku"]
    line = json.dumps({"type": "result", "result": "done; You've hit your 5-hour limit", "num_turns": 3, "total_cost_usd": 0.0123,
                       "usage": {"input_tokens": 2, "cache_read_input_tokens": 5000, "cache_creation_input_tokens": 300,
                                 "output_tokens": 40}})
    text, spent = cost('{"type": "assistant"}\nsome error\n' + line)
    assert spent == {"tokens_in": 5302, "tokens_out": 40, "usd": 0.0123, "turns": 3}
    assert text == "some error\ndone; You've hit your 5-hour limit" and core.limit_wait(text)[0] == "limit"
    assert cost("plain text from another backend") == ("plain text from another backend", {})


def test_new_and_doctor():
    for kind in ("research", "optimize"):
        d = Path(tempfile.mkdtemp()) / ("p_" + kind)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            scaffold.new(str(d), kind, description="test problem")
            commit_all(d)
            assert scaffold.doctor(d) == 0, out.getvalue()
            (d / "swarm.toml").write_text((d / "swarm.toml").read_text().replace("allowed = [", 'allowed = ["swarm.toml", ', 1))
            assert scaffold.doctor(d) > 0                    # letting workers edit the manifest is refused
        assert "ready" in out.getvalue()


if __name__ == "__main__":
    tests = [(n, f) for n, f in list(globals().items()) if n.startswith("test_")]
    for name, fn in tests:
        fn()
        print("ok ", name)
    print("all %d passed" % len(tests))
