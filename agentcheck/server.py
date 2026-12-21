"""MCP server for one task. Lets Claude Code, Codex or any MCP client act as the agent.

The client sees the API's operations as tools, plus submit_answer. Writes are blocked.
Every call is recorded here, so the grade does not depend on what the client reports.
When the client submits or disconnects, the graded result is written to a JSON file.
"""
import json

import mcp.server.stdio
import mcp.types as types
from mcp.server.lowlevel import Server

from .agent import MAX_CHARS, SUBMIT
from .api import HarnessError, compact
from .grade import grade


class TaskSession:
    def __init__(self, task, truth, ops, api, result_path, max_calls=20):
        self.task, self.truth, self.ops, self.api = task, truth, ops, api
        self.result_path, self.max_calls = result_path, max_calls
        self.tools = [op.tool() for op in ops.values()] + [SUBMIT]
        self.by_tool = {op.tool_name: op for op in ops.values()}
        self.calls, self.answer, self.error = [], None, None

    def handle(self, name, args):
        """Return (text, is_error)."""
        if self.answer is not None:
            return "Your answer is already recorded. You are done.", True
        if not isinstance(args, dict):
            return "The tool arguments were not valid JSON.", True
        if name == "submit_answer":
            self.answer = {"found": bool(args.get("found")), "answer": str(args.get("answer", ""))}
            self.finish()
            return "Answer recorded. You are done.", False
        op = self.by_tool.get(name)
        if op is None:
            return f"Unknown tool: {name}", True
        if len(self.calls) >= self.max_calls:
            return "Call limit reached. Call submit_answer now.", True
        try:
            status, data = self.api.call(op, args)
        except HarnessError as e:
            self.error = str(e)
            return "The test setup failed. Stop and call submit_answer with found false.", True
        self.calls.append({"op": op.id, "args": dict(args), "status": status})
        text = json.dumps(compact(data))
        if len(text) > MAX_CHARS:
            text = text[:MAX_CHARS] + "\n[Cut by the test harness. Ask for fewer results per page.]"
        if status != 200 and status in op.error_hints:
            text += f"\nHint: {op.error_hints[status]}"
        return (f"HTTP {status}\n{text}" if status else text), status != 200

    def finish(self):
        passed, failure = grade(self.task, self.truth, self.answer, self.calls, self.ops)
        result = {"answer": self.answer, "calls": self.calls, "passed": passed, "failure": failure}
        if self.error:
            result |= {"passed": False, "failure": None, "error": self.error}
        with open(self.result_path, "w", encoding="utf-8") as f:
            json.dump(result, f)


async def serve(session):
    server = Server("agentcheck")

    @server.list_tools()
    async def list_tools():
        return [types.Tool(name=t["name"], description=t["description"], inputSchema=t["input_schema"])
                for t in session.tools]

    # The API judges its own inputs, as in a direct run, so the SDK does not check them first.
    @server.call_tool(validate_input=False)
    async def call_tool(name, arguments):
        text, is_error = session.handle(name, arguments)
        return types.CallToolResult(content=[types.TextContent(type="text", text=text)], isError=is_error)

    try:
        async with mcp.server.stdio.stdio_server() as (read, write):
            await server.run(read, write, server.create_initialization_options())
    finally:
        if session.answer is None:
            session.finish()  # disconnected without answering
