"""A panel of different idea generators instead of one. The problem declares them in swarm.toml ([ideators.NAME]:
a prompt, optionally an agent and a batch size each); whenever the queue runs low every member adds its batch in
turn, so the queue is always a fixed mix. A critic gates what they propose (--set critic=0: no critic), which
lets the members work without reading what was tried before: the critic removes the repeats afterwards."""
from swarmlab import roles
from swarmlab.setups import numbered

NAME = "panel"
HELP = "N workers + the problem's own panel of ideators ([ideators.NAME] in swarm.toml) + a critic + merger"


def gated(opts):
    return str(opts.get("critic", "1")) != "0"


def processes(opts):
    return (numbered(opts, "w", "worker") + [("panel", "panel")] + ([("critic", "critic")] if gated(opts) else [])
            + [("merge", "merge")])


ROLES = {
    "worker": roles.worker,
    "panel": lambda lab, name: roles.panel(lab, name, status="proposed" if gated(lab.opts) else None),
    "critic": roles.critic,
    "merge": roles.merger,
}
