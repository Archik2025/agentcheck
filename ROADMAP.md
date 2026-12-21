# Roadmap

What to improve next, most useful first. Tick items off as they land.

## Make it useful to more people
- [ ] **Automatic test questions.** Generate agent-test questions from any spec, so the agent test works on a new API with one command. Today someone writes them by hand.
- [ ] **One command for the whole test:** `agentcheck test spec.yaml` runs truth, the agent and the report together.
- [ ] **Readable agent-test report.** An HTML or PDF page like the web scanner's: pass rate, each failure explained, the calls that led to it.
- [ ] **Test an MCP server directly**, not just an API spec. Companies shipping MCP servers have no easy way to prove they work.
- [ ] **Suggested rewrites.** For each weak description, show a better one the user can copy.

## Prove it works
- [ ] **Before-and-after case study.** Pick an API with thin docs, run the agent test, fix the descriptions, run again, publish the numbers.
- [ ] **Test Codex** against a real Codex install (support is built but untested).
- [ ] **A second public example** beside GitHub, ideally one with weaker docs.

## Easier to install and use
- [ ] **Publish to PyPI** so `pipx install` works.
- [ ] **GitHub Action** that scans a spec on every pull request and comments with the result.
- [ ] **Scan from a link in the command line**, not just a file.
- [ ] **Swagger 2 support**, by converting it automatically.

## Web scanner
- [ ] **Shareable results**: a link that reopens a result (kept in the link itself, still never uploaded).
- [ ] **Compare two specs** (before and after) side by side.
- [ ] **Set the "Get a full audit" link** (`AUDIT_URL` in `docs/index.html`) once an offer page exists.
- [ ] **Simple visit counts** that respect privacy, to see whether anyone uses it.

## Getting it seen
- [ ] **Sample audit report** to show clients.
- [ ] **Launch post** with the GitHub result (57 of 60, and the tag-counting failure).
- [ ] **Share in communities and directories:** Hacker News (Show HN), Product Hunt, Reddit, dev.to, AI-tool and MCP directories.
