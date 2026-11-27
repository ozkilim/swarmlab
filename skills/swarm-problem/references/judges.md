# Writing a judge the swarm cannot fool

Hundreds of agent sessions will see your judge's verdicts. Some will misread the problem, some will write buggy code
that prints the right-looking number, a few will "find" a solution by accident of a bug. The judge is what keeps
that out of your results. Design it the way you would design a referee for a contest with prize money.

**Recompute, never trust.** Read only the candidate (the solution file, the decryption, the graph) and compute the
verdict or the score from it and from the instance. Ignore any number the agent wrote into its card.

**Check every constraint, explicitly.** Range, type, uniqueness, size, feasibility. A knapsack scorer that forgets
the capacity check, or a colouring checker that does not check every edge, will be found out by the swarm within a
day, because an infeasible "solution" scores better than any feasible one.

**Malformed input is a bad score, not a crash.** For optimisation, print the worst score (0 for max-problems, a huge
number for min-problems) when the file is missing or broken; a crash just retries the idea.

**Out of reach.** The judge, the instance and `swarm.toml` must not match any pattern in `[result] allowed`, so a
worker's edits to them are thrown away. Doctor fails if any file a hook names (the judge, the scorer, an instance
they are passed) or the manifest matches an allowed pattern; a file the judge opens without naming it on the
command line is your job to keep out of `allowed`. Workers run the judge in their own
checkout; the harness runs it again on the files it is about to commit.

**Known answers stay hidden.** If you know the answer (a planted test problem, a benchmark optimum), store a hash or
keep it out of the repository; agents read every file.

**Planted test.** In `selftest`, run the judge on one candidate you know is right (must pass / score as expected)
and a few wrong ones (must fail): off by one, one constraint broken, empty, garbage.

**Fast.** The judge runs on every attempt. Keep it to seconds; if exact checking is slow, check what you can cheaply
in `check`/`score` and the rest in `test` after the merge.

**Research problems with no checkable answer** (e.g. "find a method behind this data"): judge by controls. The
attempt must run the same procedure on shuffled or synthetic inputs and report where the real input falls; the
check hook can require those fields in the card and that the real result beats every control before `solved` is
allowed. Kryptos does exactly this (`swarm/check_card.py` + the worker brief).
