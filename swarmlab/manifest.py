"""The problem side of the handshake: a `swarm.toml` at the root of the problem's git repository.

Everything the harness knows about a problem comes from this file. Every table and key, with its default:

    [problem]
    name = "problem"
    description = ""

    [prompts]                      # the problem's briefs, with {{PLACEHOLDERS}} the harness fills in. A session kind
    worker = "swarm/worker.md"     # the problem gives no prompt for uses swarmlab/prompts/<kind>.md if there is one
    ideator = "swarm/ideator.md"   # (critic and mutate have defaults there; worker and ideator must be given)

    [ideators.NAME]                # optional, any number of them: a panel of idea generators, each with its own
    prompt = "swarm/NAME.md"       # brief (filled like the ideator prompt; its sessions are of kind "ideator.NAME"),
    agent = ""                     # its own agent (a preset or command; default: the swarm's) and
    batch = 3                      # the number of ideas it adds per round. The `panel` setup runs them in turn.

    [ideas]
    seed = ""                      # JSON list of {"title", "why", "plan"} loaded into an empty queue
    start_id = 1
    id_globs = []                  # files whose leading number counts as a used idea id, e.g. ["attempts/[0-9]*_*"]

    [result]
    card = "results/{id}.json"     # the card a worker must leave
    required = ["id", "title", "verdict"]
    verdicts = ["dead", "untestable"]
    alert = []                     # verdicts that raise an alert at once
    no_code = []                   # verdicts that need only the card (and are never scored)
    needs = []                     # files that must exist for the other verdicts, e.g. ["attempts/{id}_*.py"]
    allowed = ["results/{id}.json", "results/{id}.md"]    # the ONLY files a worker may leave
    goal = "max"                   # optimisation: is a bigger or a smaller score better ("max" / "min")

    [commands]                     # shell commands run in the problem checkout; {id} {card} {python} are filled in
    check = ""                     # the judge: runs on the worker's checkout before commit; non-zero = card refused
    score = ""                     # optimisation: prints the score as its LAST line (the judge's number, never the agent's)
    test = ""                      # after merging one idea; non-zero = merge undone
    record = ""                    # after a merge: update the problem's own logs (env SWARM_IDEA_FILE = the queue entry)
    full_test = ""                 # every 10th merge
    selftest = ""                  # run by `swarm doctor`

    [git]                          # optional
    name = ""                      # identity for the harness's commits (default: the repository's own git config)
    email = ""
    branch = "main"                # the branch results are merged into
"""
import ast
import os
import subprocess
import sys
from pathlib import Path

PROMPTS = Path(__file__).resolve().parent / "prompts"

DEFAULTS = {
    "problem": {"name": "problem", "description": ""},
    "prompts": {"worker": "swarm/worker.md", "ideator": "swarm/ideator.md", "critic": "", "mutate": ""},
    "ideas": {"seed": "", "start_id": 1, "id_globs": []},
    "result": {"card": "results/{id}.json", "required": ["id", "title", "verdict"], "verdicts": ["dead", "untestable"],
               "alert": [], "no_code": [], "needs": [], "allowed": ["results/{id}.json", "results/{id}.md"],
               "goal": "max"},
    "commands": {"check": "", "score": "", "test": "", "record": "", "full_test": "", "selftest": ""},
    "git": {"name": "", "email": "", "branch": "main"},
}

# The placeholders each kind of prompt gets ("all": every kind). `swarm doctor` warns about any others.
PLACEHOLDERS = {
    "worker": {"ID", "TITLE", "WHY", "PLAN", "CLUE", "WORKER", "HOURS", "CARD", "ALLOWED", "PARENTS"},
    "ideator": {"N", "QUEUE", "SUGGESTIONS"},
    "critic": {"N", "PROPOSED", "DONE"},
    "mutate": {"PARENTS", "KIND"},
    "all": {"PROBLEM", "SWARM", "BEST", "GOAL"},
}


def _scan(line):
    """(the line without its comment, its bracket depth), ignoring anything inside "quotes"."""
    depth, quoted = 0, False
    for k, ch in enumerate(line):
        if ch == '"':
            quoted = not quoted
        elif not quoted and ch == "#":
            return line[:k].rstrip(), depth
        elif not quoted:
            depth += (ch == "[") - (ch == "]")
    return line.rstrip(), depth


def parse_subset(text):
    """The TOML subset swarm.toml files use: [tables], and key = "string" | number | true | false | [arrays] of
    those, arrays possibly over several lines. Only needed on Python < 3.11, which has no tomllib."""
    data, table, buf, depth = {}, None, "", 0
    for raw in text.splitlines():
        line, d = _scan(raw)
        if buf:                                     # continuing a multi-line array
            buf, depth = buf + " " + line, depth + d
        elif not line.strip():
            continue
        elif line.lstrip().startswith("["):
            table = data.setdefault(line.strip()[1:-1].strip(), {})
            continue
        else:
            buf, depth = line, d
        if depth == 0:
            key, _, val = buf.partition("=")
            val = val.strip()
            table[key.strip()] = (val == "true") if val in ("true", "false") else ast.literal_eval(val)
            buf = ""
    return data


def parse_toml(text):
    try:
        import tomllib
        return tomllib.loads(text)
    except ImportError:
        return parse_subset(text)


class Problem:
    """A problem repository as the harness sees it."""

    def __init__(self, root):
        self.root = Path(root).resolve()
        path = self.root / "swarm.toml"
        if not path.exists():
            raise FileNotFoundError("no swarm.toml in %s: this is not a swarm problem repository" % self.root)
        raw = parse_toml(path.read_text())
        self.cfg = {k: dict(v, **raw.get(k, {})) for k, v in DEFAULTS.items()}
        self.cfg.update({k: v for k, v in raw.items() if k not in DEFAULTS})
        self.name = self.cfg["problem"]["name"]

    def r(self, key):
        return self.cfg["result"][key]

    def better(self, a, b):
        """Is score a better than score b?"""
        return a < b if self.r("goal") == "min" else a > b

    def card_path(self, i):
        return self.r("card").replace("{id}", str(i))

    def patterns(self, key, i):
        return [p.replace("{id}", str(i)) for p in self.r(key)]

    def ideators(self):
        """The problem's panel of idea generators: {name: {"prompt", "agent", "batch"}} from [ideators.NAME]."""
        flat = {k.split(".", 1)[1]: v for k, v in self.cfg.items() if k.startswith("ideators.")}   # the fallback parser
        return {n: v for n, v in dict(self.cfg.get("ideators") or {}, **flat).items() if isinstance(v, dict)}

    def prompt_path(self, kind):
        """The problem's prompt for this kind of session, else the harness's default, else None."""
        own = self.cfg["prompts"].get(kind)
        if kind.startswith("ideator."):
            own = self.ideators().get(kind[8:], {}).get("prompt")
        for p in ([self.root / own] if own else []) + [PROMPTS / ("%s.md" % kind)]:
            if p.exists():
                return p
        return None

    def fill(self, kind, **fields):
        p = self.prompt_path(kind)
        if not p:
            raise FileNotFoundError("no %s prompt: set [prompts] %s in swarm.toml" % (kind, kind))
        text = p.read_text()
        for k, v in fields.items():
            text = text.replace("{{%s}}" % k, str(v))
        return text

    def command(self, name, i=None):
        """A hook's shell command, filled in, or '' when the problem has none. Only {id}, {card} and {python} are
        replaced, so other braces (${VAR}, awk '{...}') are left alone."""
        c = self.cfg["commands"].get(name) or ""
        if i is not None:
            c = c.replace("{id}", str(i)).replace("{card}", self.card_path(i))
        return c.replace("{python}", sys.executable)

    def hook(self, name, cwd, i=None, idea_file=None):
        """Run a hook. Returns the CompletedProcess, or None when the problem does not define it."""
        cmd = self.command(name, i)
        if not cmd:
            return None
        env = dict(os.environ, SWARM_IDEA_FILE=str(idea_file)) if idea_file else None
        return subprocess.run(cmd, shell=True, cwd=str(cwd), capture_output=True, text=True, env=env)
