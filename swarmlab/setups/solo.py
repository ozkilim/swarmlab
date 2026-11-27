"""No shared idea generator: each agent invents one idea and then tests it itself, over and over. Queued ideas
(seeds, or ones you add by hand) are taken first. Compares 'many independent researchers' with the queue setups."""
import time

from swarmlab import core, roles

NAME = "solo"
HELP = "N independent agents, each invents one idea then tests it itself (no shared ideator)"


def processes(opts):
    return [("s%d" % k, "solo") for k in range(1, int(opts.get("workers", 3)) + 1)] + [("merge", "merge")]


def solo_loop(lab, name):
    core.log("solo %s starting" % name)
    while not core.stopping():
        if core.wait_if_paused():
            continue
        idea = core.claim(name)
        if not idea:
            try:
                added = roles.ideate_once(lab, name + "-idea", 1)
            except RuntimeError as e:
                core.alert("solo %s stopped: %s" % (name, e))
                return
            idea = core.claim(name, pick=lambda x: x["id"] in added) if added else None
            if not idea:
                time.sleep(lab.opt("idle_sleep", 120))
                continue
        try:
            roles.work_once(lab, name, idea)
        except RuntimeError as e:
            core.update(idea["id"], status="open", attempts=idea["attempts"] - 1)
            core.alert("solo %s stopped: %s" % (name, e))
            return
    core.log("solo %s stopping" % name)


ROLES = {"solo": solo_loop, "merge": lambda lab, name: roles.merger_loop(lab, name)}
