"""Classic plus a gatekeeper: new ideas arrive as 'proposed' and a critic session accepts or rejects each one
before any worker spends time on it. Meant to keep near-repeats of dead ideas out of the queue."""
from swarmlab import roles

NAME = "critic"
HELP = "classic, but a critic agent accepts or rejects every new idea before workers see it"


def processes(opts):
    procs = [("w%d" % k, "worker") for k in range(1, int(opts.get("workers", 3)) + 1)]
    return procs + [("ideator", "ideator"), ("critic", "critic"), ("merge", "merge")]


ROLES = {
    "worker": lambda lab, name: roles.worker_loop(lab, name),
    "ideator": lambda lab, name: roles.ideator_loop(lab, name, status="proposed"),
    "critic": lambda lab, name: roles.critic_loop(lab, name),
    "merge": lambda lab, name: roles.merger_loop(lab, name),
}
