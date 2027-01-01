"""Calendar checks for automatic approval, independent of course matching."""
import re
from copy import deepcopy

from scripts.catalog.checks import session_checks, suggested_years
from scripts.catalog.common import parse_date
from scripts.catalog.dates import week_window
from scripts.catalog.models import Session
from scripts.catalog.session_parts import undated_study


DATE_FIELDS = {"startdatum", "slutdatum", "ar", "vecka", "datum_raw", "delar", "del_av_kurs",
               "sista_ansokningsdag"}


def _parts_valid(session):
    """Keep ordered dated meetings, independent study and explicit pending follow-ups."""
    if len(session.delar) < 2:
        return False
    first = last = None
    number = 0
    for part in session.delar:
        if undated_study(part):
            continue
        if (last and not part.startdatum and not part.slutdatum and not part.vecka
                and re.match("uppf", part.benamning or "", re.I)
                and re.search("datum kommer", part.datum_raw or "", re.I)):
            continue
        start, end = parse_date(part.startdatum), parse_date(part.slutdatum)
        if not start or not end or start > end or (last and start <= last):
            return False
        number += 1
        label = re.match(r"del\s*(\d+)\b", part.benamning or "", re.I)
        if label and int(label[1]) != number:
            return False
        first, last = first or start, end
    return bool(first and session.startdatum == first.isoformat() and session.slutdatum == last.isoformat())


def _checked(item, row):
    session = Session.model_validate(row)
    combined = re.search(r"\bdel\s*1\s*[+–—-]\s*[2-9]\b", session.kursbenamning, re.I)
    if session.del_av_kurs and not re.fullmatch(r"1\s*\+\s*2 sammanslaget", session.del_av_kurs, re.I):
        return None
    flags = item.get("flags", {})
    calendar = item.get("calendar") or {}
    if calendar.get("estimated") or "datum_raw" in flags or "vecka" in flags:
        return None
    if session.delar:
        if not _parts_valid(session):
            return None
        if "delar" in flags and not flags["delar"].startswith("delar: Antal dagar anges som "):
            return None
    elif "delar" in flags and not (
            (combined or session.del_av_kurs) and not session.ovrigt
            and flags["delar"].startswith("delar: Kontrollera om fler delar")):
        return None

    start, end, deadline = map(parse_date, (session.startdatum, session.slutdatum, session.sista_ansokningsdag))
    if not start or not end:
        # Explicitly unspecified dates stay unspecified. Never invent them for ESO.
        if (not start and not end and (session.datum_raw or "").strip().upper() == "ESO"
                and (session.vecka or "").strip().upper() in ("", "ESO") and not calendar
                and "sista_ansokningsdag" not in flags):
            return row
        return None
    dates = suggested_years(session)
    if calendar.get("field"):
        dates = calendar.get("dates")
        # Calendar repairs are admissible only with a corroborating reviewed
        # registration or a month typo independently constrained by week and duration.
        if not dates or session.delar:
            return None
        fixed_start, fixed_end = parse_date(dates["startdatum"]), parse_date(dates["slutdatum"])
        if not fixed_start or not fixed_end:
            return None
        if calendar["field"] == "startdatum":
            if (len(calendar.get("candidates", [])) != 1 or fixed_end != end
                    or not deadline or start >= deadline):
                return None
        elif (calendar["field"] != "slutdatum" or fixed_start != start
              or end.day != fixed_end.day or end.year != fixed_end.year
              or abs(end.month - fixed_end.month) != 1):
            return None
    if dates:
        row.update(startdatum=dates["startdatum"], slutdatum=dates["slutdatum"])
        session = Session.model_validate(row)
        start, end = parse_date(session.startdatum), parse_date(session.slutdatum)
        monday, sunday = week_window(session.vecka, session.ar)
        if (start.isocalendar()[:2] != monday.isocalendar()[:2]
                or end.isocalendar()[:2] != sunday.isocalendar()[:2]):
            return None
    elif "sista_ansokningsdag" in flags or "ar" in flags:
        return None
    elif (not session.delar and re.fullmatch(r"\d{3}", session.vecka or "")
          and start.isocalendar()[:2] == end.isocalendar()[:2]
          and start.isocalendar().week == int(session.vecka[1:])
          and start.isocalendar().year == session.ar):
        # The dates and ISO week agree. Correct only the year digit in YWW.
        row["vecka"] = session.vecka = str(session.ar % 10) + session.vecka[1:]
    if start > end or (deadline and deadline > start) or start.year != session.ar:
        return None
    # Training days need not equal calendar days. Week-only discrepancies
    # already reconciled by schedule_advice do not override explicit dates.
    issues = {}
    session_checks(session, {}, issues, check_weeks=bool(dates) or not calendar.get("derived"))
    if issues:
        return None
    if not dates:
        for field in ("startdatum", "slutdatum"):
            message = flags.get(field, "")
            if message and not message.startswith(("Kursplanen anger ", "Datumet ", "Kontrollera om detta är ",
                                                   "Möjlig dubblett ")):
                return None
    return row


def checked_dates(item, row):
    """Return a separate validated row or leave ambiguous dates for manual review."""
    try:
        return _checked(item, deepcopy(row))
    except (ValueError, KeyError, TypeError):
        return None
