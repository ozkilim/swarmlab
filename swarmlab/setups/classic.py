"""The original swarm: N workers on a shared queue, one ideator that tops the queue up, one merger."""
from swarmlab import roles

NAME = "classic"
HELP = "N workers + 1 ideator (tops up the queue when it runs low) + merger"


def processes(opts):
    procs = [("w%d" % k, "worker") for k in range(1, int(opts.get("workers", 3)) + 1)]
    if str(opts.get("ideator", "1")) != "0":
        procs.append(("ideator", "ideator"))
    return procs + [("merge", "merge")]


ROLES = {
    "worker": lambda lab, name: roles.worker_loop(lab, name),
    "ideator": lambda lab, name: roles.ideator_loop(lab, name),
    "merge": lambda lab, name: roles.merger_loop(lab, name),
}
