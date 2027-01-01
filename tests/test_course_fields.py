import unittest

from scripts.catalog.references import REQUIRED
from scripts.review.course_fields import refine


def course(code, title, **fields):
    return dict(canonical_kurskod=code, kursbenamning=title, raw_kurskoder=[code],
                kallor=["fixture.pdf"], kursgrupp="Test", **fields)


class CourseFieldsTest(unittest.TestCase):
    def test_deputies_require_source_wording(self):
        row = course("A", "Test", befattningstaggar=["Gruppchef"], urval_raw="Arbetar som gruppchef/stf.")
        changed = refine(row, {})
        self.assertEqual(changed["befattningstaggar"], ["Gruppchef", "Ställföreträdande gruppchef"])
        self.assertEqual(row["befattningstaggar"], ["Gruppchef"])
        row["urval_raw"] = "Arbetar som gruppchef."
        self.assertEqual(refine(row, {}), row)

    def test_unique_reference_keeps_logic_and_numbers(self):
        refs = [{"kursbenamning": "Grundkurs samband (GKS)"}, {"kursbenamning": "Samband 2"}]
        row = course("A", "Test", **{REQUIRED: dict(kurser=[dict(typ="OR", alternativ=refs)])})
        directory = {"B": course("B", "Grundkurs samband"), "C": course("C", "Samband 1")}
        changed = refine(row, directory)
        self.assertEqual(changed[REQUIRED]["kurser"], [dict(typ="OR", alternativ=[{"kurskod": "B"}, refs[1]])])
        directory["D"] = course("D", "Grundkurs samband")
        self.assertEqual(refine(row, directory), row)

    def test_date_needs_agreement_on_century_from_same_source(self):
        row = course("A", "Test", review_note="faststallande_datum: 22-05-01")
        directory = {c: course(c, c, faststallande_datum="2022-05-01") for c in "BC"}
        self.assertEqual(refine(row, directory)["faststallande_datum"], "2022-05-01")
        directory["C"]["faststallande_datum"] = "1922-05-01"
        self.assertEqual(refine(row, directory), row)
        directory["C"].update(kallor=["other.pdf"], faststallande_datum="2022-05-01")
        self.assertEqual(refine(row, directory), row)
