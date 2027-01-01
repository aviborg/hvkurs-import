"""Source-supported refinements to a course proposal before automatic review."""
import re
from copy import deepcopy

from scripts.catalog.references import PROGRESSION, REQUIRED, compact, ref_code
from scripts.catalog.rules import past_date


def _title_key(title):
    """Keep levels and equipment variants distinct while matching common short forms."""
    title = title.strip()
    short = re.fullmatch(r"(.+) \(([A-ZÅÄÖ]{2,6}(?: \d+)?)\)", title)
    if short and short[1].casefold().startswith(short[2][0].casefold()):
        # A parenthesised abbreviation must spell out in the title in order.
        letters = iter(compact(short[1]))
        if all(letter in letters for letter in compact(short[2])):
            title = short[1]
    title = re.sub(r"\bAK\s*(?=\d)", "automatkarbin", title, flags=re.I)
    title = re.sub(r"\bGK\s+(?=stab(?:stjänst)?\b)", "grundkurs ", title, flags=re.I)
    title = re.sub(r"\bgrundkurs stab$", "grundkurs stabstjänst", title, flags=re.I)
    title = re.sub(r"\bkvarters?mästare?kurs\b", "kvartermästarkurs", title, flags=re.I)
    title = re.sub(r"\bbataljons?stridskurs\b", "bataljonstridskurs", title, flags=re.I)
    return compact(title)


def _resolve(ref, row, directory):
    name = ref.get("kursbenamning")
    if not name or ref_code(ref):
        return
    key = _title_key(name)
    if not key:
        return
    matches = [code for code, other in directory.items() if _title_key(other["kursbenamning"]) == key]
    if len(matches) != 1:
        return
    code, = matches
    if not code or code == row["canonical_kurskod"] or "|" in code or not directory[code].get("raw_kurskoder"):
        return
    del ref["kursbenamning"]
    ref["kurskod"] = code


def _deputies(row):
    selection = row.get("urval_raw") or ""
    if row.get("befattningstaggar") != ["Gruppchef"] or re.search(r"\b(inte|ej|utom|undantag)\b", selection, re.I):
        return
    # The principal position can include a prefix lost during extraction.
    role = re.search(r"\bsom (?:chef )?(x-|understöds)?gruppchef\s*/\s*stf\b", selection, re.I)
    if not role:
        return
    prefix = (role[1] or "").casefold()
    if prefix == "x-":
        row["befattningstaggar"] = ["X-gruppchef", "Ställföreträdande X-gruppchef"]
    else:
        row["befattningstaggar"].append("Ställföreträdande gruppchef")
        if prefix:
            row["befattningstaggar"].append("Understödsgruppchef")


def _approval(row, directory, note):
    if row.get("faststallande_datum") or not row.get("kursgrupp") or not row.get("kallor"):
        return
    dates = re.findall(r"(?m)^faststallande_datum:.*?\b(\d{2}-\d{2}-\d{2})\b", note)
    if len(dates) != 1 or len(re.findall(r"\b\d{2,4}-\d{2}-\d{2}\b", note)) != 1:
        return
    peers = [other.get("faststallande_datum") for other in directory.values()
             if other.get("kursgrupp") == row["kursgrupp"] and other.get("kallor") == row["kallor"]
             and other.get("faststallande_datum")]
    matches = [day for day in peers if past_date(day) and day[2:] == dates[0]]
    if len(matches) >= 2 and len(set(matches)) == 1:
        row["faststallande_datum"] = matches[0]


def refine(row, directory):
    """Return a separate row, preserving the original proposal and its warnings."""
    row = deepcopy(row)
    note = row.get("review_note") or ""
    _deputies(row)
    _approval(row, directory, note)
    heading = re.search(r'(?im)^kursbenamning: rubriken anger [”"]([^”"\n]+)[”"]', note)
    if (heading and _title_key(heading[1]) == _title_key(row["kursbenamning"])
            and abs(len(heading[1]) - len(row["kursbenamning"])) <= 1):
        row["kursbenamning"] = heading[1]
    for group in row.get(REQUIRED, {}).get("kurser", []):
        for ref in group["alternativ"]:
            _resolve(ref, row, directory)
    for ref in row.get(PROGRESSION, []):
        _resolve(ref, row, directory)
    return row
