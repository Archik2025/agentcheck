"""Read-only API client. Writes are never sent."""
import hashlib, json, pathlib, re
from urllib.parse import quote

import httpx


class HarnessError(Exception):
    """Our setup failed (rate limit, outage). Must never count as an agent failure."""


class Api:
    def __init__(self, base_url, token=None, cache_dir=None, transport=None):
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "agent-api-check"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self.base = base_url.rstrip("/")
        self.http = httpx.Client(headers=headers, timeout=30, transport=transport, follow_redirects=True)
        self.cache = pathlib.Path(cache_dir) if cache_dir else None

    def call(self, op, args):
        """Return (status, data). Status 0 means the request was not sent."""
        if op.is_write:
            return 0, {"error": "Blocked: this test environment is read-only. Nothing was changed."}
        path, query = op.path, {}
        for p in op.params:
            value = args.get(p["name"])
            if value is None:
                if p["in"] == "path":
                    return 0, {"error": f"Missing required path parameter: {p['name']}"}
                continue
            if p["in"] == "path":
                text = str(value)
                if ".." in text.split("/"):
                    return 0, {"error": f"Invalid value for {p['name']}"}
                path = path.replace("{%s}" % p["name"], quote(text, safe="/" if p["name"] == "path" else ""))
            elif p["in"] == "query":
                query[p["name"]] = str(value).lower() if isinstance(value, bool) else value
        return self._get(self.base + path, query)

    def _get(self, url, query):
        key = hashlib.sha256(json.dumps([url, query], sort_keys=True).encode()).hexdigest()
        file = self.cache / f"{key}.json" if self.cache else None
        if file and file.exists():
            saved = json.loads(file.read_text(encoding="utf-8"))
            return saved["status"], saved["data"]
        try:
            r = self.http.get(url, params=query)
        except httpx.HTTPError as e:
            raise HarnessError(f"Request failed: {e}") from e
        # All targets are public, so 403 means our token, network or rate limit.
        if r.status_code in (401, 403, 429) or r.status_code >= 500:
            raise HarnessError(f"API returned {r.status_code}. Check the token and rate limit.")
        try:
            data = r.json()
        except ValueError:
            data = {"text": r.text}
        if file:
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(json.dumps({"url": url, "query": query, "status": r.status_code, "data": data}), encoding="utf-8")
        return r.status_code, data


def compact(data):
    """Drop link fields, which are most of the payload and never needed for an answer."""
    if isinstance(data, list):
        return [compact(x) for x in data]
    if isinstance(data, dict):
        return {k: compact(v) for k, v in data.items() if not re.search(r"(^|_)url$|^_links$|^node_id$", k)}
    return data
