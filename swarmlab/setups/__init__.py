"""Swarm setups (architectures). A setup is a small module with:

    NAME = "classic"
    HELP = "one line"
    def processes(opts):          # -> [(process name, role name), ...], started by `swarm up`
    ROLES = {"worker": fn, ...}   # role name -> fn(lab, process_name); building blocks are in swarmlab/roles.py

`swarm up --setup NAME` picks a built-in one; `--setup path/to/my_setup.py` loads your own file, so you can try a
new architecture without touching the harness. Options come from `--workers N` and `--set key=value`.
"""
import importlib
import importlib.util
from pathlib import Path

BUILTIN = ("classic", "critic", "panel", "solo", "evolve")


def numbered(opts, prefix, role):
    """`--workers N` processes named prefix1..prefixN running `role`."""
    return [("%s%d" % (prefix, k), role) for k in range(1, int(opts.get("workers", 3)) + 1)]


def load(spec):
    """A setup module from a built-in name or a .py path."""
    if spec in BUILTIN:
        mod = importlib.import_module("swarmlab.setups." + spec)
    elif spec.endswith(".py"):
        path = Path(spec).resolve()
        s = importlib.util.spec_from_file_location("swarm_setup_" + path.stem, path)
        mod = importlib.util.module_from_spec(s)
        s.loader.exec_module(mod)
    else:
        raise SystemExit("unknown setup %r (built in: %s; or give a .py path)" % (spec, ", ".join(BUILTIN)))
    missing = [a for a in ("NAME", "processes", "ROLES") if not hasattr(mod, a)]
    if missing:
        raise SystemExit("setup %s does not define %s" % (spec, ", ".join(missing)))
    return mod
