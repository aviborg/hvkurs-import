import argparse
import sqlite3
from pathlib import Path

from scripts.catalog.common import SITE_ROOT, published_dir, PUBLIC_FILES, WORKSPACE, report_result


def main():
    parser = argparse.ArgumentParser(description="Validate the catalog files locally")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--data-dir", type=Path)
    source.add_argument("--reviewed", action="store_true", help="Check completed reviews before export")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    from hvkurs_public.catalog import read_public
    from hvkurs_public.relationships import join_courses, split_courses
    from scripts.publication.exchange import current
    from scripts.catalog.store import database

    try:
        directory = SITE_ROOT / "data" if SITE_ROOT else None
        if args.reviewed:
            revision, pair = current(WORKSPACE)
            records, relationships = split_courses(pair[0])
            join_courses(records, relationships)
            report = dict(revision=revision["rev"])
        else:
            directory = args.data_dir or published_dir(WORKSPACE)
            pair = read_public(directory)
            report = {}
        report.update(courses=len(pair[0]), sessions=len(pair[1]),
                      relationships=sum(1 for c in pair[0] if c.kursplan
                                        for g in c.kursplan.forkunskaper.kurser
                                        for r in g.alternativ if r.variant_id))
        protected = [database(WORKSPACE)]
        if directory:
            protected.extend(directory / name for name in PUBLIC_FILES)
        report_result(dict(report, errors=[]), args.report, protected)
    except (OSError, sqlite3.Error, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
