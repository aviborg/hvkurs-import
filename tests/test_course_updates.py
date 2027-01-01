import unittest
from copy import deepcopy

from scripts.catalog.models import Course
from scripts.review.course_updates import update


class CourseUpdatesTest(unittest.TestCase):
    def setUp(self):
        self.old = Course(canonical_kurskod="ABC123", kursbenamning="Testkurs",
                          kursgrupp="Övrigt", faststallande_datum="2020-05-01",
                          kursansvarig="HvSS", genomforande_skola="Hemvärnets stridsskola",
                          innehall="Tidigare", slutmal="Mål", delmal=["Steg 1"],
                          omfattning={"dagar": 3}).model_dump()
        self.item = dict(candidate=dict(self.old, kursansvarig=None, genomforande_skola="HvSS",
                                        innehall="Nytt"), matches=["ABC123"], flags={})

    def test_fill_omissions_without_mutating_sources(self):
        self.item["advice"] = dict(conflicting_fields=["genomforande_skola"],
                                   unavailable=True, uncertain_fields=["kursbenamning"])
        before = deepcopy((self.old, self.item))
        decision = update(self.item, self.old)
        self.assertEqual(decision["action"], "accept")
        self.assertEqual(decision["target"], "ABC123")
        self.assertEqual(decision["row"]["kursansvarig"], "HvSS")
        self.assertEqual(decision["row"]["innehall"], "Nytt")
        decision["row"]["delmal"].clear()
        self.assertEqual(before, (self.old, self.item))

    def test_uncertain_or_competing_matches(self):
        for change in (dict(matches=["ABC123", "XYZ123"]), dict(repeated_in_document=True),
                       dict(changed_sections=["innehall"]), dict(flags={"innehall": "?"}),
                       dict(advice={"match": "XYZ123"}), dict(advice={"uncertain_fields": ["kursbenamning"]}),
                       dict(advice={"conflicting_fields": ["innehall"]})):
            with self.subTest(change=change):
                self.assertIsNone(update(dict(self.item, **change), self.old))

    def test_conflicts_and_missing_sections(self):
        for change in (dict(canonical_kurskod="XYZ123"), dict(kursbenamning="Testkurs 2"),
                       dict(faststallande_datum="2021-01-02"), dict(genomforande_skola="Annan skola"),
                       dict(omfattning={"dagar": 4, "timmar": None}), dict(innehall=None),
                       dict(ovrigt="Kursen ger behörighet till fortsättningskursen."),
                       dict(ger_behorighet_till=[{"kurskod": "ABC123"}])):
            with self.subTest(change=change):
                item = dict(self.item, candidate=dict(self.item["candidate"], **change))
                self.assertIsNone(update(item, self.old))
