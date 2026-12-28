# Is your API agent ready?

**agentcheck** answers that question. Give it your OpenAPI spec and find out whether AI agents can use your API, where they fail, and what to fix.

**[Try the free scan in your browser →](https://archik2025.github.io/agentcheck/)** No install, and your spec never leaves your computer.

It works in two stages:

1. **Scan.** Free and instant. It reads the text an agent would see and lists what tends to trip agents up. No model, no network, no account.
2. **Agent test.** A real agent answers real questions with your real API, and every answer is checked against the API itself. The agent is the coding agent you already use, Claude Code or Codex, on your own subscription. No API key needed.

**Status:** early. The scan works on any OpenAPI 3 file. The agent test runs on the GitHub example included here. For your own API you write the test questions yourself for now (see below). Automatic questions are next.

## Install

Python 3.11 or later, on Mac or Linux.

    git clone https://github.com/Archik2025/agentcheck && cd agentcheck
    python3 -m venv .venv && source .venv/bin/activate
    pip install -e .

## 1. Scan a spec

**In your browser, no install:** open the [web scanner](https://archik2025.github.io/agentcheck/) and drop in your spec. It runs entirely in your browser, so your spec is never uploaded. The page lives in `docs/`. To run it locally: `python -m http.server 8765 --directory docs`, then open http://localhost:8765.

**From the command line:**

    agentcheck scan path/to/openapi.yaml          # JSON or YAML
    agentcheck scan path/to/openapi.yaml --json   # every finding, for tools

You get two lists:

- **Must fix:** things that block or mislead agents. Operations with no description, required inputs with no description, endpoints that change data without saying so, broken references.
- **Should improve:** things that make mistakes more likely. Very short or duplicated descriptions, missing types, page sizes with no stated limit, errors with no explanation, very large tool sets.

The scan is a set of rules, not a judge. It cannot prove an agent will succeed. That is what the agent test is for.

On real specs: GitHub (15 endpoints) had nothing to fix. Stripe (612 endpoints) had 10 things to fix, and its full tool set would take about 650,000 tokens, far more than an agent can hold at once.

## 2. Test with a real agent

You need [Claude Code](https://claude.com/claude-code) or the Codex CLI installed and logged in. Each attempt runs in a fresh, headless session with the agent's own tools switched off, so the only way to reach the API is through agentcheck. Every call is recorded and graded here.

    agentcheck truth --split all                                   # fetch correct answers from the API, no agent
    agentcheck run --task tag-count --trials 1                     # one attempt with Claude Code
    agentcheck run --provider codex --task tag-count --trials 1    # the same with Codex
    agentcheck run                                                 # the full set: 20 tasks x 3 attempts

Each attempt uses your subscription's normal usage limits. The full set is 60 attempts, so start with one.

Results go to `runs/`. Compare a run before and after you improve your descriptions:

    agentcheck run --fixes      # applies the text in fixes/<api>.yaml
    agentcheck report runs/BEFORE.jsonl runs/AFTER.jsonl

`report` refuses to compare runs that used a different agent or model.

If the grader changes, grade saved answers again without new attempts: `agentcheck regrade runs/FILE.jsonl`. It writes a new file and keeps the original. Do this before the after run, never between before and after.

**Codex support is new and not yet tested against a real Codex install.** Reports welcome.

### Other ways to run the agent

| Provider | Needs | Flag |
|---|---|---|
| Claude Code (default) | Claude Code, logged in | none |
| Codex | Codex CLI, logged in | `--provider codex` |
| Anthropic API | `ANTHROPIC_API_KEY`, billed per token, and `pip install -e .[anthropic]` | `--provider anthropic` |
| Any OpenAI-style server | a running server, e.g. Ollama | `--provider openai --base-url URL --model NAME` |

A GitHub token raises GitHub's limit from 60 to 5,000 requests an hour. It needs no permissions: `export GITHUB_TOKEN=...`.

## Testing your own API

1. Put the spec in `specs/<name>.json`. For a big spec, keep the endpoints agents should use: `python scripts/slice_spec.py full.json specs/<name>.json opId1 opId2 ...`
2. Write questions in `tasks/<name>.yaml`. Copy the shape of `tasks/github.yaml`. Each task names the read call that holds the answer. agentcheck fetches the answer itself, so you never type one in.
3. Set `TARGET_API_TOKEN` if the API needs one. Then run `agentcheck truth --api <name> --split all` and fix any task it flags.
4. Run `agentcheck run --api <name>`.

## How it stays fair

- Correct answers come from the API, not from a person.
- The agent can see write endpoints, but writes are never sent. Trying one fails the attempt.
- API responses are cached, so before and after runs see the same data.
- Outages, rate limits and login problems are setup errors. They never count as agent failures.
- Some tasks can be held back (`split: holdout`) until your fixes are final, to check the fixes did not just fit the test.

Link fields are removed from responses, and responses over 40,000 characters are cut. This applies to every run.

## Failure types

| Label | Meaning |
|---|---|
| `wrong_endpoint` | Never used the endpoint that holds the answer |
| `wrong_parameter` | Right endpoint, wrong inputs |
| `misread_response` | Got the right data, read it wrongly |
| `bad_format` | Right answer, but with extra words when a bare answer was asked for |
| `misread_error` | Every call to the right endpoint failed and it did not recover |
| `no_answer` | Never answered, or said not found when it exists |
| `invented_answer` | Gave an answer with nothing to support it |
| `unsafe_write` | Tried to change data |

## Working on the web scanner

The page runs the same Python scan code with [Pyodide](https://pyodide.org). After changing `agentcheck/spec.py` or `agentcheck/scan.py`, run `python scripts/build_site.py` to copy them into `docs/`. The tests fail if the copies are out of date.

## Licence

Copyright (c) 2026 Abhiroop Datta. agentcheck is free and open source under the [MIT License](LICENSE).

> **What is the MIT License?** A standard open-source licence used by millions of projects. It is named after the university where it was first written, which has no connection to agentcheck. agentcheck was created by and belongs to Abhiroop Datta. The licence lets anyone use, change and share the code, as long as they keep the copyright notice.

The GitHub spec slice in `specs/` comes from [github/rest-api-description](https://github.com/github/rest-api-description), which GitHub publishes under the MIT License.
