"""Turn an OpenAPI slice, plus optional fixes, into tools an agent can call."""
import copy, json, re
from dataclasses import dataclass, field

import yaml


@dataclass
class Operation:
    id: str
    method: str
    path: str
    description: str
    params: list
    body: dict | None = None
    error_hints: dict = field(default_factory=dict)
    raw: dict = field(default_factory=dict, repr=False)  # the operation as written in the spec

    @property
    def tool_name(self):
        # Model APIs accept letters, digits, _ and - only, up to 64 characters.
        return re.sub(r"[^A-Za-z0-9_-]", "_", self.id.replace("/", "__"))[:64]

    @property
    def is_write(self):
        return self.method != "get"

    def tool(self):
        props, required = {}, []
        for p in self.params:
            schema = copy.deepcopy(p.get("schema", {"type": "string"}))
            if p.get("description"):
                schema["description"] = p["description"]
            props[p["name"]] = schema
            if p.get("required"):
                required.append(p["name"])
        if self.body:
            props["body"] = self.body
            required.append("body")
        return {"name": self.tool_name, "description": self.description,
                "input_schema": {"type": "object", "properties": props, "required": required}}


METHODS = ("get", "put", "post", "patch", "delete", "head", "options")


MAX_REF_DEPTH = 4  # deeper nested schemas are cut to an open object


def read_spec(spec_path):
    """Load an OpenAPI 3 file, JSON or YAML. $refs are resolved later, per operation."""
    with open(spec_path, encoding="utf-8") as f:
        return parse_spec(f.read(), str(spec_path))


def parse_spec(text, name="The spec"):
    """Parse OpenAPI 3 text, JSON or YAML."""
    try:
        spec = json.loads(text)
    except ValueError:
        try:
            spec = yaml.safe_load(text)
        except yaml.YAMLError as e:
            raise ValueError(f"{name} is not valid JSON or YAML") from e
    if not isinstance(spec, dict) or not isinstance(spec.get("paths"), dict):
        raise ValueError(f"{name} is not an OpenAPI file. It has no 'paths' section.")
    if "swagger" in spec:
        raise ValueError(f"{name} is Swagger 2. Convert it to OpenAPI 3 first, for example at converter.swagger.io.")
    return spec


def _inline(node, spec, unresolved, seen=()):
    """Fill in local $refs. Refs that are broken or external are listed in unresolved."""
    if isinstance(node, list):
        return [_inline(x, spec, unresolved, seen) for x in node]
    if not isinstance(node, dict):
        return node
    ref = node.get("$ref")
    if isinstance(ref, str):
        if not ref.startswith("#/"):
            unresolved.add(ref)
            return {"type": "object"}
        if ref in seen or len(seen) >= MAX_REF_DEPTH:
            return {"type": "object"}
        target = spec
        try:
            for part in ref[2:].split("/"):
                target = target[part.replace("~1", "/").replace("~0", "~")]
        except (KeyError, TypeError):
            unresolved.add(ref)
            return {"type": "object"}
        return _inline(target, spec, unresolved, (*seen, ref))
    return {k: _inline(v, spec, unresolved, seen) for k, v in node.items()}


def operations_from_spec(spec):
    """Every operation, keyed by operationId (or a made-up id). Returns (ops, unresolved refs)."""
    ops, unresolved = {}, set()
    for path, item in spec["paths"].items():
        item = _inline(item, spec, unresolved, ()) if "$ref" in item else item
        shared = _inline(item.get("parameters", []), spec, unresolved)
        for method in METHODS:
            op = item.get(method)
            if not isinstance(op, dict):
                continue
            own = _inline(op.get("parameters", []), spec, unresolved)
            params = {(p.get("name"), p.get("in")): p for p in shared + own}
            text = "\n\n".join(x for x in (op.get("summary"), op.get("description")) if x)
            content = _inline(op.get("requestBody", {}), spec, unresolved).get("content", {})
            media = content.get("application/json") or next(iter(content.values()), {})
            raw = {**op, "responses": _inline(op.get("responses", {}), spec, unresolved, ())}
            op_id = op.get("operationId") or f"{method}_{path}"
            ops[op_id] = Operation(op_id, method, path, text, copy.deepcopy(list(params.values())),
                                   media.get("schema"), raw=raw)
    return ops, sorted(unresolved)


def load_operations(spec_path, fixes_path=None):
    spec = read_spec(spec_path)
    ops, _ = operations_from_spec(spec)
    if not spec.get("servers"):
        raise ValueError(f"{spec_path} has no server URL, so its API cannot be called")
    if fixes_path:
        apply_fixes(ops, fixes_path)
    return spec["servers"][0]["url"], ops


def apply_fixes(ops, fixes_path):
    with open(fixes_path, encoding="utf-8") as f:
        fixes = (yaml.safe_load(f) or {}).get("operations") or {}
    if not fixes:
        raise ValueError(f"{fixes_path} has no fixes yet. Run the baseline and read the failures first.")
    for op_id, fix in fixes.items():
        if op_id not in ops:
            raise ValueError(f"Fix for unknown operation: {op_id}")
        if unknown := set(fix) - {"description", "parameters", "errors"}:
            raise ValueError(f"{op_id}: unknown fix keys {sorted(unknown)}")
        op = ops[op_id]
        op.description = fix.get("description", op.description)
        op.error_hints = {int(k): v for k, v in (fix.get("errors") or {}).items()}
        by_name = {p["name"]: p for p in op.params}
        for name, text in (fix.get("parameters") or {}).items():
            if name not in by_name:
                raise ValueError(f"{op_id}: fix for unknown parameter {name}")
            by_name[name]["description"] = text
