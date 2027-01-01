"""Approve supported schedule rows while leaving the source proposal editable."""
from collections import Counter
from copy import deepcopy

from scripts.catalog.common import course_codes
from scripts.catalog.models import Session
from scripts.catalog.session_links import SessionLinks
from scripts.catalog.validation import check_dates
from scripts.review.part_review import draft_groups
from scripts.review.session_courses import linked_session, reviewed_labels
from scripts.review.session_dates import checked_dates, DATE_FIELDS
from scripts.review.session_targets import complete_series, session_target, possible_matches
from scripts.review.sessions import review_directory, session_aliases


LINK_FIELDS = {"canonical_kurskod", "canonical_kurskoder", "raw_kurskod", "kursbenamning"}


def repeat_session(item, prior):
    """Only reuse a decision for an unchanged proposal in the very same PDF."""
    if not prior or any(item.get(k) != prior.get(k) for k in (
            "candidate", "flags", "matches", "page", "pages", "excerpt", "source_link",
            "source_flags", "audience", "alias_pairs", "calendar", "schedule_alternatives")):
        return None
    advice, old = item.get("advice", {}), prior.get("advice", {})
    if advice and any(advice.get(k) != old.get(k) for k in ("target", "match", "conflicting_fields", "uncertain_fields")):
        return None
    decision = prior["decision"]
    if decision["action"] != "accept" or decision.get("marks"):
        return None
    return deepcopy(decision)


def propose(item, courses, labels, existing, items):
    flags = item["flags"]
    other = flags.keys() - DATE_FIELDS - LINK_FIELDS
    if other and not (other == {"review_note"} and flags["review_note"] == "Ingen säker koppling till kursregistret."):
        return None
    advice = item.get("advice", {})
    uncertain = set(advice.get("uncertain_fields", []))
    if advice.get("unavailable"):
        uncertain.discard("kursbenamning")
    if uncertain or advice.get("conflicting_fields") or item.get("alias_pairs"):
        return None
    candidate = item["candidate"]
    if candidate["installd"] or ((candidate["needs_human_review"] or candidate["review_note"]) and not item["flags"]):
        return None
    link = linked_session(item, courses, labels, items)
    if not link:
        return None
    row, alias = link
    row = checked_dates(item, complete_series(row, existing))
    if not row:
        return None
    target = session_target(item, row, existing, items)
    if target is None or any(advice.get(k) not in (None, "", target) for k in ("match", "target")):
        return None
    if target:
        old = next((s for s in existing if s.session_id == target), None)
        if (not old or old.installd or old.needs_human_review or old.review_note
                or item.get("prior", {}).get(target, {}).get("corrected")
                or any(getattr(old, k) and getattr(old, k) != row.get(k)
                       for k in ("malgrupp", "ort", "ansvarig_enhet", "sista_ansokningsdag", "kontakt_epost"))):
            return None
    row.update(needs_human_review=False, review_note=None)
    return dict(action="accept", row=row, alias=alias, target=target, marks=[])


def valid_decision(item, decision, links, ids):
    row = decision["row"]
    target = decision.get("target")
    if (row.get("needs_human_review") or row.get("review_note") or not row["kursbenamning"].strip()
            or any(row.get(k) != item["candidate"].get(k) for k in ("raw_kurskod", "session_id", "import_keys", "kallor"))
            or (target and target not in ids) or (not target and row["session_id"] in ids)):
        return False
    try:
        if decision.get("alias"):
            for alias, owner in session_aliases(item, decision).items():
                if owner not in links.owners or links.owners.get(alias, {owner}) != {owner}:
                    return False
        normalized = dict(row)
        links.update(normalized)
        if normalized != row:
            return False
        record = Session.model_validate(row)
        errors = []
        check_dates(record, record.session_id, ["startdatum", "slutdatum", "sista_ansokningsdag"], errors)
        for part in record.delar:
            check_dates(part, record.session_id, ["startdatum", "slutdatum"], errors)
        return not errors
    except ValueError:
        return False


def approve_sessions(items, base, history, previous=None):
    sessions = [i for i in items if i["kind"] == "sessions"]
    if not sessions:
        return
    courses = review_directory(items, base)
    links = SessionLinks(courses)
    existing = [Session.model_validate(s) for s in base["sessions"]]
    labels = reviewed_labels(history)
    ids = {s.session_id for s in existing}
    # Do not silently restore a session removed in a published revision.
    removed = [Session.model_validate(before) for edit in base.get("direct_edits", [])
               for key, before, after in edit.get("sync", {}).get("sessions", [])
               if before and after is None and key not in ids]
    catalog = {c["canonical_kurskod"]: c for c in base["courses"]}
    pending = set()
    for item in items:
        if item["kind"] != "courses" or item.get("decision", {}).get("action") not in (None, "later"):
            continue
        candidate = item["candidate"]
        key = candidate["canonical_kurskod"]
        if key and (key not in catalog or candidate["kursbenamning"] != catalog[key]["kursbenamning"]
                    or item["matches"] != [key] or "canonical_kurskod" in item["flags"]):
            pending.update(course_codes(key))
    prior = {i["id"]: i for i in previous["items"] if i["kind"] == "sessions"} if previous else {}
    grouped = {key for group in draft_groups(sessions) for key in group["group_ids"]}
    claims = Counter()
    proposals = []
    for item in sessions:
        decision = item.get("decision")
        if not decision:
            if (not item.get("page") or not item.get("excerpt") or item.get("part_match")
                    or item["id"] in grouped or item.get("group_ids")):
                continue
            if previous:
                decision = repeat_session(item, prior.get(item["id"]))
            else:
                decision = propose(item, courses, labels, existing, items)
            if not decision or not valid_decision(item, decision, links, ids):
                continue
            row = decision["row"]
            if pending.intersection(row["canonical_kurskoder"]) or any(possible_matches(row, removed)):
                continue
            proposals.append((item, decision))
        if decision.get("action") == "accept":
            claims[decision.get("target") or item["candidate"]["session_id"]] += 1
    for item, decision in proposals:
        if claims[decision.get("target") or item["candidate"]["session_id"]] != 1:
            continue
        item["decision"] = decision
        item["auto_reason"] = ("Identiskt underlag i samma PDF" if previous else
                               "Matchat kurstillfälle" if decision.get("target") else "Nytt kurstillfälle")
