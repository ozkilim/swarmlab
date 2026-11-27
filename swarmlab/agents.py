"""Agent backends: how one headless session is started. The prompt always arrives on stdin.

Pick one with `--agent NAME` (a preset below) or `--agent "any command"`. A backend is just a command line, so a
local model, another CLI or a fake agent for tests all plug in the same way.
"""
import os
import shlex
import signal
import subprocess
import time
from pathlib import Path

from .core import home, now

TOOLS = "--permission-mode acceptEdits --allowedTools Bash Read Edit Write Grep Glob"
PRESETS = {
    "claude": "claude -p " + TOOLS,
    "fable": "claude -p --model claude-fable-5-2 " + TOOLS,
    "opus": "claude -p --model claude-opus-5-5 " + TOOLS,
    "sonnet": "claude -p --model sonnet " + TOOLS,
    "haiku": "claude -p --model haiku " + TOOLS,
}
PKG_PARENT = str(Path(__file__).resolve().parent.parent)


def resolve(spec=None):
    """(name, command list) for a preset name or a literal command (default: $SWARM_AGENT, else claude)."""
    spec = spec or os.environ.get("SWARM_AGENT") or "claude"
    return spec.split()[0] if spec not in PRESETS else spec, shlex.split(PRESETS.get(spec, spec))


def pythonpath():
    """PYTHONPATH with this package first, so `python -m swarmlab` works in every child process."""
    return os.pathsep.join(p for p in (PKG_PARENT, os.environ.get("PYTHONPATH")) if p)


CURRENT = []          # the agent session this process is running, so a stop can take it down too


def kill_current():
    """Kill the running agent session's whole process group (it runs in its own session)."""
    for p in list(CURRENT):
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass


def run_agent(prompt, cwd, logfile, env, timeout):
    """Run one headless agent session. Returns (exit code or 'timeout', seconds, the session's output)."""
    t = time.time()
    with open(logfile, "a") as out:
        out.write("\n===== %s =====\n" % now())
        start = out.tell()
        out.flush()
        p = subprocess.Popen(resolve()[1], cwd=str(cwd), stdin=subprocess.PIPE, stdout=out, stderr=subprocess.STDOUT,
                             env=dict(os.environ, SWARM_HOME=str(home()), **env), text=True, start_new_session=True)
        CURRENT.append(p)
        try:
            p.communicate(prompt, timeout=timeout)
            code = p.returncode
        except subprocess.TimeoutExpired:
            kill_current()
            p.wait()
            code = "timeout"
        finally:
            CURRENT.remove(p)
    with open(logfile, errors="replace") as f:
        f.seek(start)
        return code, time.time() - t, f.read()
