"""One agent attempt at one task."""
import json

from .api import compact

MAX_CHARS = 40_000
SYSTEM = (
    "You answer questions using only the API tools provided. Do not answer from memory. "
    "When finished, call submit_answer exactly once. Give the bare answer with no explanation. "
    "If the thing asked about does not exist, set found to false."
)
SUBMIT = {
    "name": "submit_answer",
    "description": "Submit the final answer.",
    "input_schema": {
        "type": "object",
        "properties": {"found": {"type": "boolean"}, "answer": {"type": "string"}},
        "required": ["found", "answer"],
    },
}


def run_task(question, ops, api, chat, max_turns=10):
    """chat is a provider from models.py. Returns (answer or None, calls, usage)."""
    tools = [op.tool() for op in ops.values()] + [SUBMIT]
    by_tool = {op.tool_name: op for op in ops.values()}
    chat.start(SYSTEM, tools, question)
    calls, usage = [], {"input": 0, "output": 0}

    for _ in range(max_turns):
        uses, used = chat.step()
        usage = {k: usage[k] + used[k] for k in usage}
        if not uses:
            chat.nudge("Call submit_answer with your final answer.")
            continue
        results, answer = [], None
        for use_id, name, args in uses:
            if args is None:
                results.append(_result(use_id, "The tool arguments were not valid JSON.", True))
                continue
            if name == "submit_answer":
                answer = {"found": bool(args.get("found")), "answer": str(args.get("answer", ""))}
                continue
            op = by_tool.get(name)
            if op is None:
                results.append(_result(use_id, f"Unknown tool: {name}", True))
                continue
            status, data = api.call(op, args)
            calls.append({"op": op.id, "args": dict(args), "status": status})
            text = json.dumps(compact(data))
            if len(text) > MAX_CHARS:
                text = text[:MAX_CHARS] + "\n[Cut by the test harness. Ask for fewer results per page.]"
            if status != 200 and status in op.error_hints:
                text += f"\nHint: {op.error_hints[status]}"
            results.append(_result(use_id, f"HTTP {status}\n{text}" if status else text, status != 200))
        if answer is not None:
            return answer, calls, usage
        chat.add_results(results)
    return None, calls, usage


def _result(use_id, text, is_error):
    return {"id": use_id, "text": text, "is_error": is_error}
