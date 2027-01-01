import unittest
from copy import deepcopy

from scripts.catalog.models import Session
from scripts.review.session_dates import checked_dates


def example(**changes):
    row = Session(session_id="test", canonical_kurskod="ABC", canonical_kurskoder=["ABC"],
                  kursbenamning="Testkurs", region="Test", ar=2027, ansokningsstatus="open",
                  vecka="704", startdatum="2027-01-27", slutdatum="2027-01-31",
                  sista_ansokningsdag="2026-11-13").model_dump()
    return dict(row, **changes)


class SessionDatesTest(unittest.TestCase):
    def test_correct_inconsistent_week_year_only(self):
        row = example(vecka="604")
        before = deepcopy(row)
        self.assertEqual(checked_dates({}, row), example())
        self.assertEqual(row, before)
        self.assertIsNone(checked_dates({}, example(vecka="605")))

    def test_repair_year_only_when_dates_weeks_and_deadline_agree(self):
        row = example(startdatum="2026-01-27", slutdatum="2026-01-31",
                      sista_ansokningsdag="2027-01-03")
        self.assertEqual(checked_dates({}, row), example(sista_ansokningsdag="2027-01-03"))
        row["sista_ansokningsdag"] = "2027-01-30"
        self.assertIsNone(checked_dates({}, row))

    def test_no_estimates_or_unverified_date_repairs(self):
        for changes in (dict(startdatum=None), dict(slutdatum="2027-01-32"),
                        dict(slutdatum="2027-01-26"), dict(sista_ansokningsdag="2027-01-30"),
                        dict(ar=2025), dict(del_av_kurs="Del 2")):
            self.assertIsNone(checked_dates({}, example(**changes)))
        calendar = dict(field="slutdatum", estimated=["slutdatum"],
                        dates=dict(startdatum="2027-01-27", slutdatum="2027-01-31"))
        self.assertIsNone(checked_dates(dict(calendar=calendar), example()))

    def test_date_range_overrides_syllabus_duration_but_not_part_conflicts(self):
        item = dict(flags=dict(slutdatum="Kursplanen anger 4 dagar. Schemat omfattar 5 dagar."))
        row = example(delar=[dict(benamning="Del 1", startdatum="2027-01-27", slutdatum="2027-01-28"),
                             dict(benamning="Del 2", startdatum="2027-01-30", slutdatum="2027-01-31")])
        self.assertEqual(checked_dates(item, row), row)
        row["delar"][1]["startdatum"] = "2027-01-28"
        self.assertIsNone(checked_dates(item, row))
        row["delar"].pop(0)
        self.assertIsNone(checked_dates(item, row))

    def test_explicit_unspecified_dates_remain_unspecified(self):
        row = example(datum_raw="ESO", vecka=None, startdatum=None, slutdatum=None)
        self.assertEqual(checked_dates({}, row), row)
        row["datum_raw"] = "2027-01-"
        self.assertIsNone(checked_dates({}, row))
