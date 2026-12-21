"""Model providers. Each keeps the conversation in its own format.

A provider has four methods:
  start(system, tools, question)
  step() -> (uses, usage)   uses: [(id, tool_name, args or None if args were not valid JSON)]
  add_results(results)      results: [{"id", "text", "is_error"}]
  nudge(text)
Failures of the model service raise HarnessError, so they never count against the agent.
"""
import json

import httpx

from .api import HarnessError

MAX_TOKENS = 4000


class AnthropicChat:
    """Claude through the Anthropic API. Needs ANTHROPIC_API_KEY. Billed per token."""

    def __init__(self, client, model):
        self.client, self.model = client, model

    def start(self, system, tools, question):
        self.system, self.tools = system, tools
        self.messages = [{"role": "user", "content": question}]

    def step(self):
        try:
            import anthropic
            errors = (anthropic.APIError,)
        except ImportError:
            errors = ()
        try:
            reply = self.client.messages.create(model=self.model, max_tokens=MAX_TOKENS, system=self.system,
                                                tools=self.tools, messages=self.messages)
        except errors as e:
            raise HarnessError(f"Model service failed: {e}") from e
        self.messages.append({"role": "assistant", "content": reply.content})
        uses = [(b.id, b.name, b.input if isinstance(b.input, dict) else None)
                for b in reply.content if b.type == "tool_use"]
        return uses, {"input": reply.usage.input_tokens, "output": reply.usage.output_tokens}

    def add_results(self, results):
        self.messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": r["id"], "content": r["text"], "is_error": r["is_error"]}
            for r in results]})

    def nudge(self, text):
        self.messages.append({"role": "user", "content": text})


class OpenAIChat:
    """Any server with an OpenAI-style /chat/completions endpoint and tool calling.

    Free choices: Ollama or LM Studio on your own machine. Some hosted services have free tiers.
    """

    def __init__(self, base_url, model, api_key=None, transport=None):
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        # Local models can be slow, so allow a long wait per turn.
        self.http = httpx.Client(base_url=base_url.rstrip("/"), headers=headers, timeout=900, transport=transport)
        self.model = model

    def start(self, system, tools, question):
        self.tools = [{"type": "function", "function": {
            "name": t["name"], "description": t["description"], "parameters": t["input_schema"]}} for t in tools]
        self.messages = [{"role": "system", "content": system}, {"role": "user", "content": question}]

    def step(self):
        body = {"model": self.model, "messages": self.messages, "tools": self.tools, "max_tokens": MAX_TOKENS}
        try:
            r = self.http.post("/chat/completions", json=body)
        except httpx.HTTPError as e:
            raise HarnessError(f"Model server failed: {e}") from e
        if r.status_code != 200:
            raise HarnessError(f"Model server returned {r.status_code}: {r.text[:300]}")
        try:
            data = r.json()
            msg = data["choices"][0]["message"]
        except (ValueError, KeyError, IndexError) as e:
            raise HarnessError(f"Model server sent an unexpected reply: {r.text[:300]}") from e
        calls = msg.get("tool_calls") or []
        for i, c in enumerate(calls):
            c.setdefault("id", f"call_{len(self.messages)}_{i}")
            c.setdefault("type", "function")
        self.messages.append({"role": "assistant", "content": msg.get("content") or "",
                              **({"tool_calls": calls} if calls else {})})
        uses = []
        for c in calls:
            fn = c.get("function") or {}
            raw = fn.get("arguments")
            try:
                args = json.loads(raw) if isinstance(raw, str) else (raw or {})
            except ValueError:
                args = None
            uses.append((c["id"], fn.get("name", ""), args if isinstance(args, dict) else None))
        u = data.get("usage") or {}
        return uses, {"input": u.get("prompt_tokens") or 0, "output": u.get("completion_tokens") or 0}

    def add_results(self, results):
        for r in results:
            self.messages.append({"role": "tool", "tool_call_id": r["id"], "content": r["text"]})

    def nudge(self, text):
        self.messages.append({"role": "user", "content": text})
