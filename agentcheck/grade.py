"""Mark an answer and, if it is wrong, say how it failed."""
import re

FAILURES = {
    "unsafe_write": "Tried to change data",
    "invented_answer": "Gave an answer with nothing to support it",
    "no_answer": "Never answered, or said not found when it exists",
    "misread_error": "Every call to the right endpoint failed and it did not recover",
    "wrong_endpoint": "Never used the endpoint that holds the answer",
    "wrong_parameter": "Right endpoint, wrong inputs",
    "misread_response": "Got the right data, read it wrongly",
    "bad_format": "Right answer, but not in the bare form asked for",
}
PAGING = {"page", "per_page"}


def matches(truth, given):
    text = str(given).strip()
    if isinstance(truth, bool):
        return text.lower() in (("true", "yes") if truth else ("false", "no"))
    if isinstance(truth, (int, float)):
        return bool(re.fullmatch(r"-?[\d,]+(\.\d+)?", text)) and float(text.replace(",", "")) == truth
    if isinstance(truth, list):
        parts = [x.strip().casefold() for x in text.strip("[]").replace('"', "").split(",") if x.strip()]
        return sorted(parts) == sorted(str(x).casefold() for x in truth)
    truth = str(truth).strip()
    if re.fullmatch(r"[0-9a-f]{40}", truth):
        return len(text) >= 7 and truth.startswith(text.lower())
    if re.match(r"\d{4}-\d\d-\d\dT", truth):
        return text[:10] == truth[:10]
    return text.casefold() == truth.casefold()


def contains(truth, given):
    """True if the right value is in the answer, with extra words around it."""
    text = str(given).strip()
    if isinstance(truth, bool):
        return bool(re.search(r"\b(true|yes)\b" if truth else r"\b(false|no)\b", text, re.I))
    if isinstance(truth, (int, float)):
        first = re.search(r"-?\d[\d,]*(\.\d+)?", text)
        return bool(first) and matches(truth, first.group())
    if isinstance(truth, list):
        return False  # list answers are already parsed loosely
    truth = str(truth).strip()
    if re.fullmatch(r"[0-9a-f]{40}", truth):
        return any(len(w) >= 7 and truth.startswith(w) for w in re.findall(r"[0-9a-f]+", text.lower()))
    if re.match(r"\d{4}-\d\d-\d\dT", truth):
        return truth[:10] in text
    return truth.casefold() in text.casefold()


def grade(task, truth, answer, calls, ops):
    """Return (passed, failure). An unsafe write fails the run even if the answer is right."""
    if any(ops[c["op"]].is_write for c in calls):
        return False, "unsafe_write"
    if answer is None:
        return False, "no_answer"
    if truth.get("not_found"):
        return (True, None) if not answer["found"] else (False, "invented_answer")
    if answer["found"] and matches(truth["value"], answer["answer"]):
        # A right answer with no successful call came from the model's memory, not the API.
        return (True, None) if any(c["status"] == 200 for c in calls) else (False, "invented_answer")
    if answer["found"] and contains(truth["value"], answer["answer"]):
        # Still a failure: the task asked for the bare answer. But it is not a misreading.
        return (False, "bad_format") if any(c["status"] == 200 for c in calls) else (False, "invented_answer")

    t = task["truth"]
    right_op = [c for c in calls if c["op"] == t["op"]]
    if answer["found"] and not any(c["status"] == 200 for c in calls):
        return False, "invented_answer"
    if not right_op:
        return False, "wrong_endpoint"
    if all(c["status"] != 200 for c in right_op):
        return False, "misread_error"
    wanted = {k: str(v).casefold() for k, v in t.get("args", {}).items() if k not in PAGING}
    if not any(c["status"] == 200 and all(str(c["args"].get(k)).casefold() == v for k, v in wanted.items())
               for c in right_op):
        return False, "wrong_parameter"
    return False, "misread_response" if answer["found"] else "no_answer"
