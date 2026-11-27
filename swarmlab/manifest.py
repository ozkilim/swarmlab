"""The problem side of the handshake: a `swarm.toml` at the root of the problem's git repository.

Everything the harness knows about a problem comes from this file. A minimal manifest:

    [problem]
    name = "toy-cipher"

    [prompts]                      # problem-owned briefs, with {{PLACEHOLDERS}} the harness fills in
    worker = "swarm/worker.md"
    ideator = "swarm/ideator.md"

    [result]
    card = "results/{id}.json"     # the card a worker must leave
    verdicts = ["solved", "dead", "untestable"]
    alert = ["solved"]             # verdicts that raise an alert at once
    no_code = ["untestable"]       # verdicts that need no files besides the card
    needs = ["attempts/{id}_*.py"] # files that must exist for the other verdicts
    allowed = ["attempts/{id}_*.py", "results/{id}.json", "results/{id}.md"]

    [commands]                     # shell commands run in the problem checkout; {id} {card} {python} are filled in
    check = "{python} judge.py {card}"   # protected judge: runs on the worker's checkout, non-zero exit = card refused
    score = ""                     # optimisation problems: prints the idea's score as its last line (the judge's
                                   # number, never the agent's); [result] goal = "max" or "min" says which is better
    test = ""                      # after merging one idea; non-zero exit = merge undone
    record = "{python} record.py {id}"   # after a merge passed its test: update the problem's own logs
    full_test = ""                 # every Nth merge
    selftest = ""                  # `swarm selftest`

    [git]                          # optional
    name = "Your Name"             # commit identity for the harness's commits (default: the repo's own config)
    email = "you@example.com"
    branch = "main"                # the branch results are merged into

Python 3.9 has no tomllib, so a small parser for the subset used here (tables, strings, numbers, booleans,
one-line or multi-line arrays of those) is included and used when tomllib is missing.
"""
import ast
import re
import sys
from pathlib import Path

DEFAULTS = {
    "problem": {"name": "problem", "description": ""},
    "prompts": {"worker": "swarm/worker.md", "ideator": "swarm/ideator.md", "critic": ""},
    "ideas": {"seed": "", "start_id": 1, "id_globs": []},
    "result": {"card": "results/{id}.json", "required": ["id", "title", "verdict"], "verdicts": ["dead", "untestable"],
               "alert": [], "no_code": [], "needs": [], "allowed": ["results/{id}.json", "results/{id}.md"],
               "goal": "max"},
    "commands": {"check": "", "score": "", "test": "", "record": "", "full_test": "", "selftest": ""},
}


def _value(text):
    text = text.strip()
    if text in ("true", "false"):
        return text == "true"
    if text.startswith('"""') or text.startswith("'''"):
        raise ValueError("multi-line strings are not supported by the fallback parser")
    if text.startswith("'"):
        return text[1:-1]
    return ast.literal_eval(text)          # "strings", numbers, [arrays] of those


def _strip_comment(line):
    out, quote = [], None
    for ch in line:
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "#":
            break
        out.append(ch)
    return "".join(out).rstrip()


def parse_toml(text):
    """The TOML subset used by swarm.toml files."""
    try:
        import tomllib
        return tomllib.loads(text)
    except ImportError:
        pass
    data, table, pending = {}, {}, None
    data_root = data
    for raw in text.splitlines():
        line = _strip_comment(raw)
        if pending is not None:
            pending[1].append(line)
            if line.strip().endswith("]") and _balanced(" ".join(pending[1])):
                table[pending[0]] = _value(" ".join(pending[1]))
                pending = None
            continue
        if not line.strip():
            continue
        m = re.match(r"\s*\[([A-Za-z0-9_.-]+)\]\s*$", line)
        if m:
            table = data_root
            for part in m.group(1).split("."):
                table = table.setdefault(part, {})
            continue
        key, sep, val = line.partition("=")
        if not sep:
            raise ValueError("cannot read line: %r" % raw)
        key, val = key.strip().strip('"'), val.strip()
        if val.startswith("[") and not _balanced(val):
            pending = (key, [val])
            continue
        table[key] = _value(val)
    if pending:
        raise ValueError("unterminated array for %s" % pending[0])
    return data


def _balanced(s):
    depth, quote = 0, None
    for ch in s:
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
    return depth == 0


class Problem:
    """A problem repository as the harness sees it."""

    def __init__(self, root):
        self.root = Path(root).resolve()
        path = self.root / "swarm.toml"
        if not path.exists():
            raise FileNotFoundError("no swarm.toml in %s: this is not a swarm problem repository" % self.root)
        raw = parse_toml(path.read_text())
        self.cfg = {k: dict(v, **raw.get(k, {})) for k, v in DEFAULTS.items()}
        for k, v in raw.items():
            self.cfg.setdefault(k, v)
        self.name = self.cfg["problem"]["name"]

    # result rules -------------------------------------------------------------------------------
    def r(self, key):
        return self.cfg["result"][key]

    def better(self, a, b):
        """Is score a better than score b?"""
        return a < b if self.r("goal") == "min" else a > b

    def card_path(self, i):
        return self.r("card").replace("{id}", str(i))

    def patterns(self, key, i):
        return [p.replace("{id}", str(i)) for p in self.r(key)]

    def prompt_path(self, kind):
        p = self.cfg["prompts"].get(kind) or ""
        return self.root / p if p else None

    def fill(self, kind, **fields):
        p = self.prompt_path(kind)
        if not p or not p.exists():
            raise FileNotFoundError("the problem has no %s prompt (swarm.toml [prompts] %s)" % (kind, kind))
        text = p.read_text()
        for k, v in fields.items():
            text = text.replace("{{%s}}" % k, str(v))
        return text

    def command(self, name, **fields):
        """The shell command for a hook, filled in, or '' when the problem does not define it."""
        c = self.cfg["commands"].get(name) or ""
        if not c:
            return ""
        fields.setdefault("python", sys.executable)
        for k, v in fields.items():          # plain replacement, so other braces (${VAR}, awk '{...}') are left alone
            c = c.replace("{%s}" % k, str(v))
        return c
