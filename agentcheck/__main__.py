import argparse, datetime, json, os, pathlib, subprocess, sys

import yaml

from .agent import run_task
from .clients import run_with_client
from .api import Api, HarnessError
from .grade import grade
from .models import AnthropicChat, OpenAIChat
from .report import build, load
from .scan import render, scan
from .spec import load_operations
from .truth import resolve

DEFAULT_MODEL = "claude-sonnet-5-5"
LOCAL_URL = "http://localhost:11434/v1"  # Ollama
CLIENTS = ("claude-code", "codex")  # agents the person already has; they use their own subscription


def load_tasks(path, split):
    with open(path, encoding="utf-8") as f:
        tasks = yaml.safe_load(f)["tasks"]
    return [t for t in tasks if split == "all" or t["split"] == split]


def check_tasks(tasks, ops):
    ids = [t["id"] for t in tasks]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate task ids")
    for t in tasks:
        op = ops.get(t["truth"]["op"])
        if op is None or op.is_write:
            raise ValueError(f"{t['id']}: truth must use a read operation from the spec")
        names = {p["name"] for p in op.params}
        args = set(t["truth"].get("args", {}))
        needed = {p["name"] for p in op.params if p.get("required")}
        if args - names or needed - args:
            raise ValueError(f"{t['id']}: wrong truth arguments for {op.id}")


def main():
    ap = argparse.ArgumentParser(prog="agentcheck")
    ap.add_argument("command", choices=["scan", "check", "truth", "run", "report", "regrade", "serve"])
    ap.add_argument("files", nargs="*", help="scan: spec file. report: before.jsonl [after.jsonl]")
    ap.add_argument("--json", action="store_true", help="scan: print every finding as JSON")
    ap.add_argument("--api", default="github")
    ap.add_argument("--split", choices=["dev", "holdout", "all"], default="dev")
    ap.add_argument("--task", help="run a single task id")
    ap.add_argument("--fixes", action="store_true", help="apply fixes/<api>.yaml")
    ap.add_argument("--trials", type=int, default=3)
    ap.add_argument("--max-turns", type=int, default=10)
    ap.add_argument("--provider", choices=["claude-code", "codex", "anthropic", "openai"], default="claude-code",
                    help="claude-code or codex: your own coding agent and subscription. anthropic: API key. "
                         "openai: any OpenAI-style server, such as Ollama")
    ap.add_argument("--base-url", default=LOCAL_URL, help=f"openai provider only (default {LOCAL_URL}, Ollama)")
    ap.add_argument("--model", help=f"default {DEFAULT_MODEL} for anthropic; required for openai; "
                                     "optional for claude-code and codex")
    ap.add_argument("--max-calls", type=int, default=20, help="claude-code and codex: API calls allowed per attempt")
    ap.add_argument("--root", help=argparse.SUPPRESS)
    ap.add_argument("--result", help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a.root:
        os.chdir(a.root)

    if a.command == "scan":
        if len(a.files) != 1:
            ap.error("scan needs one OpenAPI file")
        summary, found = scan(a.files[0])
        print(json.dumps({"summary": summary, "findings": found}, indent=1) if a.json else render(summary, found))
        return

    if a.command == "regrade":
        if len(a.files) != 1:
            ap.error("regrade needs one result file")
        return regrade(a.files[0], a.api)

    if a.command == "report":
        if len(a.files) not in (1, 2):
            ap.error("report needs one or two result files")
        print(build(*[load(f) for f in a.files]))
        return

    base, ops = load_operations(f"specs/{a.api}.json", f"fixes/{a.api}.yaml" if a.fixes else None)
    tasks = load_tasks(f"tasks/{a.api}.yaml", a.split)
    check_tasks(tasks, ops)
    if a.task:
        tasks = [t for t in tasks if t["id"] == a.task]
    if not tasks:
        ap.error("no matching tasks (try --split all)")
    if a.command == "check":
        print(f"{len(ops)} operations and {len(tasks)} tasks are valid.")
        return

    api = Api(base, os.environ.get("GITHUB_TOKEN") if a.api == "github" else os.environ.get("TARGET_API_TOKEN"),
              f"runs/cache/{a.api}")
    truths, bad = {}, 0
    for t in tasks:
        try:
            truths[t["id"]] = resolve(t, api, ops)
            if a.command == "truth":
                print(f"ok    {t['id']}: {truths[t['id']]}")
        except ValueError as e:
            bad += 1
            print(f"FIX   {e}")
    if bad:
        sys.exit(f"{bad} tasks need fixing. No model calls were made.")
    if a.command == "truth":
        return
    if a.command == "serve":
        if len(tasks) != 1 or not a.result:
            ap.error("serve needs --task and --result")
        import asyncio
        from .server import TaskSession, serve
        t = tasks[0]
        asyncio.run(serve(TaskSession(t, truths[t["id"]], ops, api, a.result, a.max_calls)))
        return

    if a.provider in CLIENTS:
        return run_clients(a, tasks, truths)
    chat = make_chat(a, ap)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    out = pathlib.Path(f"runs/{a.api}-{'after' if a.fixes else 'before'}-{stamp}.jsonl")
    print(f"{len(tasks) * a.trials} agent runs with {a.model} -> {out}")
    total = {"input": 0, "output": 0}
    with out.open("w", encoding="utf-8") as f:
        for t in tasks:
            for trial in range(1, a.trials + 1):
                row = {"task": t["id"], "split": t["split"], "trial": trial, "model": a.model, "provider": a.provider,
                       "max_turns": a.max_turns, "fixes": a.fixes, "truth": truths[t["id"]]}
                try:
                    answer, calls, usage = run_task(t["question"], ops, api, chat, a.max_turns)
                    passed, failure = grade(t, truths[t["id"]], answer, calls, ops)
                    row |= {"passed": passed, "failure": failure, "answer": answer, "calls": calls, "usage": usage}
                    total = {k: total[k] + usage[k] for k in total}
                except HarnessError as e:
                    row |= {"passed": False, "failure": None, "error": str(e)}
                f.write(json.dumps(row) + "\n")
                f.flush()
                print(f"{t['id']} #{trial}: {'ERROR ' + row['error'] if row.get('error') else 'pass' if row['passed'] else row['failure']}")
    print(f"Tokens: {total['input']:,} in, {total['output']:,} out")


def regrade(path, api_name):
    """Grade saved answers again with the current grader. Makes no API or model calls."""
    rows = load(path)
    tasks = {t["id"]: t for t in load_tasks(f"tasks/{api_name}.yaml", "all")}
    ops = load_operations(f"specs/{api_name}.json")[1]
    out = pathlib.Path(path).with_name(pathlib.Path(path).stem + "-regraded.jsonl")
    changed = 0
    with out.open("w", encoding="utf-8") as f:
        for r in rows:
            if not r.get("error"):
                passed, failure = grade(tasks[r["task"]], r["truth"], r.get("answer"), r.get("calls", []), ops)
                if (passed, failure) != (r["passed"], r["failure"]):
                    changed += 1
                    print(f"{r['task']} #{r['trial']}: {r['failure'] or 'pass'} -> {failure or 'pass'}")
                r |= {"passed": passed, "failure": failure, "regraded": True}
            f.write(json.dumps(r) + "\n")
    print(f"{changed} of {len(rows)} grades changed -> {out}")


def run_clients(a, tasks, truths):
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    out = pathlib.Path(f"runs/{a.api}-{'after' if a.fixes else 'before'}-{stamp}.jsonl")
    tmp = pathlib.Path("runs/tmp")
    tmp.mkdir(parents=True, exist_ok=True)
    print(f"{len(tasks) * a.trials} agent runs with {a.provider} -> {out}")
    print("Each run is a fresh session. It uses your own subscription limits, not an API key.")
    total = {"input": 0, "output": 0}
    with out.open("w", encoding="utf-8") as f:
        for t in tasks:
            for trial in range(1, a.trials + 1):
                row = {"task": t["id"], "split": t["split"], "trial": trial, "provider": a.provider,
                       "model": a.model or "default", "max_turns": a.max_turns, "max_calls": a.max_calls,
                       "fixes": a.fixes, "truth": truths[t["id"]]}
                try:
                    result, info = run_with_client(a.provider, t, a.api, a.fixes, a.model, a.max_calls,
                                                   tmp / f"{t['id']}-{trial}.json")
                    row |= result | {"usage": info["usage"], "turns": info["turns"], "client_model": info["model"],
                                     "cost_usd_if_billed": info["cost_usd_if_billed"],
                                     "final_text": info["final_text"]}
                    total = {k: total[k] + info["usage"][k] for k in total}
                except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
                    row |= {"passed": False, "failure": None, "error": str(e)}
                f.write(json.dumps(row) + "\n")
                f.flush()
                print(f"{t['id']} #{trial}: {'ERROR ' + row['error'] if row.get('error') else 'pass' if row['passed'] else row['failure']}")
    print(f"Tokens: {total['input']:,} in, {total['output']:,} out")


def make_chat(a, ap):
    if a.provider == "openai":
        if not a.model:
            ap.error("--model is required with --provider openai, for example --model qwen3:8b")
        return OpenAIChat(a.base_url, a.model, os.environ.get("MODEL_API_KEY"))
    a.model = a.model or DEFAULT_MODEL
    if not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("Set ANTHROPIC_API_KEY first. A Claude subscription does not cover these calls.\n"
                 "For a free run, use a local model: --provider openai --model <name> (see README).")
    import anthropic
    return AnthropicChat(anthropic.Anthropic(max_retries=4), a.model)


def cli():
    try:
        main()
    except (HarnessError, ValueError, FileNotFoundError) as e:
        sys.exit(f"Error: {e}")


if __name__ == "__main__":
    cli()
