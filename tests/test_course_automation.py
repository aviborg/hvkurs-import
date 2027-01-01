import unittest
from copy import deepcopy
from unittest.mock import patch

from scripts.catalog.models import Course
from scripts.review.actions import apply_decisions
from scripts.review.automation import approve_courses
from scripts.review.evaluate_courses import score, summary
from scripts.review.workspace import SQLiteReview


CODE = "ABCGK1234567"


def proposal():
    row = Course(canonical_kurskod=CODE, raw_kurskoder=[CODE], kursbenamning="Testkurs",
                 kursgrupp="Övrigt", kallor=["test.pdf"], syfte="Test").model_dump()
    return dict(kind="courses", id="test", page=2, excerpt="Testkurs " + CODE, candidate=row,
                flags={}, matches=[])


class CourseAutomationTest(unittest.TestCase):
    def setUp(self):
        self.base = dict(courses=[], sessions=[])
        self.item = proposal()

    def test_prepare_approves_without_mutating_proposal(self):
        original = deepcopy(self.item["candidate"])
        workspace = object.__new__(SQLiteReview)
        workspace.folder = None
        with patch("scripts.review.workspace.prepare", return_value={"items": [self.item]}):
            package = workspace.prepare_package({"sha256": "fixture"}, None, [], None, self.base)
        self.assertEqual(self.item["decision"]["action"], "accept")
        self.assertEqual(apply_decisions(self.base, package)["courses"][0]["syfte"], "Test")
        self.item["decision"]["row"]["syfte"] = "Edited"
        self.assertEqual(self.item["candidate"], original)
        self.assertFalse(self.base["courses"])

    def test_ambiguity_and_saved_choices(self):
        for change in (dict(matches=["other"]), dict(flags={"syfte": "check"}),
                       dict(excerpt=""), dict(changed_sections=["syfte"]),
                       dict(prior={CODE: {"corrected": {"syfte": "old"}}}),
                       dict(advice={"conflicting_fields": ["syfte"]}), dict(decision={"action": "later"})):
            item = dict(self.item, **change)
            approve_courses([item], self.base, [])
            self.assertEqual(item.get("decision"), change.get("decision"))
        items = [self.item, dict(self.item, id="second")]
        approve_courses(items, self.base, [])
        self.assertFalse(any("decision" in i for i in items))

    def test_prior_rejection_and_changed_repeat_need_review(self):
        prior = deepcopy(self.item)
        prior["decision"] = dict(action="reject")
        previous = dict(items=[prior])
        approve_courses([self.item], self.base, [("old.pdf", previous)])
        self.assertNotIn("decision", self.item)
        prior["decision"] = dict(action="accept", row=prior["candidate"], marks=["syfte"])
        approve_courses([self.item], self.base, [], previous)
        self.assertNotIn("decision", self.item)
        prior["decision"]["marks"] = []
        self.item["candidate"]["syfte"] = "Changed"
        approve_courses([self.item], self.base, [], previous)
        self.assertNotIn("decision", self.item)

    def test_later_catalog_can_keep_reviewed_correction(self):
        old = dict(self.item["candidate"], syfte="Corrected")
        prior = dict(self.item, decision=dict(action="accept", row=old, marks=[]))
        candidate = dict(self.item["candidate"], kallor=["new.pdf"])
        item = dict(self.item, matches=[CODE], candidate=candidate)
        approve_courses([item], dict(self.base, courses=[old]), [("test.pdf", dict(items=[prior]))])
        self.assertEqual(item["decision"], dict(action="keep", target=CODE, marks=[]))

    def test_first_import_withholds_decisions_and_counts_course_errors_once(self):
        corrected = dict(self.item["candidate"], syfte="Changed", innehall="Added")
        saved = dict(self.item, decision=dict(action="accept", row=corrected, marks=[]))
        package = dict(items=[saved, dict(kind="sessions")])
        snapshot = deepcopy(package)
        self.assertEqual(score(self.base, package, []), (1, 0, 1))
        self.assertEqual(score(self.base, package, [], repeat=True), (1, 0, 0))
        self.assertEqual(package, snapshot)
        self.assertTrue(summary(215, 6, 3)["passes"])
        self.assertFalse(summary(215, 7, 0)["passes"])
        self.assertFalse(summary(215, 6, 4)["passes"])
        self.assertFalse(summary(0, 0, 0)["passes"])
