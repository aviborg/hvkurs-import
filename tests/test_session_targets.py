import unittest

from scripts.catalog.models import Session
from scripts.review.session_targets import complete_series, session_target


def event(key, **overrides):
    fields = dict(session_id=key, canonical_kurskod="ABC", canonical_kurskoder=["ABC"],
                  kursbenamning="Test", region="MR S", ar=2028, ansokningsstatus="passed",
                  startdatum="2028-04-04", slutdatum="2028-04-06")
    return Session.model_validate({**fields, **overrides})


def target(row, existing, **options):
    item = dict(kind="sessions", id="new", candidate=row, matches=[], **options)
    return session_target(item, row, existing, [item])


class SessionTargetsTest(unittest.TestCase):
    def test_duplicates_and_distinct_audiences(self):
        row = event("new", malgrupp="Group A").model_dump()
        item = dict(kind="sessions", id="new", candidate=row, matches=[])
        other = dict(item, id="second", candidate=dict(row, session_id="second"))
        self.assertIsNone(session_target(item, row, [], [item, other]))
        other["candidate"]["malgrupp"] = "Group B"
        self.assertEqual(session_target(item, row, [], [item, other]), "")

    def test_target_requires_unique_compatible_identity(self):
        row = event("new").model_dump()
        self.assertEqual(target(row, [event("old")]), "old")
        self.assertIsNone(target(row, [event("old"), event("second")]))
        self.assertIsNone(target(row, [event("old", installd=True)]))
        self.assertIsNone(target(row, [event("old", startdatum="2028-04-03")]))
        self.assertIsNone(target(row, [], part_match={"ids": ["a", "b"]}))
        self.assertIsNone(target(dict(row, del_av_kurs="Del 2"), []))

    def test_only_confirmed_followup_restores_previous_series(self):
        first = dict(benamning="Del 1", startdatum="2028-01-03", slutdatum="2028-01-04")
        last = dict(benamning="Uppföljning", startdatum="2028-04-04", slutdatum="2028-04-06")
        old = event("old", startdatum=first["startdatum"], delar=[first, last],
                    ansokan_raw="2027-12-01", sista_ansokningsdag="2027-12-01")
        row = event("new", delar=[dict(last, benamning="Uppf.")]).model_dump()
        updated = complete_series(row, [old])
        self.assertEqual(updated["delar"], old.model_dump()["delar"])
        self.assertEqual(updated["ansokan_raw"], "2027-12-01")
        self.assertEqual(updated["sista_ansokningsdag"], "2027-12-01")
        self.assertEqual(target(updated, [old]), "old")
        self.assertEqual(len(row["delar"]), 1)
        row["delar"][0]["benamning"] = "Standalone"
        self.assertEqual(complete_series(row, [old]), row)
        self.assertIsNone(target(row, [old]))
