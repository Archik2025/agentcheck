"""Free check of an OpenAPI file for agent readiness. No model and no network.

It reads the text an agent would see and flags what tends to trip agents up.
It does not prove an agent will succeed. The agent test does that.
"""
import difflib, json, re

from .spec import operations_from_spec, parse_spec, read_spec

# level: "fix" blocks or misleads agents. "improve" makes mistakes more likely.
CHECKS = {
    "no_server": ("fix", "No server URL", "The agent test cannot call the API."),
    "unresolved_ref": ("fix", "Broken or external $ref", "Parts of the schema are missing from what the agent sees."),
    "no_description": ("fix", "Operation has no description", "The agent sees only a tool name."),
    "write_not_clear": ("fix", "Changes data, but the text does not say so", "Agents only see the text, not the HTTP method."),
    "required_param_undescribed": ("fix", "Required parameter has no description", "The agent must guess what to send."),
    "path_param_undescribed": ("improve", "Path parameter has no description", "Usually clear from the path, but the agent must guess its format."),
    "thin_description": ("improve", "Operation description is very short", "Short text gives little help choosing between tools."),
    "same_description": ("improve", "Same description as another operation", "The agent cannot tell them apart."),
    "similar_operations": ("improve", "Description is nearly the same as another", "The agent may pick the wrong one."),
    "optional_param_undescribed": ("improve", "Optional parameter has no description", "The agent may misuse or skip it."),
    "param_no_type": ("improve", "Parameter has no type", "The agent may send the wrong kind of value."),
    "page_size_no_max": ("improve", "Page size has no stated maximum", "Agents ask for too much or page wrongly."),
    "no_error_responses": ("improve", "No error responses documented", "The agent cannot tell what went wrong."),
    "vague_errors": ("improve", "Error response has no useful text", "The agent cannot recover from the error."),
    "body_fields_undescribed": ("improve", "Request body fields have no description", "The agent must guess field meanings."),
    "no_operation_id": ("improve", "No operationId", "The tool name is made up from the path."),
    "large_tool": ("improve", "Very large tool definition", "It uses a lot of the agent's context for one tool."),
    "large_tool_set": ("improve", "Large tool set", "Agents choose tools less reliably from big sets. Consider a smaller set for agents."),
}
# How to fix each problem, in plain words, with an example where it helps.
FIXES = {
    "no_server": "Add a servers entry with the API's base URL, for example https://api.example.com/v1.",
    "unresolved_ref": "Make every $ref point to a definition in the same file, or bundle the spec into one file.",
    "no_description": "Write one or two sentences: what it does or returns, and when to use it instead of a similar "
                      "endpoint. Example: \"Returns one customer by ID. To search by email, use List customers.\"",
    "write_not_clear": "Start with what it changes. Example: \"Refunds a charge. This moves money and cannot be undone.\"",
    "required_param_undescribed": "Say what the value is, its format and where to get it. "
                                  "Example: \"The customer's ID, as returned by Create customer, like cus_123.\"",
    "path_param_undescribed": "Say what the value is and its format. Example: \"The order ID, like ord_123.\"",
    "thin_description": "Add what it returns, its limits, and how it differs from endpoints that look similar.",
    "same_description": "Make each description say what is different, such as the object it works on.",
    "similar_operations": "Make the first sentence of each say how they differ.",
    "optional_param_undescribed": "Say what it changes and what happens if it is left out.",
    "param_no_type": "Add a type (string, integer, boolean). If only some values are allowed, list them as an enum.",
    "page_size_no_max": "State the maximum and the default, for example \"Max 100, default 30\", "
                        "and say how to get the next page.",
    "no_error_responses": "Document the common errors (400, 404, 429) with one sentence each on what went wrong.",
    "vague_errors": "Say the cause and the fix. Example: \"404: No repository with that owner and name. "
                    "Check the spelling.\"",
    "body_fields_undescribed": "Describe each field an agent may need to fill in.",
    "no_operation_id": "Add an operationId such as listOrders. Agents see it as the tool's name.",
    "large_tool": "Trim the request schema to the fields agents need, or split the endpoint in two.",
    "large_tool_set": "Offer agents a smaller set of the most useful endpoints, for example an MCP server "
                      "with 10 to 30 tools.",
}
WRITE_WORDS = re.compile(
    r"\b(un|re|de)?(creat|add|invalidat|updat|edit|modif|chang|delet|remov|replac|set|post|send|upload|cancel|archiv|merg|"
    r"clos|lock|transfer|insert|submit|writ|patch|enabl|disabl|start|stop|assign|renam|mov|reset|revok|"
    r"reject|refund|uninstall|install|activat|deactivat|place|pay|captur|confirm|approv|verif|void|finaliz|"
    r"attach|detach|apply|applies|releas|redeem|mark|expir|accept|declin|run|retry|resum|paus|publish|schedul|"
    r"book|buy|purchas|subscrib|unsubscrib|link|unlink|regist|invit|generat|process|execut|trigger|sign|"
    r"connect|disconnect|sync|import|reopen|resolv|dismiss|restor|rotat|reserv|charg|authoriz|increment|"
    r"decrement|migrat|duplicat|clon|copy|fail|succeed|reverse|deliver|ship|fund|top.?up|credit|debit)", re.I)
PAGE_MAX = re.compile(r"\bmax|up to \d|at most|no more than|between \d+ and \d+|range|\d+\s*(-|to)\s*\d+", re.I)
TAGS = re.compile(r"<[^>]+>")
PAGE_SIZE = {"per_page", "page_size", "pagesize", "limit", "size", "max_results", "maxresults", "count", "top"}
VAGUE = {"", "response", "error", "default", "unexpected error", "ok", "default response", "error response",
         "failure", "failed", "bad request"}
CHARS_PER_TOKEN = 3  # rough; tokenizers differ by model
BIG_TOOL_CHARS = 8000
BIG_SET_TOKENS = 20000
BIG_SET_OPS = 50
SIMILAR = 0.9
MAX_COMPARE = 400


def scan(spec_path):
    """Return (summary, findings). Each finding is {"code", "op", "detail"}."""
    return scan_spec(read_spec(spec_path), str(spec_path))


def scan_text(text):
    """Scan spec text and return JSON for the web page. Errors come back as {"error": ...}."""
    try:
        summary, found = scan_spec(parse_spec(text))
    except (ValueError, RecursionError) as e:
        return json.dumps({"error": str(e)})
    checks = {c: {"level": lv, "label": label, "why": why, "fix": FIXES[c]}
              for c, (lv, label, why) in CHECKS.items()}
    return json.dumps({"summary": summary, "findings": found, "checks": checks, "report": render(summary, found)})


def scan_spec(spec, spec_path="spec"):
    ops, unresolved = operations_from_spec(spec)
    found = []

    def add(code, op=None, detail=""):
        found.append({"code": code, "op": op, "detail": detail})

    if not spec.get("servers"):
        add("no_server")
    for ref in unresolved:
        add("unresolved_ref", detail=ref)

    texts = {}
    for op_id, op in ops.items():
        raw = op.raw
        text = TAGS.sub("", op.description).strip()
        texts[op_id] = text
        if not raw.get("operationId"):
            add("no_operation_id", op_id)
        if not text:
            add("no_description", op_id)
        elif len(text) < 40:
            add("thin_description", op_id, text)
        if op.is_write and op.method not in ("head", "options") and not WRITE_WORDS.search(text):
            add("write_not_clear", op_id, f"{op.method.upper()} {op.path}")

        for p in op.params:
            name, where = p.get("name", "?"), p.get("in", "?")
            if where in ("header", "cookie"):
                continue  # usually auth or tracing, set by the client
            desc = (p.get("description") or "").strip()
            schema = p.get("schema") or {}
            if not desc:
                code = ("path_param_undescribed" if where == "path" else
                        "required_param_undescribed" if p.get("required") else "optional_param_undescribed")
                add(code, op_id, name)
            if not (schema.get("type") or schema.get("enum") or any(k in schema for k in ("oneOf", "anyOf", "allOf"))):
                add("param_no_type", op_id, name)
            if name.lower() in PAGE_SIZE and schema.get("type") in ("integer", "number") \
                    and "maximum" not in schema and not PAGE_MAX.search(desc):
                add("page_size_no_max", op_id, name)

        codes = {str(c) for c in raw.get("responses", {})}
        errors = {c: r for c, r in raw.get("responses", {}).items() if str(c)[0] in "45" or str(c) == "default"}
        if codes and not errors:
            add("no_error_responses", op_id)
        for code, resp in errors.items():
            resp = resp if isinstance(resp, dict) else {}
            text_e = (resp.get("description") or "").strip().rstrip(".").casefold()
            has_schema = any(isinstance(m, dict) and m.get("schema") for m in (resp.get("content") or {}).values())
            if text_e in VAGUE and not has_schema:
                add("vague_errors", op_id, str(code))

        props = (op.body or {}).get("properties") or {}
        bare = [k for k, v in props.items() if isinstance(v, dict) and not v.get("description")]
        if bare:
            add("body_fields_undescribed", op_id, f"{len(bare)} of {len(props)} fields")

        size = len(json.dumps(op.tool()))
        if size > BIG_TOOL_CHARS:
            add("large_tool", op_id, f"about {size // CHARS_PER_TOKEN:,} tokens")

    _compare(texts, add)

    total_chars = len(json.dumps([op.tool() for op in ops.values()]))
    tokens = total_chars // CHARS_PER_TOKEN
    if tokens > BIG_SET_TOKENS or len(ops) > BIG_SET_OPS:
        add("large_tool_set", detail=f"{len(ops)} tools, about {tokens:,} tokens")

    info = spec.get("info", {})
    summary = {
        "title": info.get("title", spec_path), "version": info.get("version", ""),
        "operations": len(ops), "writes": sum(o.is_write for o in ops.values()),
        "tokens": tokens, "compared": len(ops) <= MAX_COMPARE,
    }
    return summary, found


def _compare(texts, add):
    seen = {}
    for op_id, text in texts.items():
        if text and text.casefold() in seen:
            add("same_description", op_id, f"same as {seen[text.casefold()]}")
        elif text:
            seen[text.casefold()] = op_id
    items = [(k, v[:200].casefold()) for k, v in texts.items() if v]
    firsts = {k: re.split(r"[.\n]", v, maxsplit=1)[0].casefold() for k, v in texts.items()}
    if len(items) > MAX_COMPARE:
        return
    for i, (a, ta) in enumerate(items):
        for b, tb in items[i + 1:]:
            if ta == tb:
                continue
            m = difflib.SequenceMatcher(None, ta, tb)
            # Different first sentences ("Delete a user" vs "Update a user") are enough to tell them apart.
            if m.quick_ratio() >= SIMILAR and m.ratio() >= SIMILAR and firsts[a] == firsts[b]:
                add("similar_operations", b, f"close to {a}")


def render(summary, found, limit=5):
    """Plain markdown report."""
    out = [f"# Agent readiness scan: {summary['title']} {summary['version']}".rstrip(), "",
           f"{summary['operations']} operations, {summary['writes']} of them change data. "
           f"Tool definitions take about {summary['tokens']:,} tokens (rough estimate).", "",
           "This scan reads the text an agent sees. It used no model and no network. "
           "It cannot prove an agent will succeed. Run the agent test for that.", ""]
    for level, heading in (("fix", "Must fix"), ("improve", "Should improve")):
        codes = [c for c, (lv, _, _) in CHECKS.items() if lv == level and any(f["code"] == c for f in found)]
        n = sum(1 for f in found if CHECKS[f["code"]][0] == level)
        out += [f"## {heading} ({n})", ""]
        if not codes:
            out += ["Nothing found.", ""]
            continue
        out += ["| Check | Count | Why it matters | Examples |", "|---|---|---|---|"]
        for c in codes:
            hits = [f for f in found if f["code"] == c]
            ex = [_where(f) for f in hits[:limit]]
            more = f" and {len(hits) - limit} more" if len(hits) > limit else ""
            out.append(f"| {CHECKS[c][1]} | {len(hits)} | {CHECKS[c][2]} | {'; '.join(ex)}{more} |")
        out.append("")
    if not summary["compared"]:
        out += [f"Similar descriptions were not compared. The spec has more than {MAX_COMPARE} operations.", ""]
    out.append("Use --json for every finding.")
    return "\n".join(out) + "\n"


def _where(f):
    text = f"`{f['op']}`" if f["op"] else ""
    if f["detail"]:
        detail = f["detail"].replace("|", "/").replace("\n", " ")
        detail = detail if len(detail) <= 60 else detail[:57] + "..."
        text = f"{text} ({detail})" if text else detail
    return text
