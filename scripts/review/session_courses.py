"""Verify schedule course links without changing printed codes or creating aliases."""
import re
from collections import defaultdict
from copy import deepcopy

from scripts.catalog.audiences import audience_codes
from scripts.catalog.common import course_codes, normalize_code
from scripts.catalog.session_links import SessionLinks, matching_titles, name_key


def label_key(row):
    return row["kursbenamning"].strip().casefold(), normalize_code(row.get("raw_kurskod") or "")


def reviewed_labels(history):
    """Keep competing corrections separate. Never learn from automatic approvals."""
    labels = defaultdict(set)
    for _, package in history:
        for item in package["items"]:
            if item["kind"] != "sessions":
                continue
            source = item["candidate"]
            decision = item["decision"]
            if (decision["action"] != "accept" or decision.get("marks")
                    or item.get("auto_reason") or item.get("reused")):
                continue
            accepted = decision["row"]
            if accepted.get("needs_human_review") or accepted.get("review_note") or item.get("audience"):
                continue
            title = accepted["kursbenamning"] if accepted["kursbenamning"] != source["kursbenamning"] else None
            codes = accepted["canonical_kurskoder"]
            labels[label_key(source)].add((title, tuple(codes)))
    return labels


def _expanded(name):
    """Resolve common labels against titles in the actual catalog."""
    pair = re.fullmatch(r"(GC|PC)\s*(\d+)\s*\+\s*\1\s*(\d+)", name, re.I)
    if pair:
        stem = "Gruppchefskurs" if pair[1].upper() == "GC" else "Plutonchefskurs"
        return f"{stem} {pair[2]} + {pair[3]}"
    if re.fullmatch(r"(?:GK |Fordonsutbildning Nyutb |Anpassad tung )?(?:personbil 8(?:/ Minibuss med tslpkP)?"
                    r"(?: (?:barmark)+)?|PB8|personbil del \d+ \(Pb8\))", name, re.I):
        return "Fordon förare PB 8"
    if re.fullmatch(r"Fordonsutb Tung släpkärra", name, re.I):
        return "GK tung släpkärra"
    if re.fullmatch(r"GK\s*ÖLAK|Grundkurs övnled AK", name, re.I):
        return "Grundkurs övningsledare automatkarbin BAS"
    if re.fullmatch(r"GK GRG", name, re.I):
        return "Basförmåga 8,4 cm Granatgevär"
    if re.fullmatch(r"GK KSP\s*58", name, re.I):
        return "Basförmåga Kulspruta 58"
    if re.fullmatch(r"GK TCCC[ -]CLS(?: Stridssjukvårdare Hv)?", name, re.I):
        return "TCCC-CLS"
    name = re.sub(r"^Gruppchefsskola ", "Gruppchefskurs ", name, flags=re.I)
    name = re.sub(r"^Bataljonchefskurs ", "Bataljonschefskurs ", name, flags=re.I)
    return re.sub(r" del (?=\d+\s*\+\s*\d+$)", " ", name, flags=re.I)


def _ambiguous_label(name, courses, items):
    """Unlinked labels may conceal an acronym clash or contradictory levels."""
    if re.search(r"\bdel\s+\d+\s*(?:\(.*\))?$", name, re.I):
        return True
    if re.search(r"\bbasförmåga\b", name, re.I) and re.search(r"\btillägg", name, re.I):
        return True
    acronyms = set(re.findall(r"\b[A-ZÅÄÖ]{4,}\b", name))
    if not acronyms:
        return False
    known = {part for course in courses for part in re.findall(r"\b[A-ZÅÄÖ]{4,}\b", course.kursbenamning)}
    if acronyms & known:
        return True
    # Do not silently drop a leading letter from a longer designation.
    printed = {part for item in items if item["kind"] == "sessions"
               for part in re.findall(r"\b[A-ZÅÄÖ]{5,}\b", item.get("source_link", {}).get("kursbenamning", ""))}
    return any(longer[1:] in acronyms for longer in printed)


def linked_session(item, courses, labels, items=()):
    """Return a separate proposal and alias choice, or defer ambiguous evidence."""
    row = deepcopy(item["candidate"])
    name = row["kursbenamning"].strip()
    raw = normalize_code(row.get("raw_kurskod") or "")
    if not name or item.get("flags", {}).get("kursbenamning") or item.get("schedule_alternatives"):
        return None
    directory = SessionLinks(courses)
    codes = row["canonical_kurskoder"]
    pending = row.get("olosta_kurskoder", [])
    audiences = audience_codes(row.get("raw_kurskod"))
    if audiences:
        if (len(codes + pending) != 1 or not row.get("malgrupp")
                or audiences.get((codes + pending)[0]) != row["malgrupp"]):
            return None
        return row, False
    if item.get("alias_pairs"):
        return None  # Aliases affect every subsequent document.
    learned = labels.get(label_key(row), set())
    if len(learned) > 1:
        return None
    title, prior = next(iter(learned), (None, ()))
    if title:
        row["kursbenamning"] = title
    else:
        printed = item.get("source_link", {}).get("kursbenamning", "")
        if printed.casefold() == name.casefold() and printed != name and "/" in printed:
            return None
        if printed.casefold() == name.casefold() and re.fullmatch(r"[A-ZÅÄÖ]{2,3} [A-ZÅÄÖ]{4,}", printed):
            row["kursbenamning"] = printed
        row["kursbenamning"] = re.sub(r"\bM-RPAS\b", "MRPAS", row["kursbenamning"], flags=re.I)
    expanded = _expanded(name)
    matches = matching_titles(expanded, courses)
    if expanded != name:
        matches.update(matching_titles(name, courses))
    if len(matches) > 1:
        return None
    by_name = course_codes(next(iter(matches))) if matches else []
    if prior:
        known, unknown = directory.split(list(prior))
        if unknown or (by_name and by_name != known):
            return None
        by_name = known
    if codes:
        if pending or directory.split(codes) != (codes, []) or (by_name and codes != by_name):
            return None
        if raw in directory.owners and directory.owners[raw] != set(codes):
            return None
        if raw and raw not in directory.owners and len(codes) == 1 and not by_name:
            return None
    elif by_name:
        if raw and raw not in by_name:
            # A different valid printed code is a conflict, even if the name matches.
            if raw in directory.owners or len(by_name) != 1:
                return None
            target = by_name[0]
            if not (raw.endswith(" " + target) or
                    (len(target) >= 10 and any(target[:i] + target[i+1:] == raw for i in range(len(target))))):
                return None
        row["canonical_kurskoder"] = by_name
        row["canonical_kurskod"] = by_name[0]
        row.pop("olosta_kurskoder", None)
    elif pending:
        # A printed schedule-only identifier stays pending until a syllabus exists.
        if (len(pending) != 1 or normalize_code(pending[0]) != raw or raw in directory.owners
                or not re.fullmatch(r"[A-ZÅÄÖ]{3}[A-ZÅÄÖ0-9]{8,9}", raw.replace(" ", ""))
                or not any(c.isdigit() for c in raw)
                or re.match(r"^(?:IK|GK|FK)\s+\S+\s+\d", name)):
            return None
    elif raw and name_key(name) != name_key(raw):
        return None
    else:
        # An uncoded occurrence may share a printed identifier with a peer.
        peers = [other["candidate"] for other in items if other["kind"] == "sessions"
                 and other["candidate"].get("raw_kurskod")
                 and name_key(other["candidate"]["raw_kurskod"]) != name_key(other["candidate"]["kursbenamning"])]
        titles = {name_key(name), name_key(name + " grundutbildning")}
        related = [peer for peer in peers if name_key(peer["kursbenamning"]) in titles]
        if related:
            peer_codes = {normalize_code(peer["raw_kurskod"]) for peer in related}
            if len(peer_codes) != 1:
                return None
            peer_code, = peer_codes
            if (peer_code in directory.owners or not re.fullmatch(r"[A-ZÅÄÖ]{3}\w{8,9}", peer_code)
                    or not all(peer.get("olosta_kurskoder") == [peer_code] for peer in related)):
                return None
            row["olosta_kurskoder"] = [peer_code]
        elif not title and _ambiguous_label(row["kursbenamning"], courses, items):
            return None
    return row, False
