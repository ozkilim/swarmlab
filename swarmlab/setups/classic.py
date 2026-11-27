"""The original swarm: N workers on a shared queue, one ideator that tops the queue up, one merger."""
from swarmlab import roles
from swarmlab.setups import numbered

NAME = "classic"
HELP = "N workers + 1 ideator (tops up the queue when it runs low) + merger"


def processes(opts):
    ideator = [("ideator", "ideator")] if str(opts.get("ideator", "1")) != "0" else []
    return numbered(opts, "w", "worker") + ideator + [("merge", "merge")]


ROLES = {"worker": roles.worker, "ideator": roles.ideator, "merge": roles.merger}
