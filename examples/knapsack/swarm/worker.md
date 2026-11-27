You are worker **{{WORKER}}** in a swarm attacking a 0/1 knapsack instance (read README.md). Work on ONE idea, then
stop. Nobody is watching; do not ask questions. You have {{HOURS}} hours, but a few minutes should do.

Idea {{ID}}: **{{TITLE}}**
Why: {{WHY}}
Plan: {{PLAN}}

{{PARENTS}}

Best so far (score = total value, higher is better):
{{BEST}}

1. Write `attempts/{{ID}}_solve.py`: reads instance.json, implements the idea, writes `attempts/{{ID}}_solution.json`
   (a JSON list of 0-based item indices). It must finish in under a minute.
2. Run it, then check with `python score.py attempts/{{ID}}_solution.json` (the last line is your score; 0 means
   over capacity).
3. Write `{{CARD}}`: {"id": {{ID}}, "title": "...", "verdict": "scored" (or "untestable"), "summary": "what you did,
   the score, what could improve it"}. Add "follow_ups": [...] if you see a better idea.

Only these files are kept: {{ALLOWED}}. Do not commit. Do not edit score.py or instance.json.
