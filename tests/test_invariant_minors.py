"""The six minor corrections of v1.0.11, each held to its reproduction, to the boundary on either side of it, and to the behavior around it that must not change.

MIN-01 gap continuity compares times as instants; MIN-02 an ordinary completed retrieval keeps the order attempt <= completion <= as-of; MIN-03 an RFC 6901 pointer with a malformed escape does not
resolve; MIN-04 a wrapper is named once in COR001/COR002; MIN-05 a registry time finer than a microsecond is reported as one that cannot be compared exactly; MIN-06 the strict reader refuses a
number that a double does not hold digit for digit, whole or not, as its documentation says.
"""
import copy
import unittest

import support  # noqa: F401  (puts scripts/ on the path)

import invariant_fixtures as fx
from eahs import patch, semantics
from eahs.cases import mutate_model
from eahs.model import loads_strict, registry_problem, resolve_pointer

PACKET = ("C04", "PKT-0417", "v1")
SELECTION = ("C03", "SEL-0417", "v1")


def gap_of(data, state):
    return next(m for m in data["coverage_omissions_gaps"]["missingness"] if m["state"] == state)


def codes(model, *wanted):
    return [(f.code, f.location) for f in semantics.run_all(model) if f.code in wanted]


class MIN01GapContinuityComparesInstants(unittest.TestCase):
    """The packet must carry every gap of its selection. A time in a copied gap names the same gap whichever way the instant is written, and a different instant is a different gap."""

    def scenario_with(self, state, change):
        scenario = fx.Scenario()
        scenario.edit(PACKET, lambda d: change(gap_of(d, state)))
        return scenario.model()

    def test_the_stored_set_carries_every_gap(self):
        self.assertEqual(codes(fx.Scenario().model(), "MISS005"), [])

    def test_a_not_retrieved_gap_copied_with_another_spelling_of_the_completion_instant(self):
        for spelling in ("2026-11-23T09:52:00+00:00", "2026-11-23T10:52:00+01:00", "2026-11-23T09:52:00.000000Z", "2026-11-23T04:22:00-05:30"):
            with self.subTest(spelling):
                model = self.scenario_with("not_retrieved", lambda m: m.__setitem__("completed_at", spelling))
                self.assertEqual(codes(model, "MISS005"), [])

    def test_a_negative_gap_copied_with_another_spelling_of_the_observation_time(self):
        model = self.scenario_with("negative", lambda m: m.__setitem__("time", "2026-11-23T10:50:00+01:00"))
        self.assertEqual(codes(model, "MISS005"), [])

    def test_a_stale_gap_copied_with_another_spelling_of_the_evaluation_time(self):
        model = self.scenario_with("stale", lambda m: m["freshness"].__setitem__("evaluated_at", "2026-11-23T05:00:00-05:00"))
        self.assertEqual(codes(model, "MISS005"), [])

    def test_a_different_instant_is_still_a_different_gap(self):
        cases = {"not_retrieved": lambda m: m.__setitem__("completed_at", "2026-11-23T09:52:00.000001Z"),
                 "negative": lambda m: m.__setitem__("time", "2026-11-23T09:50:00.000001+00:00"),
                 "stale": lambda m: m["freshness"].__setitem__("evaluated_at", "2026-11-23T10:00:00.000001Z")}
        for state, change in cases.items():
            with self.subTest(state):
                self.assertEqual([code for code, _ in codes(self.scenario_with(state, change), "MISS005")], ["MISS005"])

    def test_a_time_that_cannot_be_read_is_the_same_only_when_written_alike(self):
        def both(selection_text, packet_text):
            scenario = fx.Scenario()
            scenario.edit(SELECTION, lambda d: next(m for m in d["conflicts_gaps"]["missingness"] if m["state"] == "not_retrieved").__setitem__("completed_at", selection_text))
            scenario.edit(PACKET, lambda d: gap_of(d, "not_retrieved").__setitem__("completed_at", packet_text))
            return [code for code, _ in codes(scenario.model(), "MISS005")]

        unreadable = "2026-11-23T09:52:00.1234567Z"
        self.assertEqual(both(unreadable, unreadable), [])
        self.assertEqual(both(unreadable, "2026-11-23T09:52:00.12345670Z"), ["MISS005"], "two spellings that cannot be read are not shown to be one instant")

    def test_a_difference_in_anything_but_a_time_is_still_a_missing_gap(self):
        model = self.scenario_with("negative", lambda m: m["coverage"].__setitem__("status", "partial"))
        self.assertIn("MISS005", [code for code, _ in codes(model, "MISS005")])
        model = self.scenario_with("stale", lambda m: m.__setitem__("expected_evidence", "Another expectation"))
        self.assertIn("MISS005", [code for code, _ in codes(model, "MISS005")])

    def test_a_gap_the_packet_leaves_out_is_still_found(self):
        scenario = fx.Scenario()
        scenario.edit(PACKET, lambda d: d["coverage_omissions_gaps"]["missingness"].pop())
        self.assertEqual([code for code, _ in codes(scenario.model(), "MISS005")], ["MISS005"])

    def test_entries_that_are_not_objects_are_the_same_gap_only_when_they_are_equal(self):
        """The comparison reads the times of an entry that is an object, and takes any other entry as it is (a model built in memory can hold one; the schema refuses it in a file)."""
        for first, second, expected in ((None, None, True), ("a gap", "a gap", True), ("a gap", "another gap", False), (None, {}, False), ({}, None, False), (5, 5.0, True), ([], {}, False)):
            with self.subTest(first=first, second=second):
                self.assertEqual(semantics._same_gap(first, second), expected)


class MIN02AnOrdinaryCompletedRetrievalKeepsTheOrderOfItsTimes(unittest.TestCase):
    """A selection is a snapshot as of one time. A unit of its census that says it completed must have been attempted no later than it completed, and completed no later than the as-of time."""

    AS_OF = "2026-11-23T10:00:00Z"

    def selection_with(self, index, **times):
        scenario = fx.Scenario()

        def change(d):
            for name, value in times.items():
                d["retrieval"][index][name] = {"state": "known", "value": value}
        scenario.edit(SELECTION, change)
        return scenario.model()

    def retrieval_findings(self, model):
        return [(f.code, f.location) for f in semantics.check_missingness(model) if f.code == "MISS001"]

    def test_the_stored_census_is_coherent(self):
        self.assertEqual(self.retrieval_findings(fx.Scenario().model()), [])

    def test_completing_one_microsecond_after_the_as_of_time_is_found_at_the_unit(self):
        model = self.selection_with(0, completed_at="2026-11-23T10:00:00.000001Z")
        self.assertEqual(self.retrieval_findings(model), [("MISS001", "/retrieval/0")])

    def test_completing_at_the_as_of_time_or_one_microsecond_before_is_allowed(self):
        for value in ("2026-11-23T10:00:00Z", "2026-11-23T09:59:59.999999Z", "2026-11-23T11:00:00+01:00"):
            with self.subTest(value):
                self.assertEqual(self.retrieval_findings(self.selection_with(0, completed_at=value)), [])

    def test_the_instant_is_compared_whichever_way_it_is_written(self):
        model = self.selection_with(0, completed_at="2026-11-23T11:00:00.000001+01:00")
        self.assertEqual(self.retrieval_findings(model), [("MISS001", "/retrieval/0")])

    def test_a_unit_attempted_after_it_completed_is_found(self):
        model = self.selection_with(0, attempted_at="2026-11-23T09:45:00.000001Z", completed_at="2026-11-23T09:45:00Z")
        self.assertEqual(self.retrieval_findings(model), [("MISS001", "/retrieval/0")])

    def test_attempted_when_it_completed_is_allowed(self):
        self.assertEqual(self.retrieval_findings(self.selection_with(0, attempted_at="2026-11-23T09:45:00Z", completed_at="2026-11-23T09:45:00Z")), [])

    def test_a_completion_time_that_cannot_be_compared_exactly_is_not_shown_to_be_in_time(self):
        model = self.selection_with(0, completed_at="2026-11-23T09:45:00.1234567Z")
        self.assertEqual(self.retrieval_findings(model), [("MISS001", "/retrieval/0")])

    def test_a_unit_that_does_not_say_it_completed_is_not_judged(self):
        scenario = fx.Scenario()

        def change(d):
            unit = d["retrieval"][0]
            unit["status"] = "failed"
            unit["completed_at"] = {"state": "unknown", "reason": "The service did not answer."}
        scenario.edit(SELECTION, change)
        self.assertEqual(self.retrieval_findings(scenario.model()), [])

    def test_a_completed_unit_that_states_no_completion_time_cannot_be_shown_to_have_completed_in_time(self):
        """A unit that says it completed and gives no completion time that can be read is not shown to have completed by the as-of time: it is judged as every other completed unit is, and the finding says so."""
        scenario = fx.Scenario()
        scenario.edit(SELECTION, lambda d: d["retrieval"][0].__setitem__("completed_at", {"state": "unknown", "reason": "Not recorded."}))
        model = scenario.model()
        self.assertEqual(self.retrieval_findings(model), [("MISS001", "/retrieval/0")])
        message = next(f.message for f in semantics.check_missingness(model) if f.code == "MISS001")
        self.assertIn("no completion time that can be compared exactly (unknown)", message)

    def test_the_unit_behind_a_not_retrieved_gap_is_judged_once_at_the_gap(self):
        # RETR-CREDIT-0417 is retrieval/5 and the not_retrieved gap rests on it: it keeps the finding it always had, and gets no second one.
        scenario = fx.Scenario()

        def late(d):
            d["retrieval"][5]["completed_at"] = {"state": "known", "value": "2026-11-23T10:00:00.000001Z"}
            for m in d["conflicts_gaps"]["missingness"]:
                if m["state"] == "not_retrieved":
                    m["completed_at"] = "2026-11-23T10:00:00.000001Z"
        scenario.edit(SELECTION, late)
        found = [(f.code, f.location) for f in semantics.check_missingness(scenario.model()) if f.code == "MISS001" and f.file.endswith("c03-SEL-0417-v1.json")]
        self.assertEqual(found, [("MISS001", "/conflicts_gaps/missingness/1")])

    def test_what_is_said_of_a_start_time_that_is_not_stated_or_cannot_be_compared(self):
        for attempted, said in (({"state": "unknown", "reason": "Not recorded."}, "no start time that can be compared exactly (unknown)"),
                                ({"state": "known", "value": "2026-11-23T09:45:00.1234567Z"}, "no start time that can be compared exactly ('2026-11-23T09:45:00.1234567Z')")):
            with self.subTest(said):
                scenario = fx.Scenario()
                scenario.edit(SELECTION, lambda d: d["retrieval"][0].__setitem__("attempted_at", attempted))
                found = [f for f in semantics.check_missingness(scenario.model()) if f.code == "MISS001"]
                self.assertEqual([f.location for f in found], ["/retrieval/0"])
                self.assertIn(said, found[0].message)

    def selection_without_a_gap_to_judge_at_the_gap(self, as_of):
        """The stored selection with the given as-of time and no not_retrieved gap, in the selection and in the packet bound to it: every completed unit of its census is then an ordinary one."""
        scenario = fx.Scenario()

        def change(d):
            d["identity_scope"]["as_of"] = as_of
            d["conflicts_gaps"]["missingness"] = [m for m in d["conflicts_gaps"]["missingness"] if m["state"] != "not_retrieved"]
        scenario.edit(SELECTION, change)
        scenario.edit(PACKET, lambda d: d["coverage_omissions_gaps"].__setitem__("missingness", [m for m in d["coverage_omissions_gaps"]["missingness"] if m["state"] != "not_retrieved"]))
        return scenario.model()

    def test_an_as_of_time_that_cannot_be_compared_is_a_finding_at_each_ordinary_unit_and_does_not_stop_the_check(self):
        model = self.selection_without_a_gap_to_judge_at_the_gap("2026-11-23T10:00:00.1234567Z")
        found = [f for f in semantics.check_missingness(model) if f.code == "MISS001" and f.file.endswith("c03-SEL-0417-v1.json")]
        completed = [unit["retrieval_unit_id"] for unit in model.get(*SELECTION).data["retrieval"] if unit["status"] == "completed"]
        self.assertEqual(len(found), len(completed))
        self.assertTrue(all("the as-of time of selection SEL-0417 v1 ('2026-11-23T10:00:00.1234567Z') cannot be compared exactly" in f.message for f in found), [f.message for f in found])

    def test_an_as_of_time_that_cannot_be_compared_is_an_input_that_cannot_be_judged_for_the_unit_behind_a_gap(self):
        scenario = fx.Scenario()
        scenario.edit(SELECTION, lambda d: d["identity_scope"].__setitem__("as_of", "2026-11-23T10:00:00.1234567Z"))
        with self.assertRaises(ValueError) as caught:
            semantics.check_missingness(scenario.model())
        self.assertIn("has an as-of time ('2026-11-23T10:00:00.1234567Z') that is not an RFC 3339 time", str(caught.exception))

    def test_what_is_said_of_a_unit_that_completes_after_the_as_of_time(self):
        model = self.selection_with(0, completed_at="2026-11-23T10:00:00.000001Z")
        found = [f for f in semantics.check_missingness(model) if f.code == "MISS001"]
        self.assertEqual(len(found), 1)
        self.assertIn("after the as-of time 2026-11-23T10:00:00Z of selection SEL-0417 v1: the result of a retrieval that had not completed by then is not part of the snapshot", found[0].message)

    def test_a_not_retrieved_gap_states_the_completion_time_of_its_unit_as_an_instant(self):
        for completed_at, expected in (("2026-11-23T09:52:00.000001Z", ["completed_at does not match the retrieval unit's completion time"]), ("2026-11-23T10:52:00+01:00", [])):
            with self.subTest(completed_at):
                scenario = fx.Scenario()
                scenario.edit(SELECTION, lambda d: next(m for m in d["conflicts_gaps"]["missingness"] if m["state"] == "not_retrieved").__setitem__("completed_at", completed_at))
                found = [f.message for f in semantics.check_missingness(scenario.model()) if f.code == "MISS001" and f.file.endswith("c03-SEL-0417-v1.json")]
                self.assertEqual(found, expected)

    def test_a_unit_behind_a_gap_that_only_the_selection_states_is_judged_at_that_gap_and_not_again_as_one_of_the_census(self):
        """The packet bound to the selection leaves the gap out (MISS005 reports that), so only the selection states it: the unit is behind that gap all the same."""
        late = "2026-11-23T10:00:00.000001Z"
        scenario = fx.Scenario()

        def change(d):
            d["retrieval"][5]["completed_at"] = {"state": "known", "value": late}
            next(m for m in d["conflicts_gaps"]["missingness"] if m["state"] == "not_retrieved")["completed_at"] = late
        scenario.edit(SELECTION, change)
        scenario.edit(PACKET, lambda d: d["coverage_omissions_gaps"].__setitem__("missingness", [m for m in d["coverage_omissions_gaps"]["missingness"] if m["state"] != "not_retrieved"]))
        found = [(f.code, f.location) for f in semantics.check_missingness(scenario.model()) if f.code == "MISS001" and f.file.endswith("c03-SEL-0417-v1.json")]
        self.assertEqual(found, [("MISS001", "/conflicts_gaps/missingness/1")])

    def test_a_unit_behind_a_gap_that_only_the_packet_states_is_judged_at_that_gap_and_not_again_as_one_of_the_census(self):
        scenario = fx.Scenario()

        def late(d):
            d["retrieval"][5]["completed_at"] = {"state": "known", "value": "2026-11-23T10:00:00.000001Z"}
            d["conflicts_gaps"]["missingness"] = [m for m in d["conflicts_gaps"]["missingness"] if m["state"] != "not_retrieved"]
        scenario.edit(SELECTION, late)
        scenario.edit(PACKET, lambda d: gap_of(d, "not_retrieved").__setitem__("completed_at", "2026-11-23T10:00:00.000001Z"))
        model = scenario.model()
        index = next(i for i, m in enumerate(model.get(*PACKET).data["coverage_omissions_gaps"]["missingness"]) if m["state"] == "not_retrieved")
        found = [(f.location, f.file.replace("\\", "/").rsplit("/", 1)[-1]) for f in semantics.check_missingness(model) if f.code == "MISS001"]
        self.assertEqual(found, [("/coverage_omissions_gaps/missingness/%d" % index, "c04-PKT-0417-v1.json")], "one finding, at the gap that the packet states")


class MIN03AMalformedPointerEscapeDoesNotResolve(unittest.TestCase):
    DOCUMENT = {"value": {"a~2b": 1, "a~": 2, "a~b": 3, "a/b": 4, "a~1": 5, "plain": 6, "list": [10, 20]}}

    def tried(self, pointer):
        try:
            return resolve_pointer(self.DOCUMENT, pointer)
        except (KeyError, IndexError, TypeError, ValueError):
            return "refused"

    def test_a_tilde_not_followed_by_0_or_1_is_refused_even_where_a_key_spells_it_out(self):
        for pointer in ("/value/a~2b", "/value/a~", "/value/a~b", "/value/a~x", "/value/~", "/value/a~~0"):
            with self.subTest(pointer):
                self.assertEqual(self.tried(pointer), "refused")

    def test_the_two_escapes_resolve_the_keys_they_name(self):
        self.assertEqual(self.tried("/value/a~0b"), 3)
        self.assertEqual(self.tried("/value/a~1b"), 4)
        self.assertEqual(self.tried("/value/a~01"), 5, "~01 is the key a~1: ~1 is decoded first and ~0 second")
        self.assertEqual(self.tried("/value/a~0"), 2)

    def test_the_pointers_that_have_always_resolved_still_do(self):
        self.assertEqual(self.tried("/value/plain"), 6)
        self.assertEqual(self.tried("/value/list/1"), 20)
        self.assertEqual(resolve_pointer(self.DOCUMENT, "/"), self.DOCUMENT)

    def test_a_pointer_that_is_not_text_or_does_not_start_with_a_slash_does_not_resolve(self):
        for pointer in ("value/plain", "value", "plain", 5, None, ["value"]):
            with self.subTest(repr(pointer)):
                self.assertEqual(self.tried(pointer), "refused")

    def test_the_patch_and_the_resolver_refuse_the_same_pointers(self):
        for pointer in ("/value/a~2b", "/value/a~", "/value/a~b", "/value/~", "/value/a~0b", "/value/a~1b", "/value/a~01", "/value/plain"):
            with self.subTest(pointer):
                self.assertEqual(bool(patch.pointer_problem(pointer)), self.tried(pointer) == "refused")

    def test_a_claim_that_cites_a_payload_by_a_pointer_with_a_malformed_escape_is_compared_only_with_the_references_that_resolve(self):
        """The claim is held to the payload that its pointer leads to. A pointer that does not resolve leads to none, and REF003 reports the pointer: nothing is compared with a payload that is not there. The same payload,
        cited by a pointer that is well formed and names the same key, is compared as it always was."""
        def findings(key, pointer):
            scenario = fx.Scenario()
            scenario.edit(("C02", "M3W-0417", "v1"), lambda d: d["content"]["payload"]["value"].__setitem__(key, {"result": "PASS", "quantity_received": 99}))
            scenario.edit(PACKET, lambda d: d["supported_claims_references"][3]["supporting_references"][0].__setitem__("payload_location", pointer))
            return [(f.code, f.location) for f in semantics.run_all(scenario.model()) if f.code in ("PKT001", "PKT005", "REF003")]
        self.assertEqual(findings("x~2", "/value/x~2"), [("REF003", "/supported_claims_references/3/supporting_references/0")])
        well_formed = findings("x~y", "/value/x~0y")
        self.assertEqual({code for code, _ in well_formed}, {"PKT005"}, "a pointer that resolves is compared as before")
        self.assertEqual({where for _, where in well_formed}, {"/supported_claims_references/3/text"})

    def test_what_a_claim_with_a_pointer_with_a_malformed_escape_is_held_to_depends_on_what_else_it_cites(self):
        """Where no payload that the claim cites resolves, it has nothing to be compared with and it is not held to what the claims that it cites say either: REF003 reports the pointer, and PKT001 and PKT005 are gone
        (v1.0.10 compared it with the payload that the characters of the pointer named). Beside a payload that resolves it is held to that payload and to the claims that it cites as before: a figure that only the
        unresolved payload held is no longer accounted for, and what the unresolved payload said that the claim did not state is no longer asked of it."""
        stored = support.example_model().get(*PACKET).data["supported_claims_references"][3]["text"]

        def findings(references, text):
            scenario = fx.Scenario()
            scenario.edit(("C02", "M3W-0417", "v1"), lambda d: d["content"]["payload"]["value"].__setitem__("x~2", {"result": "PASS", "quantity_received": 99}))

            def build(d):
                claim = d["supported_claims_references"][3]
                whole = copy.deepcopy(claim["supporting_references"][0])
                made = {"malformed": dict(copy.deepcopy(whole), payload_location="/value/x~2"), "whole": whole, "figure": dict(copy.deepcopy(whole), payload_location="/value/quantity_received"),
                        "quoted": copy.deepcopy(d["supported_claims_references"][2]["supporting_references"][0])}
                claim["supporting_references"] = [made[name] for name in references]
                claim["text"] = text
            scenario.edit(PACKET, build)
            return [(f.code, f.message) for f in semantics.run_all(scenario.model()) if f.code in ("PKT001", "PKT005", "REF003") and f.location.startswith("/supported_claims_references/3")]
        codes_of = lambda rows: sorted(code for code, _ in rows)
        self.assertEqual(codes_of(findings(["malformed", "quoted"], stored)), ["REF003"], "no payload resolves: not compared, and not held to the claim that it quotes")
        self.assertIn("PKT001", codes_of(findings(["whole", "quoted"], stored)), "positive control: with a payload that resolves, the quoted claim is still held to the text")
        self.assertEqual(codes_of(findings(["malformed", "figure"], "Goods receipt: 60 units received.")), ["REF003"], "what the unresolved payload said that the claim did not state is no longer asked of it")
        rows = findings(["malformed", "figure"], "Goods receipt: 60 units received, and 99 units also.")
        self.assertEqual(codes_of(rows), ["PKT005", "REF003"])
        unaccounted = [message for code, message in rows if code == "PKT005"]
        self.assertEqual(unaccounted, ["the claim states the figure 99, which what it cites does not account for (M3W-0417 v1 payload /value/quantity_received)"])

    def test_a_precondition_that_reads_a_pointer_with_a_malformed_escape_is_not_satisfied_and_the_receipts_of_the_attempt_are_held_to_that(self):
        """A rule on the payload of evidence reads its pointer from the registry. With a malformed escape the rule is not satisfied (PRECONDITION_FAILED), the stored receipts of the attempt say that it ran, and the replay
        of the commit check, which every receipt is held to, blocks it (AUTH004). The same rule with a well formed escape that names the same key holds and finds nothing."""
        for token, key, holds in (("res~2ult", "res~2ult", False), ("res~0ult", "res~ult", True)):
            with self.subTest(token):
                scenario = fx.Scenario()
                scenario.registry_edit(lambda raw: raw["preconditions"]["PRE-MATCH-PASS"].__setitem__("pointer", "/" + token))
                for record in sorted(scenario.instances):
                    if record[0] == "C02" and record[1].startswith("M3W-"):
                        scenario.edit(record, lambda d: d["content"]["payload"]["value"].__setitem__(key, "PASS"))
                model = scenario.model()
                self.assertEqual(fx.outcome(fx.decide(model)), ("ALLOW", []) if holds else ("BLOCK", ["PRECONDITION_FAILED"]))
                replayed = sorted((f.file.replace("\\", "/").rsplit("/", 1)[-1], f.location) for f in semantics.check_authority(model) if f.code == "AUTH004")
                self.assertEqual(replayed, [] if holds else [("c07-RCP-REL-0417-B-v1.json", "/outcome/state"), ("c07-RCP-REL-0417-B-v2.json", "/outcome/state")])


class MIN04AWrapperIsNamedOnceInTheCommonOriginFindings(unittest.TestCase):
    ALIAS = "GR-5521-ALIAS"

    def model(self, *mutations, edit_alias=None):
        from test_common_origin import alias_model
        return alias_model(edit_alias=edit_alias, mutations=list(mutations))

    def messages(self, model, code):
        return [f.message for f in semantics._check_corroboration(model, model.get(*PACKET)) if f.code == code]

    def test_a_wrapper_cited_twice_is_named_once_in_the_corroboration_finding(self):
        from test_common_origin import independent
        model = self.model(*independent([("GR-5521", "v1"), ("GR-5521", "v1"), (self.ALIAS, "v1")]))
        messages = self.messages(model, "COR001")
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0].count("GR-5521 v1"), 1, messages[0])
        self.assertEqual(messages[0].count(self.ALIAS + " v1"), 1, messages[0])
        self.assertIn("wrapped by GR-5521 v1 and %s v1" % self.ALIAS, messages[0])

    def test_a_wrapper_that_two_inferences_share_is_named_once_in_the_shared_origin_finding(self):
        from test_common_origin import rep, rest_on_alias, without_common_origin
        stored = fx_packet_inferences()
        both = [copy.deepcopy(stored[0]["supporting_references"][0]), copy.deepcopy(stored[1]["supporting_references"][0])]
        model = self.model(rest_on_alias(), rep("C04 PKT-0417 v1", "/labeled_inferences/1/supporting_references", both), without_common_origin(0), without_common_origin(1))
        messages = self.messages(model, "COR002")
        self.assertTrue(messages)
        for message in messages:
            self.assertEqual(message.count("GR-5521 v1"), 1, message)
            self.assertEqual(message.count(self.ALIAS + " v1"), 1, message)

    def test_one_wrapper_for_each_origin_is_named_as_before(self):
        from test_common_origin import independent
        model = self.model(*independent([("GR-5521", "v1"), (self.ALIAS, "v1")]))
        message, = self.messages(model, "COR001")
        self.assertIn("wrapped by GR-5521 v1 and %s v1" % self.ALIAS, message)

    def test_a_single_wrapper_cited_twice_is_one_record_and_is_not_listed_as_two(self):
        from test_common_origin import independent
        model = self.model(*independent([("GR-5521", "v1"), ("GR-5521", "v1")]))
        message, = self.messages(model, "COR001")
        self.assertEqual(message.count("GR-5521 v1"), 1, message)
        self.assertNotIn("wrapped by", message)


def fx_packet_inferences():
    return support.example_model().get(*PACKET).data["labeled_inferences"]


class MIN05ARegistryTimeFinerThanAMicrosecondIsOneThatCannotBeCompared(unittest.TestCase):
    def problem(self, text):
        raw = copy.deepcopy(fx.Scenario().registry.raw)
        raw["accountability"]["review_log"][0]["time"] = text
        return registry_problem(raw)

    def test_a_time_finer_than_a_microsecond_is_reported_as_one_that_cannot_be_compared_exactly(self):
        for text in ("2026-11-23T10:35:00.1234567Z", "2026-11-23T10:35:00.0000001+01:00", "2026-11-23T10:35:00.9999999999Z"):
            with self.subTest(text):
                message = self.problem(text)
                self.assertIn("entry 1 of 'accountability.review_log'", message)
                self.assertIn(repr(text), message)
                self.assertIn("microsecond", message)
                self.assertIn("compared exactly", message)
                self.assertNotIn("not an RFC 3339 time with a zone", message)

    def test_zeros_beyond_a_microsecond_are_the_same_instant_and_are_accepted(self):
        for text in ("2026-11-23T10:35:00.0000000Z", "2026-11-23T10:35:00.123456000Z"):
            with self.subTest(text):
                self.assertIsNone(self.problem(text))

    def test_a_time_that_is_not_a_time_with_a_zone_is_still_said_to_be_that(self):
        for text in ("2026-11-23T10:35:00", "2026-11-23 10:35:00Z", "yesterday", "2026-13-23T10:35:00Z", "2026-11-23T10:35:00+24:00", "2026-13-23T10:35:00.1234567Z", "2026-11-23T10:35:00.1234567+24:00", "2026-11-23T10:35:00.1234567"):
            with self.subTest(text):
                message = self.problem(text)
                self.assertIn("not an RFC 3339 time with a zone", message)
                self.assertNotIn("microsecond", message)

    def test_a_time_with_six_fractional_digits_is_accepted(self):
        self.assertIsNone(self.problem("2026-11-23T10:35:00.123456Z"))


class MIN06TheStrictReaderRefusesWhatADoubleDoesNotHoldDigitForDigit(unittest.TestCase):
    def refused(self, text):
        with self.assertRaises(ValueError) as caught:
            loads_strict(text)
        return str(caught.exception)

    def test_whole_numbers_beyond_what_a_double_holds_are_refused(self):
        for text in ("9007199254740993", "-9007199254740993", "12345678901234567", "1152921504606846976", "-1152921504606846976", "1152921504606846977", "18014398509481985", "123456789012345678901234567890"):
            with self.subTest(text):
                message = self.refused("[%s]" % text)
                self.assertIn(text.lstrip("-")[:20], message)

    def test_whole_numbers_a_double_holds_digit_for_digit_are_accepted(self):
        for text, value in (("0", 0), ("18400", 18400), ("-18400", -18400), ("9007199254740991", 9007199254740991), ("9007199254740992", 9007199254740992), ("-9007199254740992", -9007199254740992),
                            ("9007199254740994", 9007199254740994), ("12345678901234568", 12345678901234568), ("10000000000000000000000", 10 ** 22)):
            with self.subTest(text):
                loaded = loads_strict("[%s]" % text)
                self.assertEqual(loaded, [value])
                self.assertIsInstance(loaded[0], int)

    def test_the_rule_is_the_one_for_fractions_a_double_reads_the_number_and_prints_it_back_the_same(self):
        for text in ("40.000000000000001", "0.30000000000000004000000001", "9007199254740993.0", "1.00000000000000001e0"):
            with self.subTest(text):
                self.refused("[%s]" % text)
        for text in ("40.0", "0.1", "1e22", "1E-17", "19.0", "0.30000000000000004", "18400.5"):
            with self.subTest(text):
                loads_strict("[%s]" % text)

    def test_what_was_refused_before_is_still_refused(self):
        for text in ("NaN", "Infinity", "-Infinity", "1e400", "1" + "0" * 400):
            with self.subTest(text[:12]):
                self.refused("[%s]" % text)
        self.refused('{"a": 1, "a": 2}')

    def test_the_boundary_of_the_safe_integers_is_the_boundary_of_the_rule(self):
        self.assertEqual(loads_strict("[%d]" % 2 ** 53), [2 ** 53])
        self.refused("[%d]" % (2 ** 53 + 1))
        self.assertEqual(loads_strict("[%d]" % (2 ** 53 + 2)), [2 ** 53 + 2])
        self.refused("[%d]" % (-(2 ** 53) - 1))


if __name__ == "__main__":
    unittest.main()
