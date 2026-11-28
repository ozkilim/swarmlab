"""Agent backends: how one headless session is started. The prompt always arrives on stdin.

Pick one with `--agent NAME` (a preset below) or `--agent "any command"`. A backend is just a command line, so a
local model, another CLI or a fake agent for tests all plug in the same way.

The presets run Claude Code LEAN: every turn of a session re-sends its whole context, so the fixed part counts
once per turn. --safe-mode drops your CLAUDE.md, plugins, hooks, skills and MCP servers, and --tools loads only the
six tools a worker needs: about 8k tokens a turn instead of about 45k on a setup with plugins. stream-json output
ends with a result line carrying the session's token use and cost, which the run log records.
"""
import json
import os
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path

from .core import home, now

TOOLS = "Bash Read Edit Write Grep Glob"
LEAN = ("--safe-mode --strict-mcp-config --disable-slash-commands --output-format stream-json --verbose "
        "--permission-mode acceptEdits --tools %s --allowedTools %s" % (TOOLS, TOOLS))
PRESETS = {
    "claude": "claude -p " + LEAN,
    "fable": "claude -p --model claude-fable-5-2 " + LEAN,
    "opus": "claude -p --model claude-opus-5-5 " + LEAN,
    "sonnet": "claude -p --model sonnet " + LEAN,
    "haiku": "claude -p --model haiku " + LEAN,
    # any chat model with tool calling (Ollama, or an OpenAI-compatible endpoint): see swarmlab/llm.py. Read-only
    # sessions (ideators, critic). The model and URL come from $SWARM_LLM_MODEL and $SWARM_LLM_URL.
    "local": "%s -m swarmlab.llm" % shlex.quote(sys.executable),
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


def cost(output):
    """(text, {tokens_in, tokens_out, usd, turns}) from a session's output. With stream-json the text is the final
    result plus any lines that are not JSON (errors); other backends' output is returned as it is, with no cost."""
    rest, result = [], None
    for line in output.splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            rest.append(line)
            continue
        if isinstance(d, dict) and d.get("type") == "result":
            result = d
    if result is None:
        return output, {}
    u = result.get("usage") or {}
    return "\n".join(rest + [str(result.get("result", ""))]), {
        "tokens_in": sum(u.get(k, 0) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")),
        "tokens_out": u.get("output_tokens", 0), "usd": round(result.get("total_cost_usd") or 0, 4),
        "turns": result.get("num_turns")}


def run_agent(prompt, cwd, logfile, env, timeout, agent=None):
    """Run one headless agent session (`agent`: a preset or command; default the swarm's). Returns (exit code or
    'timeout', seconds, the session's output)."""
    t = time.time()
    with open(logfile, "a") as out:
        out.write("\n===== %s =====\n" % now())
        start = out.tell()
        out.flush()
        p = subprocess.Popen(resolve(agent)[1], cwd=str(cwd), stdin=subprocess.PIPE, stdout=out, stderr=subprocess.STDOUT,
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
