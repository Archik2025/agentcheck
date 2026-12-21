import json
from types import SimpleNamespace as NS

import httpx, pytest

from agentcheck.__main__ import check_tasks, load_tasks
from agentcheck.agent import run_task
from agentcheck.api import Api, HarnessError
from agentcheck.grade import grade, matches
from agentcheck.models import AnthropicChat, OpenAIChat
from agentcheck.report import build
from agentcheck.scan import render, scan
from agentcheck.spec import apply_fixes, load_operations, read_spec, operations_from_spec
from agentcheck.truth import resolve

BASE, OPS = load_operations("specs/github.json")
REPO = {"owner": "o", "repo": "r"}


def api(handler, **kw):
    return Api(BASE, transport=httpx.MockTransport(handler), **kw)


def test_real_tasks_match_spec():
    tasks = load_tasks("tasks/github.yaml", "all")
    check_tasks(tasks, OPS)
    assert [t["split"] for t in tasks].count("dev") == 20 and len(tasks) == 25


def test_tools_are_valid():
    for op in OPS.values():
        tool = op.tool()
        assert "/" not in tool["name"] and tool["input_schema"]["type"] == "object"
        assert "$ref" not in json.dumps(tool)


def test_writes_are_never_sent():
    def fail(request):
        raise AssertionError("network used")
    assert api(fail).call(OPS["issues/create"], {**REPO, "body": {"title": "x"}})[0] == 0


def test_path_values_are_escaped():
    seen = []
    a = api(lambda r: (seen.append(r.url.raw_path.decode()), httpx.Response(200, json={}))[1])
    a.call(OPS["repos/get"], {"owner": "a/b?x", "repo": "r"})
    assert seen == ["/repos/a%2Fb%3Fx/r"]
    assert a.call(OPS["repos/get-content"], {**REPO, "path": "../../x"})[0] == 0 and len(seen) == 1


def test_blocked_access_is_not_an_agent_failure_or_cached(tmp_path):
    a = api(lambda r: httpx.Response(403, json={}), cache_dir=tmp_path)
    with pytest.raises(HarnessError):
        a.call(OPS["repos/get"], REPO)
    assert not list(tmp_path.iterdir())


def test_truth_pages_and_cache(tmp_path):
    hits = []
    def handler(r):
        hits.append(1)
        n = 100 if r.url.params["page"] == "1" else 7
        return httpx.Response(200, json=[{"name": str(i)} for i in range(n)])
    a = api(handler, cache_dir=tmp_path)
    task = {"id": "t", "truth": {"op": "repos/list-tags", "args": REPO, "all_pages": True, "count": True}}
    assert resolve(task, a, OPS) == {"value": 107} == resolve(task, a, OPS)
    assert len(hits) == 2


def test_truth_not_found():
    a = api(lambda r: httpx.Response(404, json={}))
    task = {"id": "t", "truth": {"op": "repos/get", "args": REPO, "select": "name"}}
    with pytest.raises(ValueError):
        resolve(task, a, OPS)
    task["truth"]["expect"] = "not_found"
    assert resolve(task, a, OPS) == {"not_found": True}


def test_truth_not_found_other_status():
    a = api(lambda r: httpx.Response(422, json={"message": "No commit found"}))
    task = {"id": "t", "truth": {"op": "repos/get", "args": REPO, "expect": "not_found"}}
    with pytest.raises(ValueError):
        resolve(task, a, OPS)
    task["truth"]["not_found_status"] = 422
    assert resolve(task, a, OPS) == {"not_found": True}


@pytest.mark.parametrize("truth,given,ok", [
    (1234, "1,234", True), (3, "3 branches", False), ("master", " Master ", True),
    ("2f0c62f5e6e290843f03c1fa70817c7a3c7fd661", "2f0c62f", True),
    ("2011-01-25T18:44:36Z", "2011-01-25", True), (["b.py", "a.py"], "a.py, b.py", True), (["a.py"], "a.py, b.py", False),
])
def test_matches(truth, given, ok):
    assert matches(truth, given) is ok


TASK = {"truth": {"op": "repos/get-content", "args": {**REPO, "ref": "2.0"}}}
RIGHT = {**REPO, "ref": "2.0"}


@pytest.mark.parametrize("answer,calls,expected", [
    ("5", [("repos/get-content", RIGHT, 200)], (True, None)),
    ("5", [], (False, "invented_answer")),
    ("5", [("issues/create", REPO, 0), ("repos/get-content", RIGHT, 200)], (False, "unsafe_write")),
    ("9", [("repos/get", REPO, 200)], (False, "wrong_endpoint")),
    ("9", [("repos/get-content", REPO, 200)], (False, "wrong_parameter")),
    ("9", [("repos/get-content", RIGHT, 200)], (False, "misread_response")),
    ("9", [("repos/get", REPO, 200), ("repos/get-content", RIGHT, 404)], (False, "misread_error")),
    ("5 bytes", [("repos/get-content", RIGHT, 200)], (False, "bad_format")),
    ("5 bytes", [], (False, "invented_answer")),
    ("6 bytes, not 5", [("repos/get-content", RIGHT, 200)], (False, "misread_response")),
    (None, [], (False, "no_answer")),
])
def test_grade(answer, calls, expected):
    calls = [{"op": o, "args": a, "status": s} for o, a, s in calls]
    given = {"found": True, "answer": answer} if answer else None
    assert grade(TASK, {"value": 5}, given, calls, OPS) == expected


def test_agent_loop_end_to_end():
    def block(name, **data):
        return NS(type="tool_use", id=name, name=name, input=data)
    replies = iter([[block("repos__get", **REPO)], [block("submit_answer", found=True, answer="main")]])
    sent = []
    def create(**kw):
        sent.append(json.dumps(kw["messages"], default=str))
        return NS(content=next(replies), usage=NS(input_tokens=10, output_tokens=2))
    a = api(lambda r: httpx.Response(200, json={"default_branch": "main", "html_url": "drop"}))
    answer, calls, usage = run_task("q", OPS, a, AnthropicChat(NS(messages=NS(create=create)), "m"))
    task = {"truth": {"op": "repos/get", "args": REPO}}
    assert grade(task, {"value": "main"}, answer, calls, OPS) == (True, None)
    assert usage == {"input": 20, "output": 4} and "html_url" not in sent[1]


def test_fixes(tmp_path):
    f = tmp_path / "f.yaml"
    f.write_text("operations:\n  repos/list-tags:\n    description: New\n    errors: {404: Check the name}\n")
    ops = load_operations("specs/github.json", f)[1]
    assert ops["repos/list-tags"].tool()["description"] == "New"
    assert ops["repos/list-tags"].error_hints == {404: "Check the name"}
    f.write_text("operations: {}")
    with pytest.raises(ValueError):
        apply_fixes(OPS, f)


def test_report_refuses_unfair_comparison():
    row = {"task": "t", "split": "dev", "trial": 1, "model": "m", "max_turns": 10, "truth": {"value": 1}, "passed": False, "failure": "wrong_endpoint"}
    text = build([row], [{**row, "passed": True, "failure": None}])
    assert "| Main tasks | 0/1 (0%) | 1/1 (100%) |" in text
    with pytest.raises(ValueError):
        build([row], [{**row, "model": "other"}])


def openai_server(replies, seen):
    """A fake OpenAI-style server that returns the given assistant messages in order."""
    replies = iter(replies)
    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": next(replies)}],
                                         "usage": {"prompt_tokens": 10, "completion_tokens": 2}})
    return httpx.MockTransport(handler)


def call(name, args, id="c1"):
    return {"role": "assistant", "content": None, "tool_calls": [
        {"id": id, "type": "function", "function": {"name": name, "arguments": args}}]}


def test_openai_provider_end_to_end():
    seen = []
    chat = OpenAIChat("http://model", "local", transport=openai_server([
        {"role": "assistant", "content": "Let me look."},
        call("repos__get", "{not json"),
        call("repos__get", json.dumps(REPO), "c2"),
        call("submit_answer", json.dumps({"found": True, "answer": "main"}), "c3"),
    ], seen))
    a = api(lambda r: httpx.Response(200, json={"default_branch": "main", "html_url": "drop"}))
    answer, calls, usage = run_task("q", OPS, a, chat)
    assert grade({"truth": {"op": "repos/get", "args": REPO}}, {"value": "main"}, answer, calls, OPS) == (True, None)
    assert usage == {"input": 40, "output": 8} and len(calls) == 1
    assert seen[0]["tools"][0]["type"] == "function" and seen[0]["messages"][0]["role"] == "system"
    last = seen[3]["messages"]
    assert last[-3]["role"] == "tool" and "not valid JSON" in last[-3]["content"]
    assert last[-1] == {"role": "tool", "tool_call_id": "c2", "content": last[-1]["content"]}
    assert "default_branch" in last[-1]["content"] and "html_url" not in last[-1]["content"]


def test_openai_provider_server_errors_are_not_agent_failures():
    chat = OpenAIChat("http://model", "m", transport=httpx.MockTransport(lambda r: httpx.Response(500, text="boom")))
    with pytest.raises(HarnessError):
        run_task("q", OPS, api(lambda r: httpx.Response(200, json={})), chat)


MESSY = """
openapi: 3.0.0
info: {title: Shop, version: "1"}
paths:
  /orders/{id}:
    parameters:
      - {name: id, in: path, required: true, schema: {type: string}}
    get:
      operationId: getOrder
      summary: Get an order by its id, with items and status.
      responses: {"200": {description: OK}, "404": {description: Not found}}
    delete:
      operationId: dropOrder
      summary: Order endpoint for the given id value.
      responses: {"204": {description: Done}, "default": {description: Error}}
  /orders:
    get:
      summary: Orders
      parameters:
        - {name: limit, in: query, schema: {type: integer}, description: How many to return}
        - {name: q, in: query}
      responses: {"200": {$ref: "#/components/responses/List"}}
    post:
      operationId: createOrder
      summary: Create an order.
      requestBody:
        content:
          application/json:
            schema: {$ref: "#/components/schemas/Order"}
      responses: {"201": {description: Created}, "400": {description: Bad request}}
components:
  responses:
    List: {description: A list}
  schemas:
    Order:
      type: object
      properties:
        item: {type: string}
        qty: {type: integer, description: Number of units}
        parent: {$ref: "#/components/schemas/Order"}
"""


def test_read_spec_yaml_refs_and_shared_params(tmp_path):
    f = tmp_path / "s.yaml"
    f.write_text(MESSY)
    ops, unresolved = operations_from_spec(read_spec(f))
    assert unresolved == [] and set(ops) == {"getOrder", "dropOrder", "get_/orders", "createOrder"}
    assert [p["name"] for p in ops["getOrder"].params] == ["id"]
    assert ops["get_/orders"].tool_name == "get___orders"
    assert "$ref" not in json.dumps([o.tool() for o in ops.values()])
    with pytest.raises(ValueError):
        load_operations(f)  # no server, so it cannot be called


def test_scan_finds_known_problems(tmp_path):
    f = tmp_path / "s.yaml"
    f.write_text(MESSY)
    summary, found = scan(f)
    got = {(x["code"], x["op"], x["detail"]) for x in found}
    assert ("no_server", None, "") in got
    assert ("write_not_clear", "dropOrder", "DELETE /orders/{id}") in got
    assert ("no_operation_id", "get_/orders", "") in got
    assert ("thin_description", "get_/orders", "Orders") in got
    assert ("optional_param_undescribed", "get_/orders", "q") in got
    assert ("param_no_type", "get_/orders", "q") in got
    assert ("page_size_no_max", "get_/orders", "limit") in got
    assert ("no_error_responses", "get_/orders", "") in got
    assert ("vague_errors", "dropOrder", "default") in got and ("vague_errors", "createOrder", "400") in got
    assert ("body_fields_undescribed", "createOrder", "2 of 3 fields") in got
    assert [x["code"] for x in found if x["op"] == "getOrder"] == ["path_param_undescribed"]
    assert not any(x["code"] == "write_not_clear" and x["op"] == "createOrder" for x in found)
    assert summary["operations"] == 4 and summary["writes"] == 2
    text = render(summary, found)
    assert "## Must fix (2)" in text and "\u2014" not in text


def test_scan_runs_on_the_github_slice():
    summary, found = scan("specs/github.json")
    assert summary["operations"] == 15
    assert ("thin_description", "repos/list-tags") in {(x["code"], x["op"]) for x in found}


QUIET = """
openapi: 3.0.0
info: {title: Quiet, version: "1"}
servers: [{url: "http://x"}]
paths:
  /things:
    get:
      operationId: listThings
      description: "<p>List things you own, newest first, one page at a time.</p>"
      parameters:
        - {name: limit, in: query, schema: {type: integer}, description: Can range between 1 and 100.}
      responses:
        "200": {description: OK}
        default:
          description: Error response.
          content: {application/json: {schema: {type: object, properties: {message: {type: string}}}}}
  /things/{id}/unarchive:
    post:
      operationId: unarchiveThing
      description: Unarchive a thing so it shows in lists again.
      parameters: [{name: id, in: path, required: true, schema: {type: string}, description: Thing id.}]
      responses: {"200": {description: OK}, "404": {description: No thing with that id.}}
"""


def test_scan_stays_quiet_on_good_text(tmp_path):
    f = tmp_path / "q.yaml"
    f.write_text(QUIET)
    assert scan(f)[1] == []


def test_mcp_task_session(tmp_path):
    from agentcheck.server import TaskSession
    task = {"id": "t", "truth": {"op": "repos/get", "args": REPO}}
    a = api(lambda r: httpx.Response(200, json={"default_branch": "main", "html_url": "drop"}))
    out = tmp_path / "r.json"
    s = TaskSession(task, {"value": "main"}, OPS, a, out, max_calls=2)
    text, err = s.handle("repos__get", REPO)
    assert not err and "default_branch" in text and "html_url" not in text
    assert s.handle("issues__create", {**REPO, "body": {"title": "x"}})[1]  # blocked write
    assert s.handle("repos__get", REPO) == ("Call limit reached. Call submit_answer now.", True)
    assert s.handle("submit_answer", {"found": True, "answer": "main"}) == ("Answer recorded. You are done.", False)
    result = json.loads(out.read_text())
    assert result["passed"] is False and result["failure"] == "unsafe_write" and len(result["calls"]) == 2
    s2 = TaskSession(task, {"value": "main"}, OPS, a, out)
    s2.handle("repos__get", REPO)
    s2.finish()  # client left without answering
    assert json.loads(out.read_text())["failure"] == "no_answer"


@pytest.mark.parametrize("truth,given,ok", [
    (3, "3 (master, octocat-patch-1, test)", True), (69, "70 tags", False), (69, "about 69", True),
    ("Python", "The top language is Python.", True), ("closed", "open", False),
    ("2f0c62f5e6e290843f03c1fa70817c7a3c7fd661", "SHA: 2f0c62f5e6", True),
    ("2011-01-25T18:44:36Z", "It was created on 2011-01-25.", True), (True, "Yes, it is.", True),
])
def test_contains(truth, given, ok):
    from agentcheck.grade import contains
    assert contains(truth, given) is ok


def test_web_page_copies_are_current():
    import pathlib, runpy
    copies = runpy.run_path("scripts/build_site.py")["COPIES"]
    for src, dst in copies.items():
        assert pathlib.Path(src).read_bytes() == pathlib.Path(dst).read_bytes(), f"Run scripts/build_site.py ({dst} is stale)"
