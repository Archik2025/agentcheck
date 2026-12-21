"""Cut a large OpenAPI file down to the operations under test.

python scripts/slice_spec.py full.json specs/github.json repos/get issues/get ...
"""
import json, sys

METHODS = {"get", "post", "put", "patch", "delete"}


def inline(node, spec, seen=()):
    """Resolve $refs in place. Recursive schemas are cut to an open object."""
    if isinstance(node, list):
        return [inline(x, spec, seen) for x in node]
    if not isinstance(node, dict):
        return node
    ref = node.get("$ref")
    if isinstance(ref, str):
        if ref in seen:
            return {"type": "object"}
        target = spec
        for part in ref.removeprefix("#/").split("/"):
            target = target[part.replace("~1", "/").replace("~0", "~")]
        return inline(target, spec, (*seen, ref))
    return {k: inline(v, spec, seen) for k, v in node.items() if k not in ("example", "examples")}


def slice_spec(spec, wanted):
    out, found = {}, set()
    for path, item in spec["paths"].items():
        shared = item.get("parameters", [])
        for method, op in item.items():
            if method not in METHODS or op.get("operationId") not in wanted:
                continue
            found.add(op["operationId"])
            kept = {k: op[k] for k in ("operationId", "summary", "description") if k in op}
            kept["parameters"] = inline(shared + op.get("parameters", []), spec)
            if "requestBody" in op:
                kept["requestBody"] = inline(op["requestBody"], spec)
            kept["responses"] = {c: {"description": inline(r, spec).get("description", "")}
                                 for c, r in op.get("responses", {}).items()}
            out.setdefault(path, {})[method] = kept
    if missing := set(wanted) - found:
        sys.exit(f"Not in spec: {', '.join(sorted(missing))}")
    return {"openapi": spec["openapi"], "info": spec["info"], "servers": spec["servers"], "paths": out}


if __name__ == "__main__":
    source, target, *ops = sys.argv[1:]
    with open(source, encoding="utf-8") as f:
        result = slice_spec(json.load(f), ops)
    with open(target, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1)
    print(f"Wrote {len(ops)} operations to {target}")
