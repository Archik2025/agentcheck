# Is your API agent ready?

agentcheck tells API owners whether AI agents can use their API. Give it an OpenAPI spec. It scans the text agents read, runs a real agent against the API, shows where the agent fails, and measures whether better descriptions fix it.
The main result is the before-and-after evidence, not a score.

Commands are in README.md. Run `python -m pytest -q` after every code change.

## Rules

- Never send a write request to a real API.
- Never type a correct answer into a task file. `truth` must fetch it.
- Every fix in `fixes/` must point to a failure seen in the main-task baseline.
- Do not run or read holdout results until the fixes are final. Do not tune after that.
- Do not change the agent, model, prompt, tools, limits or grader between a before and an after run.
- Report weak or negative results as they are.
- Ask before a run of more than 5 agent attempts. It uses the person's subscription or money.
- Use public APIs and public data only.
- Keep keys in environment variables. Never commit `runs/`.
- Assume users have no local model. Their own Claude Code or Codex is the agent.
- Writing style: short plain sentences. No em dashes. No filler.

## Status

Done: `scan`, a free spec check with no model. Any OpenAPI 3 file, JSON or YAML. Tested on GitHub, Stripe and Petstore.
Done: agent test. Claude Code or Codex through the MCP server (`serve`), or an API provider.
Done: web scanner in `docs/` (runs in the browser with Pyodide; run `scripts/build_site.py` after changing spec.py or scan.py). Not published yet.
Done: GitHub example. 15 endpoints, 20 main tasks, 5 holdout tasks. `truth --split all` passes.
Not done yet: no full agent baseline. The Codex runner is untested.

## Next steps

1. Run one task once. Read the saved calls and confirm the grade is right.
2. Write tasks from the spec automatically, with answers fetched from the API.
3. Run the GitHub baseline. Check every failure label by hand.
4. Try a public API with thin documentation. Write fixes from the failures, retest, then run holdout before and after.

Out of scope for version 1: login, dashboard, security testing.
