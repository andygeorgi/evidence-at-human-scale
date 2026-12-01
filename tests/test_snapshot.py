"""A decision snapshot is one context, one selection and one packet, and the packet rests on what was available at its as-of time.

The context (C01), the selection built under it (C03) and the packet built on both (C04) state one as-of time, compared as instants and not as
written. The selection reads no time that its context does not cover. The packet cites only evidence that was available at its as-of time, and a
proposal (C05) rests on the context of the packet it is bound to. These are decision-time checks on the snapshot. The commit-time checks of the
gateway ask another question at another time, and a later correction does not make an earlier snapshot wrong.
"""
import json
import unittest

import support  # noqa: F401  (puts scripts/ on the path)

from eahs import semantics
from eahs.cases import mutate_model, run_case
from eahs.gateway import same_instant
from eahs.status import FAIL, PASS

from test_validator_states import Scratch, cli

CTX1, CTX2 = "C01 CTX-0417 v1", "C01 CTX-0417 v2"
SEL1 = "C03 SEL-0417 v1"
PKT1, PKT2 = "C04 PKT-0417 v1", "C04 PKT-0417 v2"
GOODS_RECEIPT, MATCH, MONITOR = "C02 GR-5521 v2", "C02 M3W-0417 v2", "C02 MON-TREASURY-0001 v1"
ADMITTED, INGESTED = "/producer_admission/admission_time", "/times/ingestion"
CONTEXT_TIME, SELECTION_TIME, PACKET_TIME = "/time_risk_policy/as_of", "/identity_scope/as_of", "/decision_context_as_of/as_of"
CONTEXT_END, SELECTION_END = "/time_risk_policy/time_interval/end", "/identity_scope/time_scope/end"


def rep(path, value):
    return {"op": "replace", "path": path, "value": value}


def change(target, *ops):
    return {"target": target, "ops": list(ops)}


def codes(*mutations):
    """The codes the whole pipeline (schema, then semantics) reports once every mutation is applied."""
    found, _ = run_case(support.example_model(), support.schema(), {"mutations": list(mutations)})
    return found


def packet_findings(*mutations):
    model, _ = mutate_model(support.example_model(), list(mutations))
    return semantics.check_packets(model)


def where(findings):
    """(code, file name, location) of each finding, in a fixed order."""
    return sorted((f.code, f.file.replace("\\", "/").rsplit("/", 1)[-1], f.location) for f in findings)


class TheStoredSnapshotsAreCoherent(unittest.TestCase):
    def test_each_context_selection_and_packet_states_one_time_and_the_packet_rests_on_what_was_available(self):
        model = support.example_model()
        for version in ("v1", "v2"):
            context, selection, packet = model.get("C01", "CTX-0417", version), model.get("C03", "SEL-0417", version), model.get("C04", "PKT-0417", version)
            self.assertEqual(context.data["time_risk_policy"]["as_of"], selection.data["identity_scope"]["as_of"])
            self.assertEqual(selection.data["identity_scope"]["as_of"], packet.data["decision_context_as_of"]["as_of"])
        self.assertEqual(semantics.check_packets(model), [])


class AContextAndTheSnapshotBuiltUnderItStateOneTime(unittest.TestCase):
    MOVED = [rep(CONTEXT_TIME, "2026-11-23T10:01:00Z"), rep(CONTEXT_END, "2026-11-23T10:01:00Z")]

    def test_a_context_that_moves_its_as_of_time_while_its_selection_and_packet_stay_is_found(self):
        self.assertEqual(codes(change(CTX1, *self.MOVED)), ["PKT002"])
        found = packet_findings(change(CTX1, *self.MOVED))
        self.assertEqual(where(found), [("PKT002", "c03-SEL-0417-v1.json", "/identity_scope/as_of"), ("PKT002", "c04-PKT-0417-v1.json", "/decision_context_as_of/as_of")])
        for finding in found:
            for part in ("2026-11-23T10:00:00Z", "2026-11-23T10:01:00Z", "CTX-0417 v1"):
                self.assertIn(part, finding.message)

    def test_the_second_snapshot_is_held_to_the_same(self):
        moved = [rep(CONTEXT_TIME, "2026-11-23T14:11:00Z"), rep(CONTEXT_END, "2026-11-23T14:11:00Z")]
        self.assertEqual(codes(change(CTX2, *moved)), ["PKT002"])

    def test_the_as_of_time_of_the_context_alone_is_enough(self):
        self.assertEqual(codes(change(CTX1, rep(CONTEXT_TIME, "2026-11-23T10:01:00Z"))), ["PKT002"])

    def test_a_selection_that_moves_its_as_of_time_is_found_against_its_context_and_its_packet(self):
        found = packet_findings(change(SEL1, rep(SELECTION_TIME, "2026-11-23T10:01:00Z")))
        self.assertEqual(where(found), [("PKT002", "c03-SEL-0417-v1.json", "/identity_scope/as_of"), ("PKT002", "c04-PKT-0417-v1.json", "/decision_context_as_of/as_of")])

    def test_a_packet_that_moves_its_as_of_time_is_found_against_its_selection_and_its_context(self):
        found = packet_findings(change(PKT1, rep(PACKET_TIME, "2026-11-23T10:01:00Z")))
        self.assertEqual(where(found), [("PKT002", "c04-PKT-0417-v1.json", "/decision_context_as_of/as_of")] * 2)
        self.assertTrue(any("its selection SEL-0417 v1" in f.message for f in found))
        self.assertTrue(any("its context CTX-0417 v1" in f.message for f in found))

    def test_a_selection_that_reads_beyond_the_interval_of_its_context_is_found(self):
        found = packet_findings(change(SEL1, rep(SELECTION_END, "2026-11-23T10:01:00Z")))
        self.assertEqual(where(found), [("PKT002", "c03-SEL-0417-v1.json", "/identity_scope/time_scope")])
        self.assertIn("ends after the interval", found[0].message)
        found = packet_findings(change(SEL1, rep("/identity_scope/time_scope/start", "2025-11-23T00:00:00Z")))
        self.assertEqual(where(found), [("PKT002", "c03-SEL-0417-v1.json", "/identity_scope/time_scope")])
        self.assertIn("starts before the interval", found[0].message)

    def test_a_selection_may_read_less_of_the_interval_than_its_context_covers(self):
        """How much of the interval was read is a matter of coverage, which the packet states. The snapshot rule is only that nothing outside the interval was read."""
        for op in (rep("/identity_scope/time_scope/start", "2026-01-01T00:00:00Z"), rep(SELECTION_END, "2026-11-23T09:00:00Z")):
            with self.subTest(op["path"]):
                self.assertEqual(packet_findings(change(SEL1, op)), [])


class TheSameInstantWrittenAnotherWayIsOneTime(unittest.TestCase):
    SPELLINGS = ("2026-11-23T10:00:00Z", "2026-11-23T11:00:00+01:00", "2026-11-23T12:00:00+02:00", "2026-11-23T09:00:00-01:00", "2026-11-23T10:00:00.000Z", "2026-11-23T10:00:00.000000+00:00")

    def snapshot(self, context, selection, packet):
        return [change(CTX1, rep(CONTEXT_TIME, context), rep(CONTEXT_END, context)),
                change(SEL1, rep(SELECTION_TIME, selection), rep(SELECTION_END, selection)),
                change(PKT1, rep(PACKET_TIME, packet))]

    def test_one_instant_written_in_different_ways_is_one_snapshot(self):
        for i in range(len(self.SPELLINGS)):
            context, selection, packet = (self.SPELLINGS[(i + k) % len(self.SPELLINGS)] for k in range(3))
            with self.subTest(context=context, selection=selection, packet=packet):
                self.assertEqual(packet_findings(*self.snapshot(context, selection, packet)), [])
        self.assertEqual(codes(*self.snapshot(*self.SPELLINGS[1:4])), [])

    def test_another_instant_is_another_time(self):
        for other in ("2026-11-23T10:00:00+01:00", "2026-11-23T10:00:00.000001Z", "2026-11-23T09:59:59Z"):
            with self.subTest(other):
                self.assertIn("PKT002", codes(change(PKT1, rep(PACKET_TIME, other))))

    def test_the_comparison_reads_instants_and_compares_the_text_only_when_a_time_cannot_be_read(self):
        self.assertTrue(same_instant("2026-11-23T10:00:00Z", "2026-11-23T11:00:00+01:00"))
        self.assertTrue(same_instant("2026-11-23T10:00:00.000Z", "2026-11-23T10:00:00+00:00"))
        self.assertFalse(same_instant("2026-11-23T10:00:00Z", "2026-11-23T10:00:00.000001Z"))
        self.assertFalse(same_instant("2026-11-23T10:00:00Z", "2026-11-23T10:00:00+01:00"))
        finer_than_a_microsecond = "2026-11-23T10:00:00.0000001Z"
        self.assertTrue(same_instant(finer_than_a_microsecond, finer_than_a_microsecond))
        self.assertFalse(same_instant(finer_than_a_microsecond, "2026-11-23T10:00:00Z"))


class TheEvidenceAPacketRestsOnWasAvailableAtItsAsOfTime(unittest.TestCase):
    """The second packet is as of 14:10. A record it cites must have been admitted and ingested by then, and a time equal to the as-of time was reached."""

    LATE = "2026-11-23T14:11:00Z"

    def late(self, label, when=LATE, *paths):
        return change(label, *[rep(path, when) for path in (paths or (ADMITTED, INGESTED))])

    def test_support_that_became_available_after_the_cutoff_is_found(self):
        for label in (GOODS_RECEIPT, MATCH, MONITOR):
            with self.subTest(label):
                # The match result is derived from the goods receipt, so a receipt that came after the match result was admitted was not available to it either (LIN008).
                self.assertEqual(codes(self.late(label)), ["LIN008", "PKT007"] if label == GOODS_RECEIPT else ["PKT007"])

    def test_the_finding_names_the_record_the_cutoff_and_the_place_the_packet_cites_it(self):
        """The receipt is cited as a claim of its own, and the match result, which is derived from it, is cited as another: the second is found through the first."""
        found = packet_findings(self.late(GOODS_RECEIPT))
        self.assertEqual(where(found), [("PKT007", "c04-PKT-0417-v2.json", "/supported_claims_references/2/supporting_references/0"),
                                        ("PKT007", "c04-PKT-0417-v2.json", "/supported_claims_references/3/supporting_references/0")])
        for part in ("2026-11-23T14:10:00Z", "GR-5521 v2", "was admitted at 2026-11-23T14:11:00Z", "after the packet's as-of time"):
            self.assertIn(part, found[0].message)

    def test_either_time_alone_is_enough(self):
        for path, word in ((ADMITTED, "admitted"), (INGESTED, "ingested")):
            with self.subTest(word):
                found = packet_findings(self.late(GOODS_RECEIPT, self.LATE, path))
                self.assertEqual([f.code for f in found], ["PKT007", "PKT007"], "the receipt, and the match result that is derived from it")
                self.assertIn("was %s at 2026-11-23T14:11:00Z" % word, found[0].message)

    def test_a_record_available_exactly_at_the_cutoff_is_available(self):
        self.assertEqual(packet_findings(self.late(GOODS_RECEIPT, "2026-11-23T14:10:00Z")), [])
        self.assertEqual(packet_findings(self.late(GOODS_RECEIPT, "2026-11-23T15:10:00+01:00", ADMITTED), self.late(GOODS_RECEIPT, "2026-11-23T14:10:00Z", INGESTED)), [])

    def test_the_smallest_step_after_the_cutoff_is_after_it(self):
        self.assertEqual(codes(self.late(GOODS_RECEIPT, "2026-11-23T14:10:00.000001Z")), ["LIN008", "PKT007"])

    def test_support_of_an_inference_is_held_to_the_cutoff_too(self):
        found = packet_findings(change("C02 SUM-A-0417 v1", rep(ADMITTED, "2026-11-23T10:00:01Z")))
        self.assertEqual([(f.code, f.location) for f in found], [("PKT007", "/labeled_inferences/0/supporting_references/0")])

    def test_a_record_that_was_never_admitted_is_no_basis_at_any_time(self):
        found = packet_findings(change(GOODS_RECEIPT, rep("/producer_admission/admission_status", "quarantined")))
        self.assertEqual([f.code for f in found], ["PKT007", "PKT007"], "the receipt, and the match result that is derived from it")
        self.assertIn("admission status 'quarantined'", found[0].message)

    def test_a_record_whose_admission_time_cannot_be_read_cannot_be_shown_to_be_available(self):
        found = packet_findings(change(GOODS_RECEIPT, rep(ADMITTED, "unknown")))
        self.assertEqual([f.code for f in found], ["PKT007", "PKT007"], "the receipt, and the match result that is derived from it")
        self.assertIn("missing or unknown", found[0].message)

    def test_a_challenge_link_may_name_evidence_that_arrived_after_the_packet(self):
        """The first packet was invalidated by GR-5521 v2, admitted long after the packet's as-of time. The link says why the packet was challenged and is not what it rests on."""
        model = support.example_model()
        packet = model.get("C04", "PKT-0417", "v1")
        link = packet.data["review_version_history"]["challenge_links"][0]
        record = model.get("C02", link["record_id"], link["version"])
        self.assertGreater(record.data["producer_admission"]["admission_time"], packet.data["decision_context_as_of"]["as_of"])
        self.assertEqual(semantics.check_packets(model), [])

    def test_a_later_correction_does_not_make_the_earlier_packet_wrong(self):
        """The first packet rests on GR-5521 v1, which was current at its as-of time and was superseded afterwards. A packet is judged by what was available then."""
        model = support.example_model()
        self.assertEqual(model.get("C02", "GR-5521", "v1").data["lifecycle"]["state"], "superseded")
        self.assertEqual([f for f in semantics.check_packets(model) if f.file.endswith("c04-PKT-0417-v1.json")], [])

    def test_a_cutoff_that_cannot_be_read_is_an_input_error_that_names_the_packet(self):
        unreadable = "2026-11-23T10:00:00.0000001Z"
        model, _ = mutate_model(support.example_model(), [change(PKT1, rep(PACKET_TIME, unreadable))])
        with self.assertRaises(ValueError) as caught:
            semantics.check_packets(model)
        for part in ("c04-PKT-0417-v1.json", "PKT-0417 v1", unreadable, "Correct the time"):
            self.assertIn(part, str(caught.exception))


class AProposalRestsOnTheContextOfItsPacket(unittest.TestCase):
    def test_the_stored_proposals_rest_on_the_context_of_their_packets(self):
        model = support.example_model()
        for proposal in model.of("C05"):
            binding = proposal.data["identity_binding"]
            packet = model.get("C04", binding["packet_reference"]["id"], binding["packet_reference"]["version"])
            self.assertEqual(binding["context_reference"], packet.data["decision_context_as_of"]["context_reference"], proposal.label())

    def test_a_proposal_bound_to_another_version_of_the_context_than_its_packet_is_found(self):
        for target, other, packet in (("C05 ACT-REL-0417 v2", "v1", "PKT-0417 v2"), ("C05 ACT-HOLD-0417 v1", "v2", "PKT-0417 v1")):
            with self.subTest(target):
                bound_elsewhere = change(target, rep("/identity_binding/context_reference/version", other))
                self.assertEqual(codes(bound_elsewhere), ["PKT006"])
                found = packet_findings(bound_elsewhere)
                self.assertEqual([(f.code, f.location) for f in found], [("PKT006", "/identity_binding/context_reference")])
                self.assertIn(packet, found[0].message)
                self.assertIn("CTX-0417 %s" % other, found[0].message)


class ATimeScopeIsAnIntervalAndItsStartIsNotAfterItsEnd(unittest.TestCase):
    """The time scope of a selection is an interval: its start is no later than its end, compared as instants, and equal bounds are one instant and valid. It also lies within the interval of its context,
    CTX-0417 v1, which runs from 2025-11-24T00:00:00Z to 2026-11-23T10:00:00Z. A scope that starts after it ends is found at the scope even when each of its bounds lies within that interval."""

    START, END = "/identity_scope/time_scope/start", "/identity_scope/time_scope/end"
    FOUND = [("PKT002", "c03-SEL-0417-v1.json", "/identity_scope/time_scope")]

    def scope(self, start, end):
        return change(SEL1, rep(self.START, start), rep(self.END, end))

    def findings(self, start, end):
        return packet_findings(self.scope(start, end))

    def test_a_scope_that_starts_before_it_ends_inside_the_interval_is_accepted(self):
        for start, end in (("2026-01-01T00:00:00Z", "2026-06-01T00:00:00Z"), ("2025-11-24T00:00:00Z", "2026-11-23T10:00:00Z"), ("2026-06-01T00:00:00Z", "2026-06-01T00:00:00.000001Z")):
            with self.subTest(start=start, end=end):
                self.assertEqual(self.findings(start, end), [])

    def test_a_scope_whose_start_is_its_end_is_one_instant_and_is_accepted(self):
        for instant in ("2026-06-01T00:00:00Z", "2025-11-24T00:00:00Z", "2026-11-23T10:00:00Z"):
            with self.subTest(instant):
                self.assertEqual(self.findings(instant, instant), [])

    def test_a_start_one_microsecond_after_the_end_is_found_at_the_scope(self):
        found = self.findings("2026-06-01T00:00:00.000001Z", "2026-06-01T00:00:00Z")
        self.assertEqual(where(found), self.FOUND)
        for part in ("2026-06-01T00:00:00.000001Z", "2026-06-01T00:00:00Z", "starts after it ends"):
            self.assertIn(part, found[0].message)
        self.assertEqual(codes(self.scope("2026-06-01T00:00:00.000001Z", "2026-06-01T00:00:00Z")), ["PKT002"], "also when the whole pipeline runs")

    def test_a_start_after_the_interval_of_the_context_is_found(self):
        """The first two scopes end inside or before the interval, so each bound passes the test of the interval on its own. The third ends after it."""
        for end in ("2026-11-23T09:00:00Z", "2025-11-23T00:00:00Z", "2026-11-23T12:00:00Z"):
            with self.subTest(end):
                self.assertEqual(where(self.findings("2026-11-23T11:00:00Z", end)), self.FOUND)

    def test_an_end_before_the_interval_of_the_context_is_found(self):
        """The first two scopes start inside or after the interval. The third starts before it."""
        for start in ("2025-12-01T00:00:00Z", "2026-11-23T11:00:00Z", "2025-11-20T00:00:00Z"):
            with self.subTest(start):
                self.assertEqual(where(self.findings(start, "2025-11-23T00:00:00Z")), self.FOUND)

    def test_a_scope_that_the_interval_of_the_context_already_found_keeps_its_diagnostic(self):
        found = self.findings("2025-11-20T00:00:00Z", "2025-11-10T00:00:00Z")
        self.assertEqual(where(found), self.FOUND)
        self.assertIn("starts before the interval", found[0].message)
        self.assertNotIn("starts after it ends", found[0].message)
        found = self.findings("2026-12-01T00:00:00Z", "2026-11-30T00:00:00Z")
        self.assertEqual(where(found), self.FOUND)
        self.assertIn("ends after the interval", found[0].message)
        self.assertNotIn("starts after it ends", found[0].message)

    def test_the_bounds_are_compared_as_instants_and_not_as_written(self):
        """2026-06-01T00:30:00-05:00 is 05:30:00Z, so it is later than 04:00:00Z although it is written as an earlier time of day."""
        self.assertEqual(where(self.findings("2026-06-01T00:30:00-05:00", "2026-06-01T04:00:00Z")), self.FOUND)
        self.assertEqual(self.findings("2026-06-01T04:00:00Z", "2026-06-01T00:30:00-05:00"), [])
        for start, end in (("2026-06-01T01:00:00+01:00", "2026-06-01T00:00:00Z"), ("2026-06-01T00:00:00.000000Z", "2026-06-01T00:00:00+00:00"), ("2026-05-31T19:00:00-05:00", "2026-06-01T00:00:00Z")):
            with self.subTest(start=start, end=end):
                self.assertEqual(self.findings(start, end), [], "one instant written two ways is one instant")

    def test_a_bound_that_cannot_be_read_exactly_is_judged_as_it_was(self):
        found = self.findings("2026-06-01T00:00:00.0000001Z", "2026-06-01T00:00:00Z")
        self.assertEqual(where(found), self.FOUND)
        self.assertIn("cannot be compared exactly", found[0].message)


class AStaleLabelRestsOnAnEvaluationMadeNoLaterThanTheSnapshot(unittest.TestCase):
    """The selection and its packet call SCR-S1042 v1 stale, as evaluated at their as-of time, 2026-11-23T10:00:00Z, under a limit of 24 hours. An evaluation made after the as-of time says what was true after
    the snapshot, so it cannot justify a label in it. The selection and the copy of its gap in the packet are each judged, and a record exactly as old as the limit is fresh."""

    SELECTION_EVALUATED = "/conflicts_gaps/missingness/6/freshness/evaluated_at"
    PACKET_EVALUATED = "/coverage_omissions_gaps/missingness/6/freshness/evaluated_at"
    SCREENING, EVENT = "C02 SCR-S1042 v1", "/times/event/value"
    LATE = [("MISS003", "c03-SEL-0417-v1.json", SELECTION_EVALUATED), ("MISS003", "c04-PKT-0417-v1.json", PACKET_EVALUATED)]
    TOO_FRESH = [("MISS003", "c03-SEL-0417-v1.json", "/conflicts_gaps/missingness/6"), ("MISS003", "c04-PKT-0417-v1.json", "/coverage_omissions_gaps/missingness/6")]

    def evaluated(self, written, selection=True, packet=True):
        """Mutations that say the stale label was evaluated at `written`, in the selection and in the copy of the gap in its packet."""
        return ([change(SEL1, rep(self.SELECTION_EVALUATED, written))] if selection else []) + ([change(PKT1, rep(self.PACKET_EVALUATED, written))] if packet else [])

    def findings(self, *mutations):
        """The findings of the check of a stale label (MISS003) once every mutation is applied."""
        model, _ = mutate_model(support.example_model(), list(mutations))
        return [f for f in semantics.check_missingness(model) if f.code == "MISS003"]

    def test_the_stored_label_was_evaluated_at_the_as_of_time_and_is_accepted(self):
        selection = support.example_model().get("C03", "SEL-0417", "v1")
        self.assertEqual(selection.data["conflicts_gaps"]["missingness"][6]["freshness"]["evaluated_at"], selection.data["identity_scope"]["as_of"])
        self.assertEqual(self.findings(), [])

    def test_an_evaluation_at_the_as_of_time_or_before_it_is_accepted(self):
        for written in ("2026-11-23T10:00:00Z", "2026-11-23T09:59:59.999999Z", "2026-11-23T09:00:00Z"):
            with self.subTest(written):
                self.assertEqual(self.findings(*self.evaluated(written)), [])

    def test_the_as_of_time_written_another_way_is_the_same_instant(self):
        for written in ("2026-11-23T11:00:00+01:00", "2026-11-23T05:00:00-05:00", "2026-11-23T10:00:00.000000Z", "2026-11-23T10:00:00.0000000+00:00"):
            with self.subTest(written):
                self.assertEqual(self.findings(*self.evaluated(written)), [])

    def test_an_evaluation_after_the_as_of_time_is_found_in_the_selection_and_in_its_packet(self):
        for written in ("2026-11-23T10:00:00.000001Z", "2026-11-23T11:00:00Z", "2026-11-23T12:00:00+01:00", "2027-01-01T00:00:00Z"):
            with self.subTest(written):
                found = self.findings(*self.evaluated(written))
                self.assertEqual(where(found), self.LATE)
                for finding in found:
                    for part in (written, "2026-11-23T10:00:00Z", "SEL-0417 v1", "after"):
                        self.assertIn(part, finding.message)

    def test_each_copy_of_the_gap_is_judged_on_its_own(self):
        late = "2026-11-23T11:00:00Z"
        self.assertEqual(where(self.findings(*self.evaluated(late, packet=False))), self.LATE[:1])
        self.assertEqual(where(self.findings(*self.evaluated(late, selection=False))), self.LATE[1:])

    def test_a_record_exactly_as_old_as_the_limit_is_fresh_and_a_microsecond_older_is_stale(self):
        exact = change(self.SCREENING, rep(self.EVENT, "2026-11-22T10:00:00Z"))
        self.assertEqual(where(self.findings(exact)), self.TOO_FRESH, "24 hours old is not stale, so the label is found")
        older = change(self.SCREENING, rep(self.EVENT, "2026-11-22T09:59:59.999999Z"))
        self.assertEqual(self.findings(older), [], "24 hours and a microsecond old is stale, so the label is accepted")

    def test_a_label_found_for_the_age_of_its_record_keeps_that_finding_whenever_it_was_evaluated(self):
        fresh = change(self.SCREENING, rep(self.EVENT, "2026-11-23T08:00:00Z"))
        for written in ("2026-11-23T10:00:00Z", "2026-11-23T11:00:00Z"):
            with self.subTest(written):
                found = self.findings(fresh, *self.evaluated(written))
                self.assertEqual(where(found), self.TOO_FRESH)
                self.assertIn("labeled stale, but the record is", found[0].message)

    def test_a_fresh_record_and_no_stale_gap_is_accepted(self):
        fresh = change(self.SCREENING, rep(self.EVENT, "2026-11-23T09:00:00Z"))
        dropped = [{"target": SEL1, "ops": [{"op": "remove", "path": "/conflicts_gaps/missingness/6"}]},
                   {"target": PKT1, "ops": [{"op": "remove", "path": "/coverage_omissions_gaps/missingness/6"}]}]
        model, _ = mutate_model(support.example_model(), [fresh] + dropped)
        self.assertEqual([f.code for f in semantics.check_missingness(model) if f.code in ("MISS003", "MISS005")], [])

    def test_a_time_that_cannot_be_compared_exactly_is_still_reported_as_that(self):
        found = self.findings(*self.evaluated("2026-11-23T10:00:00.1234567Z"))
        self.assertEqual(where(found), self.LATE)
        for finding in found:
            self.assertIn("cannot be compared exactly", finding.message)

    def test_an_as_of_time_that_cannot_be_compared_exactly_adds_no_finding_of_its_own(self):
        """Nothing can be shown to be later than it. The gap that the check of a not_retrieved entry would stop at (it needs the as-of time) is taken out of both, to reach the stale label."""
        unreadable = "2026-11-23T10:00:00.1234567Z"
        mutations = [change(SEL1, rep("/identity_scope/as_of", unreadable)), {"target": SEL1, "ops": [{"op": "remove", "path": "/conflicts_gaps/missingness/1"}]},
                     {"target": PKT1, "ops": [{"op": "remove", "path": "/coverage_omissions_gaps/missingness/1"}]},
                     change(SEL1, rep("/conflicts_gaps/missingness/5/freshness/evaluated_at", "2026-11-23T11:00:00Z")), change(PKT1, rep("/coverage_omissions_gaps/missingness/5/freshness/evaluated_at", "2026-11-23T11:00:00Z"))]
        self.assertEqual(self.findings(*mutations), [])


class ThePublicCommandHoldsTheStaleLabelToTheSnapshotToo(Scratch):
    """The same rule through `validate_examples.py`, on a temporary copy of the examples: the semantic stage passes when the label was evaluated at the as-of time and fails when it was evaluated later."""

    SELECTION, PACKET = "04-selection-and-missingness/c03-SEL-0417-v1.json", "05-decision-packet/c04-PKT-0417-v1.json"

    def semantic_stage_after_an_evaluation_at(self, written):
        self.copy()
        self.edit_json(self.SELECTION, lambda d: d["conflicts_gaps"]["missingness"][6]["freshness"].update(evaluated_at=written))
        self.edit_json(self.PACKET, lambda d: d["coverage_omissions_gaps"]["missingness"][6]["freshness"].update(evaluated_at=written))
        done = cli("--examples", str(self.root), "--only", "semantics", "--json")
        stage = next(s for s in json.loads(done.stdout)["stages"] if s["stage"] == "semantics")
        return done.returncode, stage["status"], sorted((f["code"], f["file"].rsplit("/", 1)[-1], f["location"]) for f in stage["findings"])

    def test_an_evaluation_at_the_as_of_time_passes(self):
        self.assertEqual(self.semantic_stage_after_an_evaluation_at("2026-11-23T11:00:00+01:00"), (0, PASS, []))

    def test_an_evaluation_one_microsecond_after_it_fails_at_the_selection_and_at_the_packet(self):
        self.assertEqual(self.semantic_stage_after_an_evaluation_at("2026-11-23T10:00:00.000001Z"),
                         (1, FAIL, [("MISS003", "c03-SEL-0417-v1.json", "/conflicts_gaps/missingness/6/freshness/evaluated_at"),
                                    ("MISS003", "c04-PKT-0417-v1.json", "/coverage_omissions_gaps/missingness/6/freshness/evaluated_at")]))


if __name__ == "__main__":
    unittest.main()
