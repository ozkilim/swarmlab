"""Evolutionary search over ideas (in the spirit of FunSearch / AlphaEvolve), for problems with a score hook.

Each evolver repeats: take an open idea if one is queued (seeds, or ones you add), otherwise pick parent(s) from
the best merged ideas by tournament selection, have an agent propose one child (mutation, or crossover of two
parents), then test the child itself. The judge's score decides who survives into the next tournaments.

Options (--set key=value):
  population=8    how many of the best merged ideas can be parents
  tournament=3    ideas drawn per tournament (bigger = greedier)
  crossover=0.3   chance a child gets two parents instead of one
  fresh=0.1       chance of a brand-new idea from the ideator instead of a child (keeps diversity)
"""
import random
import time

from swarmlab import core, roles

NAME = "evolve"
HELP = "evolutionary search: tournament-pick parents by score, mutate/crossover a child, test it (needs a score hook)"


def processes(opts):
    return [("e%d" % k, "evolver") for k in range(1, int(opts.get("workers", 3)) + 1)] + [("merge", "merge")]


def tournament(pool, k, problem, rng):
    picks = rng.sample(pool, min(k, len(pool)))
    best = picks[0]
    for x in picks[1:]:
        if problem.better(x["score"], best["score"]):
            best = x
    return best


def choose_parents(lab, rng):
    pool = core.scored(lab.problem, statuses=("merged",))[:lab.opt("population", 8)]
    if not pool or rng.random() < lab.opt("fresh", 0.1):
        return []
    first = tournament(pool, lab.opt("tournament", 3), lab.problem, rng)
    if len(pool) > 1 and rng.random() < lab.opt("crossover", 0.3):
        second = tournament([x for x in pool if x["id"] != first["id"]], lab.opt("tournament", 3), lab.problem, rng)
        return [first["id"], second["id"]]
    return [first["id"]]


def evolve_step(lab, name, rng):
    """One generation step for one evolver. Returns what happened (for tests and logs)."""
    idea = core.claim(name)
    if not idea:
        parents = choose_parents(lab, rng)
        added = roles.mutate_once(lab, name + "-mut", parents) if parents else roles.ideate_once(lab, name + "-new", 1)
        idea = core.claim(name, pick=lambda x: x["id"] in added) if added else None
        if not idea:
            return "nothing proposed"
    return roles.work_once(lab, name, idea)


def evolver_loop(lab, name):
    rng = random.Random(lab.opt("seed", 0) or None)
    core.log("evolver %s starting" % name)
    while not core.stopping():
        if core.wait_if_paused():
            continue
        try:
            if evolve_step(lab, name, rng) == "nothing proposed":
                time.sleep(lab.opt("idle_sleep", 120))
        except RuntimeError as e:
            core.alert("evolver %s stopped: %s" % (name, e))
            return
    core.log("evolver %s stopping" % name)


ROLES = {"evolver": evolver_loop, "merge": lambda lab, name: roles.merger_loop(lab, name)}
