"""Agent backends: how one headless session is started. The prompt always arrives on stdin.

Pick one with `--agent NAME` (a preset below) or `--agent "any command"`, or set SWARM_AGENT. A backend is just a
command line, so a local model, another CLI or a fake agent for tests all plug in the same way.
"""
import os
import shlex
import signal
import subprocess
import time

from .core import home, now

TOOLS = "--permission-mode acceptEdits --allowedTools Bash Read Edit Write Grep Glob"
PRESETS = {
    "claude": "claude -p " + TOOLS,
    "fable": "claude -p --model claude-fable-5-2 " + TOOLS,
    "opus": "claude -p --model claude-opus-5-5 " + TOOLS,
    "sonnet": "claude -p --model sonnet " + TOOLS,
    "haiku": "claude -p --model haiku " + TOOLS,
}


def resolve(spec):
    """(name, command list) for a preset name or a literal command."""
    spec = spec or os.environ.get("SWARM_AGENT") or "claude"
    if spec in PRESETS:
        return spec, shlex.split(PRESETS[spec])
    return spec.split()[0], shlex.split(spec)


def agent_cmd():
    return resolve(os.environ.get("SWARM_AGENT"))[1]


CURRENT = []          # the agent session this process is running, so a stop can take it down too


def kill_current():
    """Kill the running agent session's whole process group (it runs in its own session)."""
    for p in list(CURRENT):
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass


def run_agent(prompt, cwd, logfile, extra_env, timeout):
    """Run one headless agent session. Returns (exit code or 'timeout', seconds, the session's output)."""
    env = dict(os.environ, SWARM_HOME=str(home()), KRYPTOS_SWARM_HOME=str(home()), **extra_env)
    t = time.time()
    with open(logfile, "a") as out:
        out.write("\n===== %s =====\n" % now())
        start = out.tell()
        out.flush()
        p = subprocess.Popen(agent_cmd(), cwd=str(cwd), stdin=subprocess.PIPE, stdout=out, stderr=subprocess.STDOUT,
                             env=env, text=True, start_new_session=True)
        CURRENT.append(p)
        try:
            p.communicate(prompt, timeout=timeout)
            code = p.returncode
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
            code = "timeout"
        finally:
            CURRENT.remove(p)
    with open(logfile, errors="replace") as f:
        f.seek(start)
        text = f.read()
    return code, time.time() - t, text
