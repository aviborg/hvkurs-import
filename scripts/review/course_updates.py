"""Automatic decisions for unambiguous revisions of approved syllabuses."""
import re
from copy import deepcopy

from scripts.catalog.rules import past_date, wording
from scripts.catalog.syllabus import merge_syllabus


def school(value):
    """A short name and its long form identify the same school."""
    text = wording(value or "").replace("hemvärnets stridsskola", "hvss")
    return re.sub(r"\(enligt ([^)]+)\) behöriga handledare enligt nedan", r"behöriga handledare enligt \1", text)


def incomplete(row, old):
    # A missing section can mean its text was folded into a neighbouring
    # section. Retaining an old value would then hide a change.
    if not row["innehall"] or not row["slutmal"]:
        return True
    # Short summaries omit several entire sections together. They can still
    # update the explicit fields, retaining the detailed syllabus for the rest.
    summary = all(not row[k] and old[k] for k in ("urval_raw", "kursansvarig", "kurslitteratur"))
    if not summary and not row["ovrigt"] and (not row["delmal"] or row["slutmal"].count(".") > 1):
        return True
    if not row["ger_behorighet_till"]:
        text = " ".join([row["ovrigt"] or "", row["urval_raw"] or ""])
        if any(row[key] != old[key] for key in ("delmal", "befattningstaggar")):
            text += " " + " ".join(row["delmal"])
        if re.search(r"ger behörig|behörighet inom|förkunskapskrav för|förordna", text, re.I):
            return True
    return any(ref.get("kurskod") == row["canonical_kurskod"] for ref in row["ger_behorighet_till"])


def update(item, old):
    """Require matching identity, approval date and compatible source context."""
    row = item["candidate"]
    code = row["canonical_kurskod"]
    if (not code or code != old["canonical_kurskod"] or item["matches"] != [code]
            or item.get("repeated_in_document") or item.get("changed_sections")
            or item["flags"] or row["needs_human_review"] or row["review_note"]
            or old["needs_human_review"] or old["review_note"]):
        return None
    if (not past_date(row["faststallande_datum"]) or not row["har_kursplan"]
            or not row["aktiv"] or wording(row["kursbenamning"]) != wording(old["kursbenamning"])
            or (row["kursgrupp"] != old["kursgrupp"] and item.get("chapter") != row["kursgrupp"])
            or any(row[key] != old[key] for key in ("faststallande_datum", "katalogdatum", "aktiv",
                                                   "har_kursplan", "alternativa_kurskoder"))):
        return None
    advice = item.get("advice") or {}
    conflicts = set(advice.get("conflicting_fields", []))
    uncertain = set(advice.get("uncertain_fields", []))
    if advice.get("unavailable"):
        # A failed comparison puts a placeholder warning on the title.
        # Identity has already been checked by exact code and name.
        uncertain.discard("kursbenamning")
    key = "genomforande_skola"
    if row[key] and old[key] and school(row[key]) == school(old[key]):
        conflicts.discard(key)
    if (advice.get("target") not in (None, "", code) or advice.get("match") not in (None, "", code)
            or conflicts or uncertain):
        return None
    # Missing implementation details are filled by the standard merge.
    # Keep disagreements about responsibility and duration for a reviewer.
    for key in ("genomforande_skola", "kursansvarig"):
        if row[key] and old[key] and school(row[key]) != school(old[key]):
            return None
    for key in ("dagar", "timmar"):
        value = row["omfattning"][key]
        if value is not None and old["omfattning"][key] not in (None, value):
            return None
    if incomplete(row, old):
        return None
    accepted = deepcopy(row)
    merge_syllabus(old, row, accepted)
    return dict(action="accept", target=code, row=accepted, marks=[])
