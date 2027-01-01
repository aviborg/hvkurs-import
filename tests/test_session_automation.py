import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import pypdfium2 as pdfium

from scripts.catalog.models import Course, Session
from scripts.review.evaluate_sessions import score
from scripts.review.session_automation import approve_sessions
from scripts.review.workspace import SQLiteReview


CODE = "ABCGK1234567"


def event():
    row = Session(session_id="test", canonical_kurskod=CODE, canonical_kurskoder=[CODE],
                  kursbenamning="Testkurs", raw_kurskod=CODE, region="MR S", ar=2028,
                  startdatum="2028-03-06", slutdatum="2028-03-08", ansokningsstatus="open",
                  import_keys=["key"], kallor=["example.pdf"]).model_dump()
    return dict(id="proposal", kind="sessions", candidate=row, page=1, excerpt="Testkurs " + CODE,
                flags={}, matches=[], source_link={}, source_flags={})


class SessionAutomationTest(unittest.TestCase):
    def setUp(self):
        self.course = Course(canonical_kurskod=CODE, kursbenamning="Testkurs",
                             raw_kurskoder=[CODE], kursgrupp="Övrigt").model_dump()
        self.base = dict(courses=[self.course], sessions=[])

    def test_prepare_and_relink_preserve_user_override(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        review = SQLiteReview(folder)
        path = folder / "example.pdf"
        with pdfium.PdfDocument.new() as pdf:
            pdf.new_page(200, 300)
            pdf.save(path)
        review.select(review.state()["revision"], name=path.name, content=path.read_bytes())

        def change(action, **fields):
            review.change(dict(action=action, revision=review.state()["revision"], **fields))

        course = dict(id="course", kind="courses", candidate=self.course, flags={"syfte": "check"},
                      matches=[], page=1, excerpt="Testkurs")
        with patch("scripts.review.workspace.prepare", return_value=dict(items=[course, event()])):
            change("prepare")
        self.assertNotIn("decision", review.state()["package"]["items"][1])
        approved = dict(action="accept", row=self.course, marks=[])
        change("save", id="course", decision=approved)
        item = review.state()["package"]["items"][1]
        self.assertEqual(item["decision"]["action"], "accept")
        self.assertIn("auto_reason", item)
        manual = dict(action="accept", row=dict(item["decision"]["row"], ort="Testort"), marks=[])
        change("save", id="proposal", decision=manual)
        change("save", id="course", decision=approved)
        item = review.state()["package"]["items"][1]
        self.assertNotIn("auto_reason", item)
        self.assertEqual(item["decision"]["row"]["ort"], "Testort")
        self.assertEqual(review.base()["sessions"], [])

    def test_target_is_unique_and_prior_audience_is_protected(self):
        item = event()
        existing = dict(item["candidate"], session_id="earlier")
        base = dict(self.base, sessions=[existing])
        item["matches"] = ["earlier"]
        approve_sessions([item], base, [])
        self.assertEqual(item["decision"]["target"], "earlier")
        existing["malgrupp"] = "Specialist"
        next_item = event()
        approve_sessions([next_item], base, [])
        self.assertNotIn("decision", next_item)

    def test_invalid_or_ambiguous_evidence_stays_pending(self):
        for change in (dict(page=None), dict(excerpt=""), dict(part_match={"ids": ["x"]}),
                       dict(advice={"conflicting_fields": ["ort"]}), dict(flags={"ort": "check"}),
                       dict(advice={"uncertain_fields": ["kursbenamning"]}),
                       dict(calendar={"field": "slutdatum", "estimated": ["slutdatum"]})):
            item = dict(event(), **change)
            approve_sessions([item], self.base, [])
            self.assertNotIn("decision", item, change)
        first, second = event(), dict(event(), id="two")
        approve_sessions([first, second], self.base, [])
        self.assertFalse(any("decision" in i for i in [first, second]))

    def test_no_automatic_restoration_of_synced_removal(self):
        item = event()
        old = dict(item["candidate"], session_id="old", import_keys=["previous"])
        self.base["direct_edits"] = [dict(sync=dict(sessions=[["old", old, None]]))]
        approve_sessions([item], self.base, [])
        self.assertNotIn("decision", item)

    def test_repeat_requires_unchanged_source_and_unmarked_approval(self):
        saved = event()
        saved["decision"] = dict(action="accept", row=dict(saved["candidate"], ort="Edited"), marks=[])
        package = dict(items=[saved])
        before = deepcopy(package)
        self.assertEqual(score(self.base, package, []), (1, 0, 1))
        self.assertEqual(score(self.base, package, [], repeat=True), (1, 0, 0))
        self.assertEqual(package, before)
        item = dict(event(), excerpt="A different source")
        approve_sessions([item], self.base, [], package)
        self.assertNotIn("decision", item)
        saved["decision"]["marks"] = ["ort"]
        self.assertEqual(score(self.base, package, [], repeat=True), (1, 1, 0))
        saved["decision"] = dict(action="reject")
        self.assertEqual(score(self.base, package, [], repeat=True), (1, 1, 0))
