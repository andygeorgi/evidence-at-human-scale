"""Every row of the four invariant matrices, run against the checks.

A row builds a state from the stored examples and says what each component must answer about it (tests/invariants/*.json). The rows are the behavioral contracts of v1.0.11 in executable form:
the same state is asked of the semantic checks, of the commit check, of the ledger and of the canonical function of its invariant, and all of them must agree. A row that is a permutation of another
(the parents, the records, the log or the effects in another order) has no expectation of its own: it must answer exactly as the row it permutes.
"""
import unittest

import support  # noqa: F401  (puts scripts/ on the path)

import invariant_matrix as mx


class AncestryFailsClosed(unittest.TestCase):
    def test_every_row(self):
        for row in mx.rows("ancestry"):
            with self.subTest(row["id"], case=row["case"]):
                self.assertEqual(mx.compare(mx.run_ancestry(row), row["expect"]), {})


class QuantitiesStayExact(unittest.TestCase):
    def test_every_row(self):
        for row in mx.rows("exact_quantity"):
            with self.subTest(row["id"], case=row["case"]):
                self.assertEqual(mx.compare(mx.run_quantity(row), row["expect"]), {})


class ReviewChronologyIsBoundedOnBothSides(unittest.TestCase):
    def test_every_row(self):
        for row in mx.rows("review_chronology"):
            with self.subTest(row["id"], case=row["case"]):
                self.assertEqual(mx.compare(mx.run_review(row), row["expect"]), {})


class OneEffectiveCurrentVersion(unittest.TestCase):
    def test_every_row(self):
        for row in mx.rows("effective_version"):
            with self.subTest(row["id"], case=row["case"]):
                actual = mx.run_versions(row)
                wanted = [{"status": q["status"], "versions": q["versions"], "unreadable": q.get("unreadable", [])} for q in row.get("queries", [])]
                self.assertEqual(actual["queries"], wanted, "the effective version at each instant the row asks about")
                self.assertEqual(mx.compare(actual, {key: value for key, value in row["expect"].items() if key in ("validator", "gateway")}), {})


if __name__ == "__main__":
    unittest.main()
