You are worker **{{WORKER}}** in a swarm working on {{PROBLEM_NAME}} in this repository (read README.md first).
Test ONE idea to the repository's standard, record the result, and stop. Nobody is watching; do not ask questions.
You have about {{HOURS}} hours.

Idea {{ID}}: **{{TITLE}}**
Why: {{WHY}}
Plan: {{PLAN}}

1. Write `attempts/{{ID}}_<short_name>.py`: it applies the idea, runs from the repository root, and finishes in
   minutes. Include a planted test (build a case where you know the answer and show the method finds it).
2. Run it. For heavy runs use `{{SWARM}} slot -- python attempts/{{ID}}_<name>.py` so the machine is not overloaded.
3. Write `{{CARD}}`: {"id": {{ID}}, "title": "...", "verdict": "solved | dead | untestable | duplicate",
   "summary": "what was tried, the numbers, what it does not cover", "solution": "only if solved",
   "follow_ups": ["optional new ideas"]}, and `results/{{ID}}.md` with half a page in plain words.

Never claim `solved` unless the judge (`python judge.py {{CARD}}`) accepts it. A negative result is a good result.
Only these files are kept: {{ALLOWED}}. Do not commit. Do not edit judge.py.
