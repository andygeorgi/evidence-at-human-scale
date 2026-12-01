"""The behavioral contracts of the four invariants hold together.

The matrices in tests/invariants state each contract as rows: a state, and what every component must say about it. The oracles in invariant_oracles.py state the same contracts as rules, written without
the checks. Here the two are held against each other, and the matrices against themselves; nothing here runs a check. A row that disagrees with its oracle misreads the contract in one of them, and
the checks are not asked until it is put right.
"""
import json
import re
import unittest
from fractions import Fraction
from pathlib import Path

import support  # noqa: F401  (puts scripts/ on the path)

import invariant_matrix as mx
import invariant_oracles as oracle

DEFECTS = {"ancestry": "MAJ-01", "exact_quantity": "MAJ-02", "review_chronology": "MAJ-03", "effective_version": "MAJ-04"}
FLOW = {
    "hold": {"unit": "holds", "nominal": Fraction(1), "attempt": "2026-11-23T10:03:00Z", "observed": "2026-11-23T10:02:30Z", "verified": "2026-11-23T10:02:45Z"},
    "release": {"unit": "EUR", "nominal": Fraction(18400), "attempt": "2026-11-23T16:00:05Z", "observed": "2026-11-23T15:35:00Z", "verified": "2026-11-23T15:40:00Z"},
}


def known_codes():
    """Every code of the code base: the upper-case words that its scripts quote."""
    known = set()
    for path in sorted((Path(support.REPO) / "scripts").rglob("*.py")):
        known |= set(re.findall(r'"([A-Z][A-Z0-9_]{2,})"', path.read_text(encoding="utf-8")))
    return known


class TheMatricesAreWellFormed(unittest.TestCase):
    def test_each_matrix_states_its_contract_and_has_rows_with_distinct_ids(self):
        for name in mx.NAMES:
            matrix = mx.load(name)
            with self.subTest(name):
                self.assertTrue(matrix["invariant"] and len(matrix["contract"]) >= 5)
                ids = [row["id"] for row in matrix["rows"]]
                self.assertEqual(len(ids), len(set(ids)), "an id is used twice")
                self.assertTrue(all(row.get("case") for row in matrix["rows"]), "a row without a case")

    def test_a_row_that_a_defect_of_v1_0_10_changes_says_what_v1_0_10_did(self):
        for name in mx.NAMES:
            for row in mx.rows(name):
                with self.subTest(row["id"]):
                    self.assertEqual("defect" in row, "v1010" in row, "a defect row declares the old behavior, and only a defect row does")
                    if "v1010" in row:
                        self.assertLessEqual(set(row["v1010"]), set(row["expect"]), "the old behavior overrides only what the row expects")
                        self.assertNotEqual(row["v1010"], {key: row["expect"][key] for key in row["v1010"]}, "a defect row whose old behavior is the new one is not a defect")

    def test_every_material_defect_has_rows_and_controls(self):
        for name, defect in DEFECTS.items():
            with self.subTest(name):
                tagged = [row for row in mx.rows(name) if row.get("defect") == defect]
                controls = [row for row in mx.rows(name) if "defect" not in row and "permutation_of" not in row]
                self.assertGreaterEqual(len(tagged), 2, "the defect has more than one reproducing state")
                self.assertGreaterEqual(len(controls), 3, "and states that are controls, which hold in v1.0.10 and after")

    def test_a_permutation_names_a_row_that_is_not_a_permutation(self):
        for name in mx.NAMES:
            bases = {row["id"] for row in mx.load(name)["rows"] if "permutation_of" not in row}
            for row in mx.load(name)["rows"]:
                if "permutation_of" in row:
                    with self.subTest(row["id"]):
                        self.assertIn(row["permutation_of"], bases)
                        self.assertTrue(row["transform"])

    def test_the_four_matrices_have_a_permutation_each(self):
        for name in mx.NAMES:
            with self.subTest(name):
                self.assertTrue(any("permutation_of" in row for row in mx.load(name)["rows"]))

    def test_a_row_the_semantic_checks_cannot_reach_says_what_the_real_command_reports(self):
        for name in ("ancestry", "review_chronology"):
            for row in mx.rows(name):
                if row.get("gateway_only") or "pipeline" in row:
                    with self.subTest(row["id"]):
                        self.assertTrue(row.get("pipeline", {}).get("code"), "a row that bypasses a stage names the code the command reports")

    def test_the_permutation_of_a_log_that_is_not_a_palindrome_reverses_its_entries(self):
        rows = {row["id"]: row for row in mx.rows("review_chronology")}
        self.assertEqual(rows["C10"]["expect"]["entries"], [False, True, False, True])
        self.assertEqual(rows["C11"]["expect"]["entries"], [True, False, True, False])


class TheOraclesAgreeWithTheMatrices(unittest.TestCase):
    def test_ancestry(self):
        for row in mx.rows("ancestry"):
            with self.subTest(row["id"]):
                verdict = oracle.ancestry_verdict(mx.oracle_nodes(row))
                self.assertEqual(list(verdict), row["expect"]["gateway"])
                self.assertEqual(verdict[0] == "ALLOW", row["expect"]["eligible"], "the evidence is eligible for a precondition exactly when the attempt is not blocked for it")
                if not row.get("gateway_only"):
                    if row["nodes"]["R"].get("admitted_us", mx.DEFAULT_ADMITTED) <= 0:
                        self.assertEqual("REF001" in row["expect"]["validator"], "EVIDENCE_UNRESOLVED" in verdict[1], "the validator and the commit check agree about an unresolved parent")
                    else:
                        self.assertEqual(verdict[1], ["EVIDENCE_NOT_YET_ADMITTED", "PRECONDITION_FAILED"], "a record that was not available is refused for that alone, whatever its inputs")

    def test_effective_version_at_every_instant_a_row_asks_about(self):
        for row in mx.rows("effective_version"):
            versions = mx.oracle_versions(row)
            for q in row["queries"]:
                with self.subTest(row["id"], at_us=q["at_us"]):
                    status, named, unreadable = oracle.effective_version(versions, q["at_us"])
                    self.assertEqual((status, named, unreadable), (q["status"], q["versions"], q.get("unreadable", [])))

    def test_the_lifecycle_findings_and_the_commit_check_of_a_version_row(self):
        for row in mx.rows("effective_version"):
            versions = mx.oracle_versions(row)
            expect = row["expect"]
            with self.subTest(row["id"]):
                if "validator" in expect:
                    flags = oracle.lifecycle_flags(versions, row["cited"])
                    for code in ("LIFE008", "LIFE002"):
                        self.assertEqual(code in expect["validator"], code in flags, code)
                if "gateway" in expect:
                    self.assertEqual(list(oracle.attempt_verdict(versions, row["cited"], row.get("r_admitted_us", mx.DEFAULT_ADMITTED))), expect["gateway"])

    def test_the_effective_version_does_not_depend_on_the_order_the_versions_are_given_in(self):
        for row in mx.rows("effective_version"):
            versions = mx.oracle_versions(row)
            for q in row["queries"]:
                with self.subTest(row["id"], at_us=q["at_us"]):
                    self.assertEqual(oracle.effective_version(versions, q["at_us"]), oracle.effective_version(list(reversed(versions)), q["at_us"]))

    def test_review(self):
        for row in mx.rows("review_chronology"):
            with self.subTest(row["id"]):
                verdicts = mx.oracle_review(row)
                self.assertEqual(verdicts, row["expect"]["entries"])
                self.assertEqual("ROLE004" in row["expect"]["role"], not any(verdicts), "an approval needs one qualifying review, and says so when it has none")

    def test_quantity(self):
        for row in mx.rows("exact_quantity"):
            with self.subTest(row["id"]):
                expect = row["expect"]
                if row["flow"] == "equality":
                    self.assertEqual(expect["decision"], "ALLOW" if oracle.numbers_equal(row["payload"], row["equals"]) else "BLOCK")
                    self.assertEqual(expect["codes"], [] if expect["decision"] == "ALLOW" else ["PRECONDITION_FAILED"])
                    continue
                if row["flow"] == "freshness":
                    verdict = oracle.freshness_verdict(row)
                    self.assertEqual([expect["decision"], expect["codes"]] if "decision" in expect else expect["codes"], list(verdict) if isinstance(verdict, tuple) else verdict)
                    continue
                decision, codes, entry, state = oracle.quantity_verdict(row, FLOW[row["flow"]])
                self.assertEqual((decision, codes), (expect["decision"], expect["codes"]))
                self.assertEqual(None if entry is None else oracle.decimal_text(entry), expect["entry"])
                if "state" in expect:
                    self.assertEqual(state, expect["state"])


class TheOraclesTreatTheBoundariesAsTheContractsSayThey(unittest.TestCase):
    """The few facts the contracts state as rules, checked on the oracles directly, so that a matrix cannot quietly agree with a wrong oracle."""

    def test_the_review_window_is_closed_on_both_sides(self):
        self.assertEqual([oracle.review_qualifies(0, r, 10) for r in (-1, 0, 5, 10, 11)], [False, True, True, True, False])
        self.assertFalse(oracle.review_qualifies(0, None, 10))
        self.assertFalse(oracle.review_qualifies(None, 5, 10))
        self.assertFalse(oracle.review_qualifies(0, 5, None))

    def test_the_limit_is_exceeded_only_above_it(self):
        self.assertFalse(oracle.over_limit(Fraction(19), Fraction(1), Fraction(20)))
        self.assertTrue(oracle.over_limit(oracle.exact("19.00000000000000001"), Fraction(1), Fraction(20)))
        self.assertFalse(oracle.over_limit(oracle.exact("1.3"), Fraction(1), oracle.exact("2.3")))

    def test_a_decimal_text_is_worked_out_on_integers_and_rounds_no_digit(self):
        for text in ("19", "0.5", "19.00000000000000001", "2251799813685248.625", "-0.125", "1e22", "1e-300"):
            self.assertEqual(oracle.exact(oracle.decimal_text(oracle.exact(text))), oracle.exact(text), text)
        far = oracle.exact("19") + oracle.exact("1e-300")
        self.assertEqual(len(oracle.decimal_text(far)), len("19.") + 300)
        self.assertTrue(oracle.decimal_text(far).endswith("1"))
        self.assertEqual(oracle.decimal_text(Fraction(1, 3)), "1/3")

    def test_versions_are_in_force_from_their_effective_time_and_until_it(self):
        current = {"v": "v1", "state": "current", "admitted": 0, "effective": 10}
        ended = {"v": "v1", "state": "withdrawn", "admitted": 0, "effective": 10}
        self.assertEqual([oracle.standing(current, t) for t in (-1, 0, 9, 10, 11)], [False, False, False, True, True])
        self.assertEqual([oracle.standing(ended, t) for t in (-1, 0, 9, 10, 11)], [False, True, True, False, False])

    def test_a_version_needs_both_clocks_and_an_admitted_status_to_exist(self):
        late_ingestion = {"v": "v1", "admitted": 0, "ingested": 10, "effective": 0}
        self.assertEqual([oracle.exists(late_ingestion, t) for t in (0, 9, 10, 11)], [False, False, True, True])
        self.assertFalse(oracle.exists({"v": "v1", "admitted": 0, "effective": 0, "status": "quarantined"}, 5))
        self.assertIsNone(oracle.exists({"v": "v1", "admitted": None, "effective": 0}, 5))
        self.assertFalse(oracle.exists({"v": "v1", "admitted": 9, "ingested": None, "effective": 0}, 5), "a clock that is after t rules existence out whatever the other says")

    def test_a_time_that_cannot_be_read_is_not_a_fact(self):
        unreadable_effective = {"v": "v1", "admitted": 0, "effective": None}
        self.assertIsNone(oracle.standing(unreadable_effective, 5))
        self.assertEqual(oracle.effective_version([{"v": "v1", "admitted": 0, "effective": 0}, unreadable_effective | {"v": "v2"}], 5), ("ONE", ["v1"], ["v2"]))

    def test_two_versions_in_force_at_once_are_a_conflict_whatever_their_names(self):
        for names in (("v1", "v2"), ("v2", "v10"), ("v1", "v01"), ("v1", "latest")):
            versions = [{"v": name, "state": "current", "admitted": 0, "effective": 0} for name in names]
            self.assertEqual(oracle.effective_version(versions, 0)[0], "CONFLICT", names)

    def test_names_that_cannot_be_ordered_matter_only_when_no_two_are_in_force(self):
        self.assertFalse(oracle.cannot_be_ordered(["v1", "v2", "v10"]))
        self.assertTrue(oracle.cannot_be_ordered(["v1", "v01"]))
        self.assertTrue(oracle.cannot_be_ordered(["v1", "latest"]))
        self.assertFalse(oracle.cannot_be_ordered(["latest"]))

    def test_a_name_with_no_number_makes_every_other_version_a_partner_of_the_ambiguity(self):
        self.assertEqual(oracle.ambiguous_names(["latest", "v2", "v3"]), {"latest", "v2", "v3"})
        self.assertEqual(oracle.ambiguous_names(["v1", "v01", "v2"]), {"v1", "v01"})
        self.assertEqual(oracle.ambiguous_names(["latest"]), set())
        self.assertEqual(oracle.ambiguous_names(["v1", "v2"]), set())
        certain, unknown = {"v": "latest", "state": "current", "admitted": 0, "effective": 0}, {"v": "v2", "state": "withdrawn", "admitted": None, "ingested": 0, "effective": 0}
        self.assertEqual(oracle.effective_version([certain, unknown], 5), ("UNORDERED", ["latest", "v2"], ["v2"]), "whether v2 exists decides whether latest can be ordered at all")

    def test_one_attempt_described_twice_is_held_once_and_distinct_attempts_add_up(self):
        row = {"flow": "hold", "cap": "21", "prior": {"effects": ["19"]}}
        for same, blocked in ((True, False), (False, False)):
            other = dict(row, also={"effects": ["19"], "name": "OTHER", "same_attempt": same})
            decision = oracle.quantity_verdict(other, FLOW["hold"])[0]
            self.assertEqual(decision, "ALLOW" if same else "BLOCK", "two attempts of 19 are more than 21 with a hold more; one attempt described twice is 19")
        self.assertEqual(oracle.quantity_verdict(dict(row, cap="20", prior={"effects": ["19"]}), FLOW["hold"])[0], "ALLOW")

    def test_the_receipts_of_one_attempt_are_not_added_to_each_other_and_a_second_attempt_is(self):
        row = {"flow": "hold", "cap": "20", "prior": {"effects": ["19"]}}
        self.assertEqual(oracle.quantity_verdict(dict(row, also={"effects": ["19"], "name": "TWO", "same_attempt": True}), FLOW["hold"])[:2], ("ALLOW", []))
        self.assertEqual(oracle.quantity_verdict(dict(row, also={"effects": ["19"], "name": "TWO"}), FLOW["hold"])[:2], ("BLOCK", ["CUMULATIVE_LIMIT"]))
        many = dict(row, cap="7.000000000000001", prior={"effects": ["1", "1.5e-16"]}, also={"effects": ["1", "1.5e-16"], "name": "TWO", "copies": 5})
        self.assertEqual(oracle.quantity_verdict(many, FLOW["hold"])[:2], ("ALLOW", []))
        self.assertEqual(oracle.quantity_verdict(dict(many, cap="7"), FLOW["hold"])[:2], ("BLOCK", ["CUMULATIVE_LIMIT"]))

    def test_an_attempt_described_as_completed_and_as_partial_is_held_once_as_reserved_at_the_larger_entry(self):
        row = {"flow": "hold", "cap": "20", "prior": {"effects": ["19"]}, "also": {"effects": ["19", "1e-17"], "name": "TWO", "same_attempt": True, "outcome": "partial"}}
        decision, codes, entry, state = oracle.quantity_verdict(row, FLOW["hold"])
        self.assertEqual((decision, state, oracle.decimal_text(entry)), ("BLOCK", "reserved", "19.00000000000000001"))

    def test_an_effect_counts_once_at_the_largest_quantity_any_version_of_its_receipt_gives(self):
        a = lambda q: {"id": "A", "q": q}  # noqa: E731
        less = {"flow": "hold", "cap": "19", "prior": {"effects": [a("19")], "later_versions": [{"effects": [a("18")]}]}}
        self.assertEqual(oracle.quantity_verdict(less, FLOW["hold"])[:2], ("BLOCK", ["CUMULATIVE_LIMIT"]), "a later version that states less gives nothing back")
        again = {"flow": "hold", "cap": "20", "prior": {"effects": [a("19")], "later_versions": [{"effects": [a("19")]}]}}
        self.assertEqual(oracle.quantity_verdict(again, FLOW["hold"])[:2], ("ALLOW", []), "the same effect stated by two versions counts once")

    def test_an_effect_is_the_one_its_id_names_wherever_a_version_lists_it(self):
        ten, nine = {"id": "A", "q": "10"}, {"id": "B", "q": "9"}
        row = {"flow": "hold", "cap": "20", "prior": {"effects": [ten, nine], "later_versions": [{"effects": [nine, ten]}]}}
        decision, _, entry, _ = oracle.quantity_verdict(row, FLOW["hold"])
        self.assertEqual((decision, oracle.decimal_text(entry)), ("ALLOW", "19"), "10 and 9, however the versions order them, and not the larger of each place")
        self.assertEqual(oracle.quantity_verdict(dict(row, prior=dict(row["prior"], later_versions=[{"effects": [nine, ten, {"id": "C", "q": "1"}]}])), FLOW["hold"])[0], "BLOCK", "a new id is a new effect")

    def test_a_later_version_counts_only_once_it_is_known_and_says_how_the_attempt_holds_capacity(self):
        a, b = {"id": "A", "q": "19"}, {"id": "B", "q": "1e-17"}
        for verified, decision, state, entry in (("2026-11-23T10:03:00.000001Z", "ALLOW", "reserved", "19"), ("2026-11-23T10:03:00Z", "BLOCK", "consumed", "19.00000000000000001")):
            row = {"flow": "hold", "cap": "20", "prior": {"outcome": "partial", "effects": [a], "later_versions": [{"outcome": "completed_verified", "verified": verified, "effects": [a, b]}]}}
            got = oracle.quantity_verdict(row, FLOW["hold"])
            self.assertEqual((got[0], got[3], oracle.decimal_text(got[2])), (decision, state, entry), verified)

    def test_each_version_has_its_own_observation_time(self):
        row = {"flow": "hold", "cap": "20", "prior": {"effects": [{"id": "A", "q": "19"}], "later_versions": [{"observed": "2026-11-23T10:03:00.000001Z", "effects": [{"id": "A", "q": "19"}, {"id": "B", "q": "1e-17"}]}]}}
        self.assertEqual(oracle.quantity_verdict(row, FLOW["hold"])[:2], ("ALLOW", []))

    def test_a_version_that_leaves_a_terminal_outcome_is_not_a_state_of_the_attempt(self):
        row = {"flow": "hold", "cap": "20", "prior": {"effects": [{"id": "A", "q": "19"}], "later_versions": [{"outcome": "partial", "effects": [{"id": "A", "q": "19"}]}]}}
        with self.assertRaises(ValueError):
            oracle.quantity_verdict(row, FLOW["hold"])

    def test_each_scope_is_judged_on_the_entries_that_have_it(self):
        row = {"flow": "hold", "cap": "20", "cap2": "5", "newer_grant": True, "prior": {"effects": ["19"]}}
        self.assertEqual(oracle.quantity_verdict(row, FLOW["hold"])[:2], ("ALLOW", []), "an attempt under the earlier version holds nothing in the scope that the newer version added")
        also = dict(row, also={"effects": ["3"], "name": "TWO", "grant_version": 2})
        self.assertEqual(oracle.quantity_verdict(also, FLOW["hold"])[:2], ("BLOCK", ["CUMULATIVE_LIMIT"]), "the first scope: 22 and one more is over 20")
        second = dict(row, prior={"effects": ["3"], "grant_version": 2}, cap="20", cap2="3")
        self.assertEqual(oracle.quantity_verdict(second, FLOW["hold"])[:2], ("BLOCK", ["CUMULATIVE_LIMIT"]), "the second scope: 3 and one more is over 3")
        both = dict(second, cap2="4")
        self.assertEqual(oracle.quantity_verdict(both, FLOW["hold"])[:2], ("ALLOW", []))

    def test_a_receipt_under_another_grant_cannot_cite_a_second_version_of_it(self):
        """Another grant has one version here, so the row that says otherwise is refused by the oracle and by the interpreter alike, and not read as something else."""
        for row in ({"flow": "hold", "cap": "20", "other_grant": True, "prior": {"effects": ["1"], "grant_version": 2}},
                    {"flow": "hold", "cap": "20", "prior": {"effects": ["1"]}, "also": {"effects": ["1"], "name": "AAA", "other_grant": True, "grant_version": 2}}):
            with self.subTest(row["prior"].get("grant_version", "also")):
                with self.assertRaises(ValueError):
                    oracle.quantity_verdict(row, FLOW["hold"])
                with self.assertRaises(ValueError):
                    mx.quantity_model(dict(row, newer_grant=True, cap2="5"))

    def test_a_receipt_of_the_same_attempt_under_another_grant_is_an_entry_of_its_own(self):
        row = {"flow": "hold", "cap": "20", "prior": {"effects": ["19"]}, "also": {"effects": ["2"], "name": "AAA", "same_attempt": True, "other_grant": True}}
        decision, _, entry, state = oracle.quantity_verdict(row, FLOW["hold"])
        self.assertEqual((decision, oracle.decimal_text(entry), state), ("ALLOW", "19", "consumed"))

    def test_the_outcome_decides_what_an_attempt_holds(self):
        base = {"flow": "hold", "cap": "1"}
        for outcome, verified, expected in (("cancelled", "2026-11-23T10:02:45Z", None), ("cancelled", "2026-11-23T10:03:00.000001Z", "reserved"), ("rejected", "2026-11-23T10:03:00.000001Z", None),
                                            ("completed_verified", "2026-11-23T10:02:45Z", "consumed"), ("completed_verified", "2026-11-23T10:03:00.000001Z", "reserved"), ("partial", "2026-11-23T10:02:45Z", "reserved")):
            row = dict(base, prior={"effects": [], "outcome": outcome, "verified": verified})
            self.assertEqual(oracle.quantity_verdict(row, FLOW["hold"])[3], expected, (outcome, verified))

    def test_numbers_are_equal_as_written(self):
        self.assertTrue(oracle.numbers_equal("1e23", "int:100000000000000000000000"))
        self.assertTrue(oracle.numbers_equal("18400", "18400.0"))
        self.assertFalse(oracle.numbers_equal("1e23", "int:100000000000000000000001"))


class TheDeclaredDifferencesAreWellFormed(unittest.TestCase):
    """The differences from v1.0.10 that this release intends are declared before the two are compared (tests/invariants/differences.json). The comparison needs a copy of v1.0.10 and is not part of the suite,
    so the suite holds the list to its own shape: no difference is allowed that no family names, and no row of a matrix points at a family that is not declared."""

    def load(self):
        return json.loads((mx.MATRICES / "differences.json").read_text(encoding="utf-8"))

    def test_it_names_the_release_that_it_is_compared_with(self):
        baseline = self.load()["baseline"]
        self.assertEqual((baseline["tag"], baseline["tag_object"], baseline["commit"]),
                         ("v1.0.10", "07f08b8aec21b2cfd796baa0dbb284f599eb56ac", "809d80b7ba191736e80df23752eadbfcb4884cfd"))

    def test_each_family_says_where_it_applies_what_it_allows_and_why(self):
        ids = []
        for family in self.load()["families"]:
            with self.subTest(family["id"]):
                ids.append(family["id"])
                for key in ("kind", "invariant", "state", "old", "new", "why"):
                    self.assertTrue(isinstance(family.get(key), str) and family[key], key)
                self.assertIn(family["kind"], ("material", "minor", "derived", "metadata"))
                self.assertTrue(family["allowed"] and all(isinstance(item, str) and item for item in family["allowed"]), "a family lists what it allows")
        self.assertEqual(len(ids), len(set(ids)), "an id is used twice")

    def test_the_four_material_defects_the_six_minor_ones_and_the_release_metadata_are_each_declared(self):
        ids = {family["id"] for family in self.load()["families"]}
        self.assertLessEqual({"MAJ-01", "MAJ-02", "MAJ-03", "MAJ-04", "MIN-01", "MIN-02", "MIN-03", "MIN-04", "MIN-05", "MIN-06", "METADATA"}, ids)

    def test_each_family_says_in_codes_which_findings_and_reasons_it_may_add_remove_or_reword(self):
        """`codes` is the machine-readable form of what a family allows: the codes of the findings of the command, and of the reasons of the commit check, that it may add, remove or re-word. Each code is named in the text of
        the family and is a code that the code base knows, so the list that a comparison applies is the list that is declared."""
        known = known_codes()
        wildcards = []
        for family in self.load()["families"]:
            with self.subTest(family["id"]):
                codes = family["codes"]
                self.assertEqual(set(codes), {"findings", "reasons"})
                text = " ".join(family["allowed"])
                for section in ("findings", "reasons"):
                    self.assertEqual(set(codes[section]), {"added", "removed", "reworded"})
                    for kind, listed in codes[section].items():
                        self.assertEqual(listed, sorted(set(listed)), "%s %s: sorted, each code once" % (section, kind))
                        for code in listed:
                            if code == "*":
                                wildcards.append((family["id"], section, kind))
                                continue
                            self.assertIn(code, known, "%s is not a code of the code base" % code)
                            self.assertIn(code, text, "%s is not named in what %s allows" % (code, family["id"]))
        self.assertEqual(wildcards, [("MIN-06", "findings", "removed")], "only a document that the reader refuses leaves the findings of other stages unreported: one family lets any code go")

    CUES = {"added": re.compile(r"\badded\b"), "removed": re.compile(r"\bremoved\b|\bgone\b"), "reworded": re.compile(r"re-?worded|\btext of\b|\bmessage text\b")}

    def test_what_a_family_says_in_words_is_what_it_declares_in_codes(self):
        """The items of `allowed` and `codes` are two statements of one list, and they agree on the mark as well as on the code. An item that says a mark (added, removed or re-worded) names only codes that its family
        declares with that mark, so an item names codes that share its marks; and every code that `codes` declares with a mark is named in an item that says it. A mark that only the text, or only the table, makes is found."""
        families = self.load()["families"]
        anywhere = {code for family in families for section in family["codes"].values() for listed in section.values() for code in listed if code != "*"}
        for family in families:
            with self.subTest(family["id"]):
                declared = {mark: set() for mark in self.CUES}
                for section in ("findings", "reasons"):
                    for mark, listed in family["codes"][section].items():
                        declared[mark] |= set(listed)
                said = {mark: set() for mark in self.CUES}
                for item in family["allowed"]:
                    named = {code for code in anywhere if re.search(r"\b%s\b" % code, item)}
                    for mark, cue in self.CUES.items():
                        if cue.search(item):
                            said[mark] |= named
                            if "*" not in declared[mark]:
                                self.assertEqual(named - declared[mark], set(), "%s: an item says %s and names codes that `codes` does not declare as %s: %s" % (family["id"], mark, mark, item[:80]))
                for mark in self.CUES:
                    self.assertEqual(declared[mark] - said[mark] - {"*"}, set(), "%s: `codes` declares these as %s, and no item says so" % (family["id"], mark))

    def test_a_condition_that_a_family_gives_for_a_mark_is_said_in_its_prose(self):
        """`when` gives, for a code and a mark that depend on the shape of the state, the conditions under which the family allows it, each as a phrase. The gate reads the conditions from here and from no other copy,
        and the prose says the same: the code is a declared mark of the family, and each phrase is in an item that names the code and says the mark."""
        said = 0
        for family in self.load()["families"]:
            for section, by_code in family.get("when", {}).items():
                for code, by_mark in by_code.items():
                    for mark, phrases in by_mark.items():
                        with self.subTest(family["id"], code=code, mark=mark):
                            self.assertIn(code, family["codes"][section][mark], "`when` gives a condition for a mark that `codes` does not declare")
                            self.assertTrue(phrases and len(phrases) == len(set(phrases)) and all(isinstance(phrase, str) and phrase for phrase in phrases))
                            for phrase in phrases:
                                said += 1
                                self.assertTrue(any(re.search(r"\b%s\b" % code, item) and self.CUES[mark].search(item) and phrase in item for item in family["allowed"]),
                                                "no item of %s names %s, says %s and has the condition %r" % (family["id"], code, mark, phrase))
        self.assertGreater(said, 0, "no family gives a condition: the gate has nothing to judge the shape of a claim by")

    def test_a_row_that_a_defect_changes_points_at_a_family_that_is_declared(self):
        ids = {family["id"] for family in self.load()["families"]}
        for name in mx.NAMES:
            for row in mx.rows(name):
                if "defect" in row:
                    with self.subTest(row["id"]):
                        self.assertIn(row["defect"], ids)


if __name__ == "__main__":
    unittest.main()
