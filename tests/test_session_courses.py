import unittest

from scripts.catalog.models import Course
from scripts.review.session_courses import linked_session, reviewed_labels


def course(code, name):
    return Course(canonical_kurskod=code, kursbenamning=name, kursgrupp="Övrigt")


def session(name, raw=None, codes=(), **extra):
    return dict(kind="sessions", candidate=dict(kursbenamning=name, raw_kurskod=raw,
                canonical_kurskod=next(iter(codes), ""), canonical_kurskoder=list(codes), **extra))


class SessionCourseTest(unittest.TestCase):
    def test_expanded_levels_must_be_unique(self):
        item = session("GC1 + GC2")
        courses = [course("G1 | G2", "Gruppchefskurs 1 + 2")]
        row, alias = linked_session(item, courses, {})
        self.assertEqual(row["canonical_kurskoder"], ["G1", "G2"])
        self.assertFalse(alias)
        self.assertEqual(item["candidate"]["canonical_kurskoder"], [])
        courses.append(course("G12", "GC1 + GC2"))
        self.assertIsNone(linked_session(item, courses, {}))

    def test_collision_and_alias_require_review(self):
        courses = [course("A", "Kurs 1"), course("B", "Kurs 2")]
        self.assertIsNone(linked_session(session("Kurs 1", "B", ["A"]), courses, {}))
        self.assertIsNone(linked_session(session("Kurs 1", "B", ["B"]), courses, {}))
        item = dict(session("Kurs 1", "T", ["A"]), alias_pairs={"T": "A"})
        self.assertIsNone(linked_session(item, courses, {}))

    def test_same_source_label_learns_only_approved_links(self):
        item = session("Kortnamn")
        courses = [course("A", "Långt namn"), course("B", "Annan kurs")]
        first = dict(item, decision=dict(action="accept", row=session("Kortnamn", codes=["A"])["candidate"]))
        second = dict(item, decision=dict(action="accept", row=session("Kortnamn", codes=["B"])["candidate"]))
        history = [("fixture.pdf", dict(items=[first]))]
        self.assertEqual(linked_session(item, courses, reviewed_labels(history))[0]["canonical_kurskod"], "A")
        history[0][1]["items"].append(second)
        self.assertIsNone(linked_session(item, courses, reviewed_labels(history)))
        second["decision"]["marks"] = ["canonical_kurskod"]
        self.assertEqual(linked_session(item, courses, reviewed_labels(history))[0]["canonical_kurskod"], "A")

    def test_pending_peer_keeps_source_unchanged(self):
        item = session("Test")
        code = "ABC12345678"
        peer = session("Test", code, olosta_kurskoder=[code])
        row, alias = linked_session(item, [], {}, [peer, item])
        self.assertEqual(row["olosta_kurskoder"], [code])
        self.assertIsNone(row["raw_kurskod"])
        self.assertFalse(alias)
        self.assertIsNone(linked_session(item, [], {}, [peer, session("Test", "ABC23456789")]))

    def test_abbreviations_remain_distinct(self):
        item = session("GK ABCD")
        peer = dict(session("GK XABCD"), source_link=dict(kursbenamning="GK XABCD"))
        self.assertIsNone(linked_session(item, [], {}, [item, peer]))
