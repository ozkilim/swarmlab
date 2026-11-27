"""Evolutionary search over ideas (in the spirit of FunSearch / AlphaEvolve), for problems with a score hook.

Each evolver repeats: take an open idea if one is queued (seeds, or ones you add), otherwise pick parent(s) from
the best merged ideas by tournament selection, have an agent propose one child (mutation, or crossover of two
parents), then test the child itself. The judge's score decides who survives into the next tournaments.

Options (--set key=value):
  population=8    how many of the best merged ideas can be parents
  tournament=3    ideas drawn per tournament (bigger = greedier)
  crossover=0.3   chance a child gets two parents instead of one
  fresh=0.1       chance of a brand-new idea from the ideator instead of a child (keeps diversity)
  merge_sleep=30  recommended: children can only use parents that are merged
"""
import random

from swarmlab import core, roles
from swarmlab.setups import numbered

NAME = "evolve"
HELP = "evolutionary search: tournament-pick parents by score, mutate/crossover a child, test it (needs a score hook)"


def processes(opts):
    return numbered(opts, "e", "evolver") + [("merge", "merge")]


def tournament(lab, pool, rng):
    picks = rng.sample(pool, min(lab.opt("tournament", 3), len(pool)))
    best = picks[0]
    for x in picks[1:]:
        if lab.problem.better(x["score"], best["score"]):
            best = x
    return best


def choose_parents(lab, rng):
    """[] (make a fresh idea), [parent] or [parent, parent], by tournament among the best merged ideas."""
    pool = core.scored(lab.problem, statuses=("merged",))[:lab.opt("population", 8)]
    if not pool or rng.random() < lab.opt("fresh", 0.1):
        return []
    first = tournament(lab, pool, rng)
    rest = [x for x in pool if x["id"] != first["id"]]
    if rest and rng.random() < lab.opt("crossover", 0.3):
        return [first["id"], tournament(lab, rest, rng)["id"]]
    return [first["id"]]


def propose_child(lab, name, rng):
    parents = choose_parents(lab, rng)
    return roles.mutate_once(lab, name + "-mut", parents) if parents else roles.ideate_once(lab, name + "-new", 1)


def evolver(lab, name):
    rng = random.Random(lab.opt("seed", 0) or None)
    roles.loop(lab, name, lambda: roles.claim_and_work(lab, name, lambda: propose_child(lab, name, rng)))


ROLES = {"evolver": evolver, "merge": roles.merger}
