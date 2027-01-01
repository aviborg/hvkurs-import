"""Verify schedule identities independently of the comparison shortlist."""
import re
from copy import deepcopy

from scripts.catalog.session_matching import normalized_name
from scripts.catalog.session_parts import NUMBER


def _same_context(row, other):
    if normalized_name(row["region"]) != normalized_name(other["region"]):
        return False
    for key in ("ort", "malgrupp"):
        a, b = row.get(key), other.get(key)
        if a and b and normalized_name(a) != normalized_name(b):
            return False
    return (normalized_name(row["kursbenamning"]) == normalized_name(other["kursbenamning"])
            or bool(set(row["canonical_kurskoder"]) & set(other["canonical_kurskoder"])))


def _starts(row):
    return {day for day in [row["startdatum"], *(part.get("startdatum") for part in row["delar"])] if day}


def possible_matches(row, existing):
    starts = _starts(row)
    ends = {day for day in [row["slutdatum"], *(p.get("slutdatum") for p in row["delar"])] if day}
    for old in existing:
        if (row["session_id"] == old.session_id or set(row["import_keys"]).intersection(old.import_keys)
                or ((old.startdatum in starts or old.slutdatum in ends
                     or any(p.startdatum in starts or p.slutdatum in ends for p in old.delar))
                    and _same_context(row, old.model_dump()))):
            yield old


def _identity(row, old):
    return (row["canonical_kurskoder"] and row["canonical_kurskoder"] == old.canonical_kurskoder
            and _same_context(row, old.model_dump()) and row["installd"] == old.installd
            and not old.needs_human_review and not old.review_note)


def _follow_up(row, old):
    """Only restore a reviewed series from an explicit, matching follow-up."""
    if len(row["delar"]) != 1 or len(old.delar) < 2:
        return False
    part = row["delar"][0]
    if not re.fullmatch(r"upp(?:f|följning)?\.?", part.get("benamning") or "", re.I):
        return False
    previous = old.delar[-1]
    if (not (previous.benamning or "").casefold().startswith("uppf")
            or (part.get("startdatum"), part.get("slutdatum")) != (previous.startdatum, previous.slutdatum)
            or any(part.get(k) and part[k] != getattr(previous, k) for k in ("dagar", "vecka", "datum_raw"))):
        return False
    if previous.startdatum and previous.slutdatum:
        return (row["startdatum"], row["slutdatum"]) == (previous.startdatum, previous.slutdatum)
    return (bool(previous.datum_raw) and previous.datum_raw == part.get("datum_raw")
            and (row["startdatum"], row["slutdatum"]) == (old.startdatum, old.slutdatum))


def complete_series(row, existing):
    result = deepcopy(row)
    matches = list(possible_matches(row, existing))
    if len(matches) != 1 or not _identity(row, matches[0]):
        return result
    old = matches[0]
    if _follow_up(row, old):
        result.update(delar=[part.model_dump() for part in old.delar], ar=old.ar,
                      startdatum=old.startdatum, slutdatum=old.slutdatum)
    if (result["ansokningsstatus"] == "passed" and not result["sista_ansokningsdag"]
            and old.sista_ansokningsdag and old.ansokan_raw == old.sista_ansokningsdag
            and old.startdatum and old.sista_ansokningsdag < old.startdatum
            and (result["startdatum"], result["slutdatum"]) == (old.startdatum, old.slutdatum)
            and not re.search(r"\d", result.get("ansokan_raw") or "")):
        result.update(ansokan_raw=old.ansokan_raw, sista_ansokningsdag=old.sista_ansokningsdag)
    return result


def session_target(item, row, existing, items):
    """Return an exact session ID, an empty string for new, or None for review."""
    unspecified = (not row["startdatum"] and not row["slutdatum"]
                   and (row.get("datum_raw") or "").strip().upper() == "ESO")
    if (item.get("part_match") or item.get("schedule_alternatives") or item.get("group_ids")
            or (not unspecified and (not row["startdatum"] or not row["slutdatum"]))):
        return None
    if unspecified and any(s.ar == row["ar"] and _same_context(row, s.model_dump()) for s in existing):
        return None
    starts = _starts(row)
    for other in items:
        if other["kind"] != "sessions" or other is item:
            continue
        candidate = other["candidate"]
        if (candidate["session_id"] == row["session_id"]
                or ((starts & _starts(candidate) or unspecified) and _same_context(row, candidate))):
            return None
    matches = list(possible_matches(row, existing))
    if not matches:
        # A later module or an isolated week reference may be the continuation
        # of another registration, even when no session was shortlisted.
        module = NUMBER.search(row.get("del_av_kurs") or row["kursbenamning"])
        if (item["matches"] or (module and int(module[1]) > 1)
                or (len(row["delar"]) == 1 and row["delar"][0].get("datum_raw"))):
            return None
        return ""
    if len(matches) != 1:
        return None
    old = matches[0]
    if (not _identity(row, old) or set(item["matches"]) - {old.session_id}
            or (row["startdatum"], row["slutdatum"]) != (old.startdatum, old.slutdatum)
            or row["delar"] != [part.model_dump() for part in old.delar]):
        return None
    return old.session_id
