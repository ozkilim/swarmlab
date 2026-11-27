"""No shared idea generator: each agent invents one idea and then tests it itself, over and over. Queued ideas
(seeds, or ones you add by hand) are taken first. Compares 'many independent researchers' with the queue setups."""
from swarmlab import roles
from swarmlab.setups import numbered

NAME = "solo"
HELP = "N independent agents, each invents one idea then tests it itself (no shared ideator)"


def processes(opts):
    return numbered(opts, "s", "solo") + [("merge", "merge")]


def solo(lab, name):
    roles.loop(lab, name, lambda: roles.claim_and_work(lab, name, lambda: roles.ideate_once(lab, name + "-idea", 1)))


ROLES = {"solo": solo, "merge": roles.merger}
