import hashlib
import json
import os
from contextlib import contextmanager
from functools import cache
from pathlib import Path

from dotenv import load_dotenv

from hvkurs_public.common import (
    PUBLIC_FILES, RELATIONSHIPS, json_text, parse_date, report_result, write_json,
)

ROOT = Path(__file__).resolve().parents[2]


def configured_paths(root):
    load_dotenv(root / ".env", encoding="utf-8-sig", override=False)
    workspace = root / (os.getenv("HVKURS_WORKSPACE") or ".")
    website = os.getenv("HVKURS_SITE")
    return workspace.resolve(), (root / website).resolve() if website else None


WORKSPACE, SITE_ROOT = configured_paths(ROOT)


@cache
def remote_website():
    """Pin one validated snapshot for the lifetime of a review process."""
    from scripts.publication.github import snapshot
    return snapshot(WORKSPACE / ".cache/hvkurs", offline=os.getenv("HVKURS_OFFLINE") == "1")


def website():
    return SITE_ROOT or remote_website()


def published_dir(root):
    """The configured workspace publishes to the website. Other roots are self-contained."""
    if root != WORKSPACE:
        return root / "data"
    site = website()
    data = site / "data"
    if not (site / "site/index.html").is_file() or not all(
        (data / name).is_file() for name in PUBLIC_FILES
    ):
        raise ValueError(f"Expected a website checkout with all three catalog files at {site}. Set HVKURS_SITE.")
    return data


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fingerprint(value):
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


@contextmanager
def data_lock(directory):
    lock = directory / ".catalog.lock"
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise ValueError(f"Catalog is locked: {lock}") from exc
    os.close(fd)
    try:
        yield
    finally:
        lock.unlink()


def normalize_part(value):
    value = value.strip().upper()
    # PDF extraction sometimes returns a literal backslash-n instead of a line break.
    compact = "".join(value.replace(r"\R", "").replace(r"\N", "").split())
    # Older identifiers and name-based keys can have meaningful spaces.
    if (len(compact) == 12 and compact.isalnum() and compact[:3].isalpha()
            and sum(c.isdigit() for c in compact) >= 3):
        return compact
    return value


def normalize_code(value):
    return " | ".join(normalize_part(part) for part in value.split("|"))


def course_codes(value):
    """Split a syllabus key into distinct component codes, preserving display order."""
    parts = normalize_code(value).split(" | ")
    if not all(parts) or any("\n" in p or "\r" in p for p in parts):
        raise ValueError("Ange en kurskod på varje sida om |.")
    if len(set(parts)) != len(parts):
        raise ValueError("En kombinerad kurs måste ha olika kurskoder.")
    return parts


def application_status(session, today):
    if session.installd:
        return "cancelled"
    deadline = parse_date(session.sista_ansokningsdag)
    if deadline and session.ansokningsstatus in {"open", "passed", "unknown"}:
        return "passed" if session.ansokningsstatus == "passed" or deadline < today else "open"
    return "unknown" if session.ansokningsstatus == "open" else session.ansokningsstatus
