"""Run one task with a coding agent the person already has, using their own subscription.

Each attempt is a fresh, headless session. The agent's built-in tools are turned off where the
client allows it, so it can only reach the API through the agentcheck MCP server.
"""
import json, os, pathlib, shutil, subprocess, sys

from .agent import SYSTEM

TIMEOUT = 900


def run_with_client(client, task, api_name, fixes, model, max_calls, result_path):
    """Return (row fields, usage). Raises RuntimeError if the client could not run."""
    root = str(pathlib.Path.cwd())
    serve_args = ["-m", "agentcheck", "serve", "--root", root, "--api", api_name, "--task", task["id"],
                  "--result", str(result_path), "--max-calls", str(max_calls)] + (["--fixes"] if fixes else [])
    pathlib.Path(result_path).unlink(missing_ok=True)
    if client == "claude-code":
        out = _claude(serve_args, task["question"], model)
    elif client == "codex":
        out = _codex(serve_args, task["question"], model)
    else:
        raise RuntimeError(f"Unknown client: {client}")
    if not pathlib.Path(result_path).exists():
        raise RuntimeError(f"{client} finished but the agentcheck server never started. Output: {out['raw'][-500:]}")
    with open(result_path, encoding="utf-8") as f:
        result = json.load(f)
    return result, out


def _need(cmd):
    if not shutil.which(cmd):
        raise RuntimeError(f"'{cmd}' is not installed or not on PATH")


def _claude(serve_args, question, model):
    _need("claude")
    config = {"mcpServers": {"agentcheck": {
        "command": sys.executable, "args": serve_args,
        "env": {"GITHUB_TOKEN": "${GITHUB_TOKEN:-}", "TARGET_API_TOKEN": "${TARGET_API_TOKEN:-}"}}}}
    cmd = ["claude", "-p", question,
           "--system-prompt", SYSTEM,
           "--mcp-config", json.dumps(config), "--strict-mcp-config",
           "--tools", "",                       # no built-in tools: no shell, no web
           "--allowedTools", "mcp__agentcheck",
           "--permission-mode", "dontAsk",
           "--output-format", "stream-json", "--verbose", "--no-session-persistence"]
    if model:
        cmd += ["--model", model]
    # Claude Code connects --mcp-config servers in the background by default, so the first
    # model request can go out before our tools exist. Make it wait for the connection.
    env = {**os.environ, "MCP_CONNECTION_NONBLOCKING": "false"}
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT, env=env)
    events = []
    for line in p.stdout.splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            continue
    init = next((e for e in events if e.get("type") == "system" and e.get("subtype") == "init"), None)
    data = next((e for e in reversed(events) if e.get("type") == "result"), None)
    if init is None or data is None:
        raise RuntimeError(f"claude failed (exit {p.returncode}): {(p.stderr or p.stdout)[-500:]}")
    servers = {m.get("name"): m.get("status") for m in init.get("mcp_servers") or []}
    if servers.get("agentcheck") != "connected":
        raise RuntimeError(f"claude did not connect to the agentcheck server (status: {servers.get('agentcheck')})")
    if data.get("is_error") and not (data.get("modelUsage") or {}):
        raise RuntimeError(f"claude: {data.get('result')}")
    usage = data.get("usage") or {}
    models = list((data.get("modelUsage") or {}).keys())
    return {"raw": p.stdout, "model": ",".join(models) or model or "default",
            "usage": {"input": (usage.get("input_tokens") or 0) + (usage.get("cache_read_input_tokens") or 0)
                      + (usage.get("cache_creation_input_tokens") or 0),
                      "output": usage.get("output_tokens") or 0},
            "turns": data.get("num_turns"), "cost_usd_if_billed": data.get("total_cost_usd"),
            "final_text": (data.get("result") or "")[:2000]}


def _codex(serve_args, question, model):
    """Codex CLI. Not yet tested against a real Codex install."""
    _need("codex")
    toml_args = "[" + ",".join(json.dumps(a) for a in serve_args) + "]"
    cmd = ["codex", "exec", "--json", "--skip-git-repo-check", "--sandbox", "read-only",
           "-c", f"mcp_servers.agentcheck.command={json.dumps(sys.executable)}",
           "-c", f"mcp_servers.agentcheck.args={toml_args}",
           "-c", 'mcp_servers.agentcheck.env_vars=["GITHUB_TOKEN","TARGET_API_TOKEN"]',
           "-c", 'approval_policy="never"']
    if model:
        cmd += ["-m", model]
    cmd.append(f"{SYSTEM}\n\nUse only the agentcheck tools.\n\n{question}")
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT, env=os.environ)
    usage = {"input": 0, "output": 0}
    for line in p.stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        u = event.get("usage") if isinstance(event, dict) else None
        if isinstance(u, dict):
            usage["input"] += u.get("input_tokens") or 0
            usage["output"] += u.get("output_tokens") or 0
    if p.returncode != 0 and not usage["input"]:
        raise RuntimeError(f"codex failed (exit {p.returncode}): {(p.stderr or p.stdout)[-500:]}")
    return {"raw": p.stdout, "model": model or "default", "usage": usage, "turns": None,
            "cost_usd_if_billed": None, "final_text": ""}
