"""Score saved course proposals against completed decisions without opening a draft."""
import json
from copy import deepcopy

from scripts.catalog.common import WORKSPACE, fingerprint
from scripts.catalog.store import connection, database, latest
from scripts.catalog.syllabus import merge_syllabus
from scripts.review.automation import approve_courses


def outcome(item, decision, directory):
    """Compare effective syllabus values including retained fields and identity choices."""
    action = decision["action"]
    target = decision.get("target") or ""
    if action != "accept":
        return action, target
    row = deepcopy(decision["row"])
    if target in directory:
        merge_syllabus(directory[target], item["candidate"], row, decision.get("cleared", []))
    return (action, target, row, bool(decision.get("promote")), bool(decision.get("alias")),
            sorted(decision.get("marks", [])), sorted(decision.get("cleared", [])))


def proposals(saved):
    items = deepcopy(saved)
    for item in items:
        for key in ("decision", "previous_review", "auto_reason", "reused"):
            item.pop(key, None)
        if item.get("advice") and not item["advice"].get("automatic"):
            item.pop("advice")
    return items


def score(base, package, history, repeat=False):
    saved = [i for i in package["items"] if i["kind"] == "courses"]
    items = proposals(saved)
    approve_courses(items, base, history, package if repeat else None)
    directory = {c["canonical_kurskod"]: c for c in base["courses"]}
    manual = errors = 0
    for item, original in zip(items, saved, strict=True):
        decision = item.get("decision", {})
        row = decision.get("row", {})
        if (decision.get("action") not in ("accept", "keep") or decision.get("marks")
                or row.get("needs_human_review") or row.get("review_note")):
            manual += 1
        elif outcome(original, decision, directory) != outcome(original, original["decision"], directory):
            errors += 1
    return len(items), manual, errors


def summary(count, manual, errors, kind="courses"):
    approved = count - manual
    return dict({kind: count}, approved=approved, manual=manual, errors=errors,
                manual_pct=round(100 * manual / count, 3) if count else None,
                error_pct=round(100 * errors / approved, 3) if approved else None,
                passes=bool(approved and 100 * manual <= 3 * count and 200 * errors <= 3 * approved))


def reviewed_documents(path):
    history = []
    with connection(path, readonly=True) as db:
        def load(key):
            row = db.execute("SELECT payload FROM workspace WHERE key=?", (f"history/{key}.json",)).fetchone()
            if not row or fingerprint(value := json.loads(row[0])) != key:
                raise ValueError("Missing or invalid history snapshot")
            return value

        for step in latest(db).get("history", []):
            base, package = load(step["baseline"]), load(step["version"])
            yield step["name"], base, package, list(history)
            history.append((step["name"], package))


def evaluate(path):
    totals = {"first_import": [], "identical_repeat": []}
    for _, base, package, history in reviewed_documents(path):
        for mode in totals:
            totals[mode].append(score(base, package, history, mode == "identical_repeat"))
    return {mode: summary(*(sum(column) for column in zip((0, 0, 0), *rows))) for mode, rows in totals.items()}


if __name__ == "__main__":
    print(json.dumps(evaluate(database(WORKSPACE)), indent=2))
