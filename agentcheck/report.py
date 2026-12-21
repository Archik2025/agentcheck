"""Before-and-after summary from two result files."""
import json
from collections import Counter

from .grade import FAILURES


def load(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def rate(rows):
    done = [r for r in rows if not r.get("error")]
    won = sum(r["passed"] for r in done)
    return f"{won}/{len(done)} ({won / len(done):.0%})" if done else "no runs"


def build(before, after=None):
    if after:
        for key in ("model", "provider", "max_turns"):
            if {r.get(key) for r in before} != {r.get(key) for r in after}:
                raise ValueError(f"The two runs used a different {key}. They cannot be compared.")
        if Counter((r["task"], r["trial"]) for r in before) != Counter((r["task"], r["trial"]) for r in after):
            raise ValueError("The two runs cover different tasks or trials. They cannot be compared.")
        truths = {r["task"]: r["truth"] for r in before}
        if any(truths[r["task"]] != r["truth"] for r in after):
            raise ValueError("Correct answers changed between runs. Clear runs/cache and run both again.")
    cols = [("Before", before)] + ([("After", after)] if after else [])
    out = ["# Agent test results", "", f"Model: {before[0]['model']}", "",
           "| Runs passed | " + " | ".join(n for n, _ in cols) + " |", "|---|" + "---|" * len(cols)]
    for split, label in (("dev", "Main tasks"), ("holdout", "Unseen tasks")):
        if any(r["split"] == split for r in before):
            out.append(f"| {label} | " + " | ".join(rate([r for r in rows if r["split"] == split]) for _, rows in cols) + " |")
    out += ["", "| Failure | " + " | ".join(n for n, _ in cols) + " |", "|---|" + "---|" * len(cols)]
    counts = [Counter(r["failure"] for r in rows if r.get("failure")) for _, rows in cols]
    for key, label in FAILURES.items():
        if any(c[key] for c in counts):
            out.append(f"| {label} | " + " | ".join(str(c[key]) for c in counts) + " |")
    out += ["", "| Task | " + " | ".join(n for n, _ in cols) + " |", "|---|" + "---|" * len(cols)]
    for task in dict.fromkeys(r["task"] for r in before):
        out.append(f"| {task} | " + " | ".join(rate([r for r in rows if r["task"] == task]) for _, rows in cols) + " |")
    if errors := sum(bool(r.get("error")) for _, rows in cols for r in rows):
        out += ["", f"{errors} runs hit a setup error and are excluded. Rerun them before publishing."]
    out += ["", "Small sample. Repeated runs of one task are not independent, so treat small changes as noise."]
    return "\n".join(out) + "\n"
