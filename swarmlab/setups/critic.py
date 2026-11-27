"""Classic plus a gatekeeper: new ideas arrive as 'proposed' and a critic session accepts or rejects each one
before any worker spends time on it. Meant to keep near-repeats of dead ideas out of the queue."""
from swarmlab import roles
from swarmlab.setups import numbered

NAME = "critic"
HELP = "classic, but a critic agent accepts or rejects every new idea before workers see it"


def processes(opts):
    return numbered(opts, "w", "worker") + [("ideator", "ideator"), ("critic", "critic"), ("merge", "merge")]


ROLES = {
    "worker": roles.worker,
    "ideator": lambda lab, name: roles.ideator(lab, name, status="proposed"),
    "critic": roles.critic,
    "merge": roles.merger,
}
