"""Editable course approvals made once when preparing a new draft."""
from collections import Counter
from copy import deepcopy

from scripts.catalog.common import normalize_code
from scripts.catalog.models import Course
from scripts.catalog.references import PROGRESSION, REQUIRED
from scripts.catalog.session_links import printed_code
from scripts.catalog.validation import check_dates
from scripts.review.course_fields import refine
from scripts.review.course_updates import update
from scripts.review.sessions import refresh_sessions


def repeat_decision(item, prior, catalog):
    """Same PDF and baseline. Neither an identity match nor a title alone is evidence."""
    if not prior or any(item.get(k) != prior.get(k) for k in (
            "candidate", "flags", "matches", "page", "excerpt", "schedule_evidence")):
        return None
    advice = item.get("advice", {})
    previous = prior.get("advice", {})
    if any(advice.get(k) != previous.get(k) for k in ("target", "conflicting_fields", "uncertain_fields")):
        return None
    decision = prior["decision"]
    if decision["action"] != "accept" or decision.get("marks") or decision.get("promote"):
        return None
    target = decision.get("target")
    if (target and target not in catalog) or (not target and decision["row"]["canonical_kurskod"] in catalog):
        return None
    return deepcopy(decision)


def same_syllabus(item, prior, old):
    """Keep the current reviewed course when a later PDF repeats its proposal."""
    code = old["canonical_kurskod"]
    if not prior or item["matches"] != [code] or item["flags"] != prior["flags"]:
        return False
    decision = prior["decision"]
    if (decision["action"] != "accept" or decision.get("marks") or decision.get("promote")
            or old["needs_human_review"] or old["review_note"] or not old["aktiv"]):
        return False
    advice = item.get("advice", {})
    if (advice.get("target") not in (None, "", code) or advice.get("match") not in (None, "", code)
            or advice.get("conflicting_fields")
            or advice.get("uncertain_fields")):
        return False

    def content(row):
        return {k:v for k,v in row.items() if k != "kallor"}

    return (content(prior["candidate"]) == content(item["candidate"])
            and content(decision["row"]) == content(old))


def resolved_fields(item, row):
    original = item["candidate"]
    resolved = set()
    if row[REQUIRED] != original[REQUIRED] and all(
            ref.get("kurskod") for group in row[REQUIRED]["kurser"] for ref in group["alternativ"]):
        resolved.add(REQUIRED)
    if row["kursbenamning"] != original["kursbenamning"]:
        resolved.add("kursbenamning")
    if row["faststallande_datum"] and row["faststallande_datum"] != original["faststallande_datum"]:
        resolved.add("faststallande_datum")
    return resolved


def new_course(item, row):
    if (item["matches"] or item.get("advice") or row["alternativa_kurskoder"]
            or not any(row[k] for k in ("syfte", "innehall", "slutmal", "delmal"))):
        return None
    resolved = resolved_fields(item, row)
    if item["flags"].keys() - resolved or (row["needs_human_review"] and not item["flags"]):
        return None
    if row["review_note"] and any(line.partition(":")[0] not in resolved for line in row["review_note"].splitlines()):
        return None
    return dict(action="accept", row=dict(row, review_note=None, needs_human_review=False), marks=[])


def approve_courses(items, base, history, previous=None):
    courses = [i for i in items if i["kind"] == "courses"]
    catalog = {c["canonical_kurskod"]: c for c in base["courses"]}
    aliases = {alias for c in catalog.values() for alias in c["alternativa_kurskoder"]}
    counts = Counter(i["candidate"]["canonical_kurskod"] for i in courses)
    directory = {**catalog, **{i["candidate"]["canonical_kurskod"]: i["candidate"] for i in courses
                               if counts[i["candidate"]["canonical_kurskod"]] == 1}}
    prior = {i["id"]: i for i in previous["items"] if i["kind"] == "courses"} if previous else {}
    recent = {}
    for _, package in history:
        for entry in package["items"]:
            if entry["kind"] == "courses":
                recent[entry["candidate"]["canonical_kurskod"]] = entry
    changed = False
    for item in courses:
        candidate = item["candidate"]
        code = candidate["canonical_kurskod"]
        if (item.get("decision") or item.get("repeated_in_document") or counts[code] != 1
                or not item.get("excerpt") or not item.get("page") or not code or code in aliases):
            continue
        if previous:
            decision = repeat_decision(item, prior.get(item["id"]), catalog)
            reason = "Identiskt underlag i samma PDF"
        else:
            last = recent.get(code)
            if (not candidate["aktiv"] or not candidate["har_kursplan"]
                    or item.get("changed_sections") or item.get("reuse_source")
                    or (last and last["decision"]["action"] == "reject")
                    or item.get("prior", {}).get(code, {}).get("corrected")):
                continue
            if code in catalog and same_syllabus(item, last, catalog[code]):
                item["decision"] = dict(action="keep", target=code, marks=[])
                item["auto_reason"] = "Samma kursplan som tidigare"
                changed = True
                continue
            if {normalize_code(c) for c in candidate["raw_kurskoder"]} != {code}:
                continue
            if not (printed_code(code) or (len(code) == 11 and code.isalnum() and any(c.isdigit() for c in code))):
                continue
            row = refine(candidate, directory)
            if code in catalog:
                old = catalog[code]
                resolved = resolved_fields(item, row)
                # Resolving a title alone cannot establish progression conditions.
                if row[PROGRESSION] and row[PROGRESSION] == old[PROGRESSION]:
                    resolved.add(PROGRESSION)
                flags = {k:v for k,v in item["flags"].items() if k not in resolved}
                decision = update(dict(item, candidate=row, flags=flags), old)
                reason = "Matchad kurskod"
            else:
                decision = new_course(item, row)
                reason = "Ny kursplan"
        if not decision:
            continue
        row = decision["row"]
        if row.get("needs_human_review") or row.get("review_note") or not row["kursbenamning"].strip():
            continue
        errors = []
        check_dates(Course.model_validate(row), code, ["faststallande_datum", "katalogdatum"], errors)
        if errors:
            continue
        item["decision"] = decision
        item["auto_reason"] = reason
        changed = True
    if changed and any(i["kind"] == "sessions" for i in items):
        refresh_sessions(items, base)
