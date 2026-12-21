"""Work out correct answers from the API itself, so no answer is typed by hand."""
from .api import HarnessError

NOT_FOUND = {"not_found": True}


def dig(data, path):
    for key in path.split("."):
        data = data.get(key) if isinstance(data, dict) else None
    return data


def resolve(task, api, ops):
    t = task["truth"]
    op, args = ops[t["op"]], dict(t.get("args", {}))
    if t.get("all_pages"):
        data, page = [], 1
        while True:
            status, chunk = api.call(op, {**args, "per_page": 100, "page": page})
            if status != 200:
                break
            data += chunk
            if len(chunk) < 100:
                break
            page += 1
    else:
        status, data = api.call(op, args)

    if t.get("expect") == "not_found":
        # Some endpoints say "not found" with another status, e.g. 422 for an unknown commit.
        if status == t.get("not_found_status", 404):
            return NOT_FOUND
        if status == 200 and "where" in t and not _filter(data, t["where"]):
            return NOT_FOUND
        raise ValueError(f"{task['id']}: expected nothing, but the API returned data (status {status})")
    if status != 200:
        raise ValueError(f"{task['id']}: truth call returned {status}")

    if "where" in t:
        data = _filter(data, t["where"])
    if t.get("count"):
        return {"value": len(data)}
    if t.get("max_key"):
        return {"value": max(data, key=data.get)}
    if isinstance(data, list):
        if len(data) != 1 and not t.get("collect"):
            raise ValueError(f"{task['id']}: expected one match, found {len(data)}")
        if t.get("collect"):
            return {"value": sorted(dig(x, t["select"]) for x in data)}
        data = data[0]
    value = dig(data, t["select"])
    if value is None:
        raise ValueError(f"{task['id']}: '{t['select']}' is empty in the API response")
    return {"value": value}


def _filter(rows, where):
    return [r for r in rows if all(dig(r, k) == v for k, v in where.items())]


__all__ = ["resolve", "NOT_FOUND", "HarnessError"]
