"""An agent backend for any chat model with tool calling: a local Ollama model, or any OpenAI-compatible endpoint.

    --agent "python -m swarmlab.llm --model inkling-2-mini"                      (Ollama on this machine)
    --agent "python -m swarmlab.llm --url https://host/v1 --model NAME --key-env MY_KEY"

It is for the sessions that only read and decide: ideators, the critic, mutation. The model can read and search
the files of its worktree and run `swarm propose` and `swarm review`, nothing else: no shell and no writing, so
a weak model cannot damage the repository. It is not for workers, which have to write and run code.

The prompt arrives on stdin like for every backend. The last line printed is a stream-json style result line, so
the run log records the turns and tokens (cost 0).

A URL that ends in /v1 is spoken to as OpenAI chat completions; any other as Ollama's own /api/chat, which is the
only way to set Ollama's context size (--ctx) and thinking level (--think). The API key, if one is needed, is read
from the environment variable named by --key-env, never from the command line.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

SYSTEM = """You are working inside a git checkout, without a shell. You have four tools:
- read_file(path, start, lines): read part of a text file of the checkout
- list_files(path): list a directory
- search(pattern, path): search the files for a regular expression
- swarm(args): run the swarm command with this list of arguments. Only `propose` and `review` are allowed.
  Where your instructions show a shell command such as
      ... -m swarmlab propose --title "T" --why "W" --plan "P"
  call swarm with args ["propose", "--title", "T", "--why", "W", "--plan", "P"] (one list item per argument, no quotes).
Read what your instructions tell you to read before you decide anything, a few files at a time. Every decision must
be made with the swarm tool: text you write is not recorded. When you have finished, answer with a short summary
and no tool call."""

TOOLS = [
    ("read_file", "Read lines of a text file in the checkout.",
     {"path": ("string", "path relative to the checkout"), "start": ("integer", "first line, from 1 (default 1)"),
      "lines": ("integer", "how many lines (default 250)")}, ["path"]),
    ("list_files", "List a directory of the checkout.", {"path": ("string", "directory (default .)")}, []),
    ("search", "Search files for a regular expression (like grep -rn). Returns matching lines.",
     {"pattern": ("string", "regular expression"), "path": ("string", "file or directory (default .)")}, ["pattern"]),
    ("swarm", "Run a swarm command: propose (add an idea) or review (accept or reject a proposed idea).",
     {"args": ("array", "the arguments, one item each, e.g. [\"review\", \"12\", \"--reject\", \"--reason\", \"...\"]")}, ["args"]),
]
SCHEMA = [{"type": "function", "function": {"name": n, "description": d, "parameters": {
    "type": "object", "required": req, "properties": {
        k: dict({"type": t, "description": h}, **({"items": {"type": "string"}} if t == "array" else {}))
        for k, (t, h) in props.items()}}}} for n, d, props, req in TOOLS]
LIMIT = 9000          # characters of one tool result


def inside(root, path):
    p = (root / (path or ".")).resolve()
    if p != root and root not in p.parents:
        raise ValueError("path is outside the checkout")
    if ".swarm" in p.relative_to(root).parts or ".git" in p.relative_to(root).parts:
        raise ValueError("that directory is not yours to read")
    return p


def clip(text):
    return text if len(text) <= LIMIT else text[:LIMIT] + "\n[cut: %d more characters; read a smaller range]" % (len(text) - LIMIT)


def run_tool(root, name, a):
    """The text result of one tool call. Errors come back as text, so the model can correct itself."""
    try:
        if name == "read_file":
            p = inside(root, a["path"])
            rows = p.read_text(errors="replace").splitlines()
            start, n = max(1, int(a.get("start") or 1)), max(1, min(int(a.get("lines") or 250), 600))
            part = rows[start - 1:start - 1 + n]
            return clip("%s, lines %d-%d of %d\n%s" % (a["path"], start, start + len(part) - 1, len(rows), "\n".join(part)))
        if name == "list_files":
            p = inside(root, a.get("path"))
            return clip("\n".join(sorted(x.name + ("/" if x.is_dir() else "") for x in p.iterdir() if x.name not in (".git", ".swarm"))))
        if name == "search":
            p = inside(root, a.get("path"))
            rx, out = re.compile(a["pattern"], re.I), []
            for f in ([p] if p.is_file() else sorted(p.rglob("*"))):
                if len(out) >= 80:
                    break
                if not f.is_file() or f.stat().st_size > 2_000_000 or {".git", ".swarm"} & set(f.relative_to(root).parts):
                    continue
                try:
                    for i, row in enumerate(f.read_text().splitlines(), 1):
                        if rx.search(row):
                            out.append("%s:%d: %s" % (f.relative_to(root), i, row[:240]))
                            if len(out) >= 80:
                                break
                except (UnicodeDecodeError, OSError):
                    continue
            return clip("\n".join(out) or "no match")
        if name == "swarm":
            args = a.get("args")
            if isinstance(args, str):
                args = json.loads(args)
            args = [str(x) for x in args]
            if not args or args[0] not in ("propose", "review"):
                return "refused: only `propose` and `review` are allowed"
            r = subprocess.run([sys.executable, "-m", "swarmlab"] + args, cwd=str(root), capture_output=True, text=True, timeout=120)
            return clip((r.stdout + r.stderr).strip() or "done (exit %d)" % r.returncode)
        return "no such tool: %s" % name
    except Exception as e:                                  # noqa: BLE001  (whatever went wrong, the model is told)
        return "error: %s: %s" % (type(e).__name__, e)


def chat(o, messages):
    """One model turn. Returns (text, [(call id, tool name, arguments dict)], tokens in, tokens out)."""
    openai = o.url.rstrip("/").endswith("/v1")
    body = {"model": o.model, "messages": messages, "tools": SCHEMA, "stream": False}
    if openai:
        url = o.url.rstrip("/") + "/chat/completions"
        body["max_tokens"] = o.max_tokens
        if o.think:
            body["reasoning_effort"] = o.think
    else:
        url = o.url.rstrip("/") + "/api/chat"
        body["options"] = {"num_ctx": o.ctx, "num_predict": o.max_tokens}
        if o.think:
            body["think"] = {"true": True, "false": False}.get(o.think, o.think)
    head = {"Content-Type": "application/json"}
    if o.key_env and os.environ.get(o.key_env):
        head["Authorization"] = "Bearer " + os.environ[o.key_env]
    with urllib.request.urlopen(urllib.request.Request(url, json.dumps(body).encode(), head), timeout=o.timeout) as r:
        d = json.load(r)
    if openai:
        m, u = d["choices"][0]["message"], d.get("usage") or {}
        used = u.get("prompt_tokens", 0), u.get("completion_tokens", 0)
    else:
        m, used = d["message"], (d.get("prompt_eval_count", 0), d.get("eval_count", 0))
    calls = []
    for n, c in enumerate(m.get("tool_calls") or []):
        args = c["function"].get("arguments") or {}
        if isinstance(args, str):
            try:
                args = json.loads(args or "{}")
            except ValueError:
                args = {"_bad": args}
        calls.append((c.get("id") or "call%d" % n, c["function"]["name"], args))
    keep = {"role": "assistant", "content": m.get("content") or ""}
    if m.get("tool_calls"):
        keep["tool_calls"] = m["tool_calls"]
    messages.append(keep)
    return m.get("content") or "", calls, used[0], used[1]


def shrink(messages, budget):
    """Keep the conversation inside the context: blank the oldest tool results first (about 3.5 characters a token)."""
    size = lambda: sum(len(json.dumps(m)) for m in messages) / 3.5   # noqa: E731
    for m in messages:
        if size() <= budget:
            return
        if m["role"] == "tool" and len(m["content"]) > 200:
            m["content"] = "[dropped to save context; read it again if you need it]"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m swarmlab.llm", description=__doc__.split("\n\n")[0])
    ap.add_argument("--url", default=os.environ.get("SWARM_LLM_URL", "http://127.0.0.1:11434"))
    ap.add_argument("--model", default=os.environ.get("SWARM_LLM_MODEL", ""))
    ap.add_argument("--key-env", default="", help="name of the environment variable that holds the API key")
    ap.add_argument("--ctx", type=int, default=int(os.environ.get("SWARM_LLM_CTX", 32768)), help="context size in tokens (sent to Ollama as num_ctx)")
    ap.add_argument("--max-tokens", type=int, default=6000, help="most tokens the model may write in one turn (stops a runaway)")
    ap.add_argument("--think", default="low", help="thinking level (low, medium, high, true, false; empty: the model's default)")
    ap.add_argument("--read-budget", type=int, default=12, help="reads before the model is told to decide")
    ap.add_argument("--max-turns", type=int, default=60)
    ap.add_argument("--timeout", type=int, default=1800, help="seconds for one model turn")
    o = ap.parse_args(argv)
    if not o.model:
        sys.exit("swarmlab.llm: no model (--model or $SWARM_LLM_MODEL)")
    root = Path.cwd().resolve()
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": sys.stdin.read()}]
    tin = tout = turns = 0
    text, err, nudges, decided, reads = "", None, 0, 0, 0
    try:
        while turns < o.max_turns:
            shrink(messages, o.ctx * 0.8)
            text, calls, a, b = chat(o, messages)
            turns, tin, tout = turns + 1, tin + a, tout + b
            if text.strip():
                print(text.strip(), flush=True)
            if not calls:
                if not text.strip():                    # an empty turn: it spent its words thinking. Give it room.
                    o.max_tokens = max(o.max_tokens, 16000)
                if not decided and nudges < 3:          # it stopped (or ran out of words) with nothing recorded
                    nudges += 1
                    messages.append({"role": "user", "content": "Nothing is recorded yet: text is not recorded, only calls of the "
                                     "swarm tool are. Stop reading and thinking; call the swarm tool now, once per decision."})
                    continue
                break
            for cid, name, args in calls:
                out = run_tool(root, name, args)
                print("> %s %s\n%s" % (name, json.dumps(args, ensure_ascii=False)[:300], out[:400]), flush=True)
                messages.append({"role": "tool", "tool_call_id": cid, "tool_name": name, "name": name, "content": out})
                decided += name == "swarm"
                reads += name != "swarm"
            if not decided and reads >= o.read_budget and nudges < 3:   # a model that reads for ever
                nudges, reads = nudges + 1, 0
                messages.append({"role": "user", "content": "You have read enough. Decide now, with the swarm tool."})
    except Exception as e:                                  # noqa: BLE001
        err = "%s: %s" % (type(e).__name__, e)
        print("swarmlab.llm: " + err, flush=True)
    print(json.dumps({"type": "result", "result": text if err is None else "error: " + err, "num_turns": turns, "total_cost_usd": 0,
                      "usage": {"input_tokens": tin, "output_tokens": tout}, "model": o.model}))
    return 1 if err else 0


if __name__ == "__main__":
    sys.exit(main())
