"""Read-only replay of schedule approvals, with one error at most per proposal."""
import json

from scripts.catalog.common import WORKSPACE
from scripts.catalog.models import Session
from scripts.catalog.store import database
from scripts.review.automation import approve_courses
from scripts.review.evaluate_courses import proposals, reviewed_documents, summary
from scripts.review.session_automation import approve_sessions
from scripts.review.sessions import refresh_sessions


def outcome(decision):
    if decision["action"] != "accept":
        return decision["action"]
    return (decision["action"], decision.get("target") or "", bool(decision.get("alias")),
            sorted(decision.get("marks", [])), Session.model_validate(decision["row"]).model_dump())


def score(base, package, history, repeat=False, courses_reviewed=False):
    items = proposals(package["items"])
    if courses_reviewed:
        # Simulate the refresh after the last course is decided. No session
        # decisions from this document are available to the importer.
        for item, original in zip(items, package["items"], strict=True):
            if item["kind"] == "courses":
                item["decision"] = original["decision"]
    if not repeat:
        # Saved proposals may have been relinked after a course edit. Start
        # from extraction links, withholding all decisions in this document.
        refresh_sessions(items, base)
    if not courses_reviewed:
        approve_courses(items, base, history, package if repeat else None)
    approve_sessions(items, base, history, package if repeat else None)
    count = manual = errors = 0
    for item, original in zip(items, package["items"], strict=True):
        if item["kind"] != "sessions":
            continue
        count += 1
        decision = item.get("decision", {})
        row = decision.get("row", {})
        if (decision.get("action") != "accept" or decision.get("marks")
                or row.get("needs_human_review") or row.get("review_note")):
            manual += 1
        elif outcome(decision) != outcome(original["decision"]):
            errors += 1
    return count, manual, errors


def evaluate(path):
    results = {}
    totals = {"first_import": [], "after_course_review": [], "identical_repeat": []}
    for name, base, package, history in reviewed_documents(path):
        if not any(i["kind"] == "sessions" for i in package["items"]):
            continue
        document = {"name": name}
        for mode in totals:
            stats = score(base, package, history, repeat=mode == "identical_repeat",
                          courses_reviewed=mode == "after_course_review")
            totals[mode].append(stats)
            document[mode] = summary(*stats, kind="sessions")
        results.setdefault("documents", []).append(document)
    for mode, rows in totals.items():
        results[mode] = summary(*map(sum, zip((0, 0, 0), *rows)), kind="sessions")
    return results


if __name__ == "__main__":
    print(json.dumps(evaluate(database(WORKSPACE)), indent=2, ensure_ascii=False))
