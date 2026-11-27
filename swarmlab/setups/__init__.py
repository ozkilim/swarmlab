"""Swarm setups (architectures). A setup is a small module with:

    NAME = "classic"
    HELP = "one line"
    def processes(opts):          # -> [(process name, role name), ...] started by `swarm up`
    ROLES = {"worker": fn, ...}   # role name -> fn(lab, process_name); see swarmlab/roles.py for building blocks

`swarm up --setup NAME` picks a built-in one; `--setup path/to/my_setup.py` loads your own file, so you can try a
new architecture without touching the harness. Options come from `--workers N` and `--set key=value`.
"""
import importlib
import importlib.util
from pathlib import Path

BUILTIN = ("classic", "critic", "solo", "evolve")


def load(spec):
    """A setup module from a built-in name or a .py path."""
    if spec.endswith(".py") or "/" in spec:
        path = Path(spec).resolve()
        s = importlib.util.spec_from_file_location("swarm_setup_" + path.stem, path)
        mod = importlib.util.module_from_spec(s)
        s.loader.exec_module(mod)
    else:
        if spec not in BUILTIN:
            raise SystemExit("unknown setup %r (built in: %s; or give a .py path)" % (spec, ", ".join(BUILTIN)))
        mod = importlib.import_module("swarmlab.setups." + spec)
    for attr in ("NAME", "processes", "ROLES"):
        if not hasattr(mod, attr):
            raise SystemExit("setup %s does not define %s" % (spec, attr))
    return mod
