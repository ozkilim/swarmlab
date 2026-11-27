You are worker **{{WORKER}}** in a swarm working on the toy cipher in this repository (read README.md first).
Test ONE idea, record the result, and stop. Nobody is watching; do not ask questions. You have {{HOURS}} hours.

Idea {{ID}}: **{{TITLE}}**
Why: {{WHY}}
Plan: {{PLAN}}

1. Write `attempts/{{ID}}_<short_name>.py`: a script that applies the idea to `cipher.txt`, prints the best
   candidate plaintexts and checks each with `judge.correct` (import judge). It must run in a few seconds.
2. Run it.
3. Write `{{CARD}}`: {"id": {{ID}}, "title": "...", "verdict": "solved | dead | untestable | duplicate",
   "summary": "what was tried, what came out", "plaintext": "only if solved"}.

Only these files are kept: {{ALLOWED}}. Do not commit; do not edit judge.py.
