"""Cross-component oracles: one state, every path that judges it, one answer.

A fix that changes one component fails here. Each state is run through the semantic checks (`run_all`), the commit check (`evaluate_commit`), the ledger reconstruction and the public command with the
state written to copied files, and the paths must agree with one another and with what the contract says (the oracles of invariant_oracles.py and the rows of the matrices, never what the checks answered).
"""
import json
import shutil
import subprocess
import sys
import unittest
from fractions import Fraction

import support  # noqa: F401  (puts scripts/ on the path)

import invariant_fixtures as fx
import invariant_matrix as mx
import invariant_oracles as oracle
from eahs import gateway, semantics

COMMAND = str(support.SCRIPTS / "validate_examples.py")
RELEASE_ENTRY = {"proposal": {"id": "ACT-REL-0417", "version": "v2"}, "grant": {"id": "GRT-APPR-0417-B", "version": "v1"}, "at": fx.ATTEMPT}
HOLD_ENTRY = {"proposal": {"id": "ACT-HOLD-0417", "version": "v1"}, "grant": {"id": "GRT-CLASS-HOLD", "version": "v1"}, "at": fx.HOLD_AT}


class Report(dict):
    """What the command found, by stage name (the findings of the stage); `status` is the status each stage reported."""

    def __init__(self, result):
        super().__init__((stage["stage"], stage["findings"]) for stage in result["stages"])
        self.status = {stage["stage"]: stage["status"] for stage in result["stages"]}
        self.exit_code = result["exit_code"]


class Command:
    """The public command run on a scenario written to copied files."""

    def __init__(self, test):
        self.test = test

    def run(self, scenario, entry=None, expect=None, order=None, rewrite=None, stages=("instances", "semantics", "gateway")):
        folder = fx.scratch_folder("oracle")
        self.test.addCleanup(shutil.rmtree, folder, True)
        root = scenario.write(folder / "set", order=order, rewrite=rewrite)
        if entry is not None:
            body = {"scenario_id": "oracle", "title": "oracle", "synthetic": True, "note": "written by a test", "evaluations": [dict(entry, label="the attempt", ledger="from_receipts", expect={"decision": expect[0], "codes": expect[1]})]}
            (root / "99-synthetic").mkdir(exist_ok=True)
            (root / "99-synthetic" / "gateway-scenarios.json").write_text(json.dumps(body), encoding="utf-8")
        done = subprocess.run([sys.executable, COMMAND, "--examples", str(root), "--json", "--only", ",".join(stages)], capture_output=True, text=True, encoding="utf-8")
        return Report(json.loads(done.stdout))


def codes(findings):
    return sorted({f["code"] for f in findings})


def at_location(findings, code):
    return sorted((f["file"].replace("\\", "/").rsplit("/", 1)[-1], f["location"]) for f in findings if f["code"] == code)


def ancestry_scenario(parents, present=()):
    scenario = fx.release_scenario()
    for record_id in present:
        fx.node(scenario, record_id, "v1", kind="leaf")
    fx.node(scenario, fx.MATCH_ID, "v1", parents=[(p, "v1") for p in parents])
    return scenario


class AnUnresolvedDeclaredParent(unittest.TestCase):
    """Semantics reports it, the commit check blocks, the evidence is not eligible for a precondition, and the command says the same, whatever the order of the parents, the records and the files."""

    BLOCK = ("BLOCK", ["EVIDENCE_UNRESOLVED", "PRECONDITION_FAILED"])

    def test_every_path_agrees(self):
        scenario = ancestry_scenario(["ANC-P1", "ANC-GONE"], present=["ANC-P1"])
        model = scenario.model()
        record = model.get("C02", fx.MATCH_ID, "v1")
        self.assertIn("REF001", {f.code for f in semantics.run_all(model)})
        self.assertEqual(fx.outcome(fx.decide(model)), self.BLOCK)
        self.assertFalse(gateway.usable_at(record, fx.ATTEMPT_AT, model), "the evidence is not eligible for a precondition")
        found = Command(self).run(scenario, RELEASE_ENTRY, self.BLOCK)
        self.assertEqual(at_location(found["semantics"], "REF001"), [("c02-M3W-ANC-v1.json", "/lineage/parent_references/1")])
        self.assertEqual([f for f in found["gateway"]], [], "the command's gateway replay gives the same decision")

    def test_the_command_does_not_agree_with_a_wrong_expectation(self):
        found = Command(self).run(ancestry_scenario(["ANC-GONE"]), RELEASE_ENTRY, ("ALLOW", []))
        self.assertEqual(codes(found["gateway"]), ["GW001"], "the replay really evaluates: an expectation of ALLOW is refused")

    def test_a_resolved_parent_is_allowed_by_every_path(self):
        scenario = ancestry_scenario(["ANC-P1"], present=["ANC-P1"])
        model = scenario.model()
        self.assertNotIn("REF001", {f.code for f in semantics.run_all(model)})
        self.assertEqual(fx.outcome(fx.decide(model)), ("ALLOW", []))
        self.assertTrue(gateway.usable_at(model.get("C02", fx.MATCH_ID, "v1"), fx.ATTEMPT_AT, model))
        found = Command(self).run(scenario, RELEASE_ENTRY, ("ALLOW", []))
        self.assertEqual(codes(found["semantics"]), [])
        self.assertEqual(found["gateway"], [])

    def test_the_order_of_the_parents_the_records_and_the_files_decides_nothing(self):
        outcomes = set()
        for parents in (["ANC-P1", "ANC-GONE"], ["ANC-GONE", "ANC-P1"]):
            for model_order in (None, "reversed"):
                scenario = ancestry_scenario(parents, present=["ANC-P1"])
                model = scenario.model(order=model_order)
                outcomes.add((tuple(fx.outcome(fx.decide(model))[1]), fx.outcome(fx.decide(model))[0], gateway.usable_at(model.get("C02", fx.MATCH_ID, "v1"), fx.ATTEMPT_AT, model), tuple(codes([{"code": f.code} for f in semantics.run_all(model)]))))
        self.assertEqual(len(outcomes), 1, outcomes)
        for file_order in (None, "reversed"):
            found = Command(self).run(ancestry_scenario(["ANC-GONE", "ANC-P1"], present=["ANC-P1"]), RELEASE_ENTRY, self.BLOCK, order=file_order)
            self.assertEqual(found["gateway"], [])
            self.assertEqual(len(at_location(found["semantics"], "REF001")), 1)

    def test_an_unresolved_parent_deep_in_the_ancestry_is_found_by_every_path(self):
        scenario = fx.release_scenario()
        fx.node(scenario, "ANC-P2", "v1", parents=[("ANC-P3", "v1")])
        fx.node(scenario, "ANC-P1", "v1", parents=[("ANC-P2", "v1")])
        fx.node(scenario, fx.MATCH_ID, "v1", parents=[("ANC-P1", "v1")])
        model = scenario.model()
        self.assertEqual(fx.outcome(fx.decide(model)), self.BLOCK)
        found = Command(self).run(scenario, RELEASE_ENTRY, self.BLOCK)
        self.assertEqual(at_location(found["semantics"], "REF001"), [("c02-ANC-P2-v1.json", "/lineage/parent_references/0")])
        self.assertEqual(found["gateway"], [])


class AConflictOfTwoCurrentVersions(unittest.TestCase):
    BLOCK = ("BLOCK", ["EVIDENCE_NOT_CURRENT", "PRECONDITION_FAILED"])

    def conflict(self):
        scenario = fx.release_scenario()
        fx.node(scenario, "ANC-P1", "v1", kind="leaf")
        fx.node(scenario, "ANC-P1", "v2", kind="leaf", admitted=fx.at(-3600 * 10 ** 6))
        fx.node(scenario, fx.MATCH_ID, "v1", parents=[("ANC-P1", "v1")])
        return scenario

    def test_every_path_agrees(self):
        scenario = self.conflict()
        model = scenario.model()
        found_in_process = {f.code for f in semantics.run_all(model)}
        self.assertTrue({"LIFE008", "LIFE002"} <= found_in_process, found_in_process)
        self.assertEqual(fx.outcome(fx.decide(model)), self.BLOCK)
        self.assertEqual(gateway.effective_c02_version(model, "ANC-P1", fx.ATTEMPT_AT).status, "CONFLICT")
        found = Command(self).run(scenario, RELEASE_ENTRY, self.BLOCK)
        self.assertIn("LIFE008", codes(found["semantics"]))
        self.assertEqual(found["gateway"], [])

    def test_the_command_reads_the_files_in_either_order_and_says_the_same(self):
        first = Command(self).run(self.conflict(), RELEASE_ENTRY, self.BLOCK)
        second = Command(self).run(self.conflict(), RELEASE_ENTRY, self.BLOCK, order="reversed")
        self.assertEqual(codes(first["semantics"]), codes(second["semantics"]))
        self.assertEqual((first["gateway"], second["gateway"]), ([], []))

    def test_the_conflict_of_the_cited_record_is_said_and_the_lifecycle_of_its_inputs_is_not(self):
        """The commit check says what is wrong at the first step that finds a problem: a cited record whose own versions are in conflict is refused for that, and its withdrawn input is not named as well."""
        row = next(r for r in mx.rows("ancestry") if r["id"] == "A39")
        model = mx.ancestry_model(row)
        reasons = [r for r in fx.decide(model).reasons if r.code == "EVIDENCE_NOT_CURRENT"]
        self.assertEqual(len(reasons), 1, [r.message for r in reasons])
        self.assertIn("M3W-ANC", reasons[0].message)
        self.assertNotIn("ANC-P1", reasons[0].message)
        self.assertEqual(sorted({f.code for f in semantics.run_all(model)} & {"LIFE002", "LIFE008"}), ["LIFE002", "LIFE008"])
        without = mx.ancestry_model({"nodes": {"R": {"parents": ["P1"]}, "P1": {"state": "withdrawn", "effective_us": -1}}})
        alone = [r.message for r in fx.decide(without).reasons if r.code == "EVIDENCE_NOT_CURRENT"]
        self.assertEqual(len(alone), 1)
        self.assertIn("ANC-P1", alone[0], "with a single version of the cited record the input's lifecycle is what is said")

    def test_a_sibling_whose_time_cannot_be_compared_is_said_and_the_lifecycle_of_the_inputs_is_not(self):
        row = next(r for r in mx.rows("ancestry") if r["id"] == "A44")
        reasons = [r for r in fx.decide(mx.ancestry_model(row)).reasons if r.code != "PRECONDITION_FAILED"]
        self.assertEqual([r.code for r in reasons], ["EVIDENCE_TIME_UNKNOWN"], [r.message for r in reasons])
        self.assertIn("M3W-ANC", reasons[0].message)
        self.assertNotIn("ANC-P1", reasons[0].message)

    def test_before_the_later_version_is_effective_the_earlier_current_version_is_usable(self):
        scenario = fx.release_scenario()
        fx.node(scenario, "ANC-P1", "v1", kind="leaf")
        fx.node(scenario, "ANC-P1", "v2", kind="leaf", admitted=fx.at(3600 * 10 ** 6))
        fx.node(scenario, fx.MATCH_ID, "v1", parents=[("ANC-P1", "v1")])
        model = scenario.model()
        self.assertEqual(fx.outcome(fx.decide(model)), ("ALLOW", []), "a decision before the conflict holds is read as it was")
        self.assertIn("LIFE008", {f.code for f in semantics.run_all(model)}, "the conflict itself is reported")
        found = Command(self).run(scenario, RELEASE_ENTRY, ("ALLOW", []))
        self.assertEqual(found["gateway"], [])
        self.assertIn("LIFE008", codes(found["semantics"]))

    def test_the_corrected_chain_of_the_examples_reopened_is_a_conflict_in_every_path_and_in_the_active_packet(self):
        """GR-5521 and M3W-0417 were corrected: v1 superseded when v2 became current. Mark the old M3W-0417 version current again and the two are both current."""
        scenario = fx.Scenario()

        def reopened(data):
            data["lifecycle"] = {"state": "current", "effective_time": data["producer_admission"]["admission_time"], "reason": "Reopened by a test."}
        scenario.edit(("C02", "M3W-0417", "v1"), reopened)
        model = scenario.model()
        found_in_process = {f.code for f in semantics.run_all(model)}
        self.assertIn("LIFE008", found_in_process)
        self.assertIn("LIFE003", found_in_process, "the packet that is still active rests on a record that has two current versions")
        self.assertEqual(gateway.effective_c02_version(model, "M3W-0417", fx.ATTEMPT_AT).status, "CONFLICT")
        decision = fx.decide(model)
        self.assertEqual(fx.outcome(decision)[0], "BLOCK")
        self.assertIn("EVIDENCE_NOT_CURRENT", decision.codes)
        self.assertEqual(fx.outcome(fx.decide(fx.Scenario().model())), ("ALLOW", []), "and the stored set is unchanged: v1 superseded, v2 current")
        stored = Command(self).run(scenario, stages=("instances", "semantics"))
        self.assertIn("LIFE008", codes(stored["semantics"]))
        self.assertIn("LIFE003", codes(stored["semantics"]))

    def test_a_packet_that_rests_on_any_version_of_a_conflicted_record_is_reported_even_if_that_version_is_not_one_of_the_two(self):
        """The conflict is a fact about the record and not about one version: a packet that cites a third version, whose own time cannot be compared exactly, rests on a record whose versions are in conflict."""
        scenario = fx.Scenario()

        def reopened(data):
            data["lifecycle"] = {"state": "current", "effective_time": data["producer_admission"]["admission_time"], "reason": "Reopened by a test."}
        scenario.edit(("C02", "M3W-0417", "v1"), reopened)
        third = scenario.copy_data(("C02", "M3W-0417", "v2"))
        third["identity_schema"]["version"] = "v3"
        third["lifecycle"] = {"state": "current", "effective_time": "2026-11-23T10:00:00.1234567Z", "reason": "Set by a test."}
        scenario.add(("C02", "M3W-0417", "v3"), third, like=("C02", "M3W-0417", "v2"))

        def cites_the_third(data):
            def walk(node):
                if isinstance(node, dict):
                    if node.get("record_id") == "M3W-0417" and node.get("version") == "v2":
                        node["version"] = "v3"
                    for value in node.values():
                        walk(value)
                elif isinstance(node, list):
                    for item in node:
                        walk(item)
            walk(data)
        scenario.edit(("C04", "PKT-0417", "v2"), cites_the_third)
        model = scenario.model()
        self.assertEqual(gateway.effective_c02_version(model, "M3W-0417", gateway.parse_time("2099-01-01T00:00:00Z")).status, "CONFLICT")
        found = {f.code for f in semantics.run_all(model)}
        self.assertIn("LIFE003", found, "the active packet rests on a version of a conflicted record")
        self.assertIn("LIFE008", found)


class AReviewBeforeThePacket(unittest.TestCase):
    def test_the_accountability_finding_and_the_canonical_function_agree_and_the_command_says_so(self):
        row = next(r for r in mx.rows("review_chronology") if r["id"] == "C01")
        model, entries = mx.review_model(row)
        self.assertIn("ROLE004", {f.code for f in semantics.check_accountability(model)})
        verdict = semantics.qualifying_review(model.get(*mx.PACKET), entries[0], model.get(*mx.APPROVAL), {mx.ACTORS["owner"]})
        self.assertFalse(verdict.qualifies, "the review does not qualify for the approval")
        scenario = fx.Scenario()
        scenario.registry_edit(lambda raw: raw["accountability"].__setitem__("review_log", [e for e in raw["accountability"]["review_log"] if e["packet"] == "PKT-0417 v1"] + entries))
        scenario.edit(mx.APPROVAL, lambda d: d["identity_principals"].__setitem__("issuance_time", fx.iso(fx.at(row["approval_us"], mx.AS_OF))))
        found = Command(self).run(scenario, stages=("instances", "semantics"))
        self.assertEqual(at_location(found["semantics"], "ROLE004"), [("c06-GRT-APPR-0417-B-v1.json", "/identity_principals/issuance_time")])

    def test_both_boundaries_are_allowed_in_every_path(self):
        for row_id in ("C02", "C04"):
            row = next(r for r in mx.rows("review_chronology") if r["id"] == row_id)
            model, entries = mx.review_model(row)
            with self.subTest(row_id):
                self.assertNotIn("ROLE004", {f.code for f in semantics.check_accountability(model)})
                self.assertTrue(semantics.qualifying_review(model.get(*mx.PACKET), entries[0], model.get(*mx.APPROVAL), {mx.ACTORS["owner"]}).qualifies)

    def test_the_commit_check_does_not_read_review_chronology(self):
        """The review is a fact about the approval, found by the accountability check. The commit check judges the attempt and does not know it."""
        row = next(r for r in mx.rows("review_chronology") if r["id"] == "C01")
        model, _ = mx.review_model(row)
        self.assertEqual(fx.outcome(fx.decide(model)), ("ALLOW", []))


class AnExactOverLimitQuantity(unittest.TestCase):
    EXACT = Fraction(19) + Fraction(1, 10 ** 17)
    BLOCK = ("BLOCK", ["CUMULATIVE_LIMIT"])

    def hold(self, effects, name="PRIOR"):
        scenario = fx.Scenario()
        fx.set_cap(scenario, "hold", "20")
        fx.add_prior_receipt(scenario, "hold", effects, name=name)
        return scenario

    def test_the_ledger_the_decision_and_the_command_agree(self):
        scenario = self.hold(["19", "1e-17"])
        model = scenario.model()
        entry = fx.ledger_entry(model, "hold")
        self.assertEqual(entry.quantity, self.EXACT)
        self.assertEqual(fx.exact_text(entry.quantity), "19.00000000000000001")
        self.assertEqual(fx.outcome(fx.decide(model, fx.HOLD_AT, fx.HOLD_PROPOSAL, fx.HOLD_GRANT)), self.BLOCK)
        found = Command(self).run(scenario, HOLD_ENTRY, self.BLOCK, stages=("instances", "gateway"))
        self.assertEqual(found["gateway"], [])

    def test_the_same_result_in_every_order_of_the_effects_and_every_way_of_writing_the_numbers(self):
        spellings = [("1e-17", "1e-17"), ("1e-17", "1E-17"), ("1e-17", "0.00000000000000001"), ("1e-17", "1.0e-17"), ("1e-17", "1e-017")]
        for effects in (["19", "1e-17"], ["1e-17", "19"]):
            for old, new in spellings:
                with self.subTest(effects=effects, spelling=new):
                    scenario = self.hold(effects)
                    found = Command(self).run(scenario, HOLD_ENTRY, self.BLOCK, rewrite={("C07", "RCP-PRIOR", "v1"): lambda text, a=old, b=new: text.replace(a, b)}, stages=("instances", "gateway"))
                    self.assertEqual(found["gateway"], [])

    def test_the_whole_number_may_be_written_as_a_decimal_too(self):
        scenario = self.hold(["19", "1e-17"])
        rewritten = {("C07", "RCP-PRIOR", "v1"): lambda text: text.replace('"quantity": 19,', '"quantity": 19.0,')}
        self.assertEqual(Command(self).run(scenario, HOLD_ENTRY, self.BLOCK, rewrite=rewritten, stages=("instances", "gateway"))["gateway"], [])

    def test_exactly_at_the_limit_is_allowed_in_every_path(self):
        scenario = self.hold(["18.5", "0.5"])
        model = scenario.model()
        self.assertEqual(fx.ledger_entry(model, "hold").quantity, 19)
        self.assertEqual(fx.outcome(fx.decide(model, fx.HOLD_AT, fx.HOLD_PROPOSAL, fx.HOLD_GRANT)), ("ALLOW", []))
        found = Command(self).run(scenario, HOLD_ENTRY, ("ALLOW", []), stages=("instances", "gateway"))
        self.assertEqual(found["gateway"], [])

    def test_the_command_does_not_agree_with_a_wrong_expectation(self):
        found = Command(self).run(self.hold(["19", "1e-17"]), HOLD_ENTRY, ("ALLOW", []), stages=("instances", "gateway"))
        self.assertEqual(codes(found["gateway"]), ["GW001"])

    def test_a_quantity_the_strict_reader_refuses_is_refused_by_the_command_and_never_reaches_the_ledger(self):
        scenario = self.hold(["19", "1e-17"])
        rewritten = {("C07", "RCP-PRIOR", "v1"): lambda text: text.replace('"quantity": 19,', '"quantity": 9007199254740993,')}
        folder = fx.scratch_folder("oracle")
        self.addCleanup(shutil.rmtree, folder, True)
        root = scenario.write(folder / "set", rewrite=rewritten)
        done = subprocess.run([sys.executable, COMMAND, "--examples", str(root), "--json", "--only", "instances"], capture_output=True, text=True, encoding="utf-8")
        result = json.loads(done.stdout)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("ID000", {f["code"] for f in result["findings"]} | {f["code"] for stage in result["stages"] for f in stage["findings"]})


class AnAgeAndItsLimit(unittest.TestCase):
    """The commit check (the policy of a record), a precondition on fresh evidence and the validator's check of a stale label judge one age against one limit, and they say what the exact comparison says: at the
    boundary and one microsecond either side of it, whatever the limit is (a double cannot tell some of these limits from the age that is a hair over or under them)."""

    GRID = (("24", 86400000000), ("0.1", 360000000), ("1.25e-8", 45), ("2.7777777777777777e-10", 1), ("0.3333333333333333", 1200000000), ("8760", 31536000000000))

    def test_the_three_places_agree_with_the_exact_comparison_around_every_boundary(self):
        for limit, boundary in self.GRID:
            for delta in (-1, 0, 1):
                age = boundary + delta
                if age < 0:
                    continue
                with self.subTest(limit=limit, age_us=age):
                    stale = oracle.stale(limit, age)
                    policy = mx.run_freshness({"via": "policy", "limit": limit, "age_us": age})
                    rule = mx.run_freshness({"via": "rule", "limit": limit, "age_us": age})
                    label = mx.run_freshness({"via": "label", "limit": limit, "age_us": age})
                    self.assertEqual((policy["decision"], policy["codes"]), ("BLOCK", ["EVIDENCE_STALE"]) if stale else ("ALLOW", []))
                    self.assertEqual((rule["decision"], rule["codes"]), ("BLOCK", ["PRECONDITION_FAILED"]) if stale else ("ALLOW", []))
                    self.assertEqual(label["codes"], [] if stale else ["MISS003"], "a label of stale is justified exactly when the record is older than the limit")

    def test_the_command_says_the_same_for_the_commit_check_and_for_the_stale_label(self):
        for limit, age, expected in (("24", 86400000000, ("ALLOW", [])), ("24", 86400000001, ("BLOCK", ["EVIDENCE_STALE"])), ("2.7777777777777777e-10", 1, ("BLOCK", ["EVIDENCE_STALE"])), ("1.25e-8", 45, ("ALLOW", []))):
            with self.subTest(via="policy", limit=limit, age_us=age):
                found = Command(self).run(fx.freshness_scenario(limit, age, "policy"), RELEASE_ENTRY, expected, stages=("instances", "gateway"))
                self.assertEqual(found["gateway"], [], "the command's replay gives the decision of the commit check")
        for limit, age, expected in (("0.1", 360000000, ("ALLOW", [])), ("0.1", 360000001, ("BLOCK", ["PRECONDITION_FAILED"])), ("1.25e-8", 45, ("ALLOW", []))):
            with self.subTest(via="rule", limit=limit, age_us=age):
                found = Command(self).run(fx.freshness_scenario(limit, age, "rule"), RELEASE_ENTRY, expected, stages=("instances", "gateway"))
                self.assertEqual(found["gateway"], [])
        for limit, age, unjustified in (("0.1", 360000000, True), ("0.1", 360000001, False), ("2.7777777777777777e-10", 1, False), ("1.25e-8", 45, True)):
            with self.subTest(via="label", limit=limit, age_us=age):
                found = Command(self).run(fx.freshness_scenario(limit, age, "label"), stages=("instances", "semantics"))
                self.assertEqual("MISS003" in codes(found["semantics"]), unjustified)

    def test_the_command_does_not_agree_with_a_wrong_expectation(self):
        found = Command(self).run(fx.freshness_scenario("2.7777777777777777e-10", 1, "policy"), RELEASE_ENTRY, ("ALLOW", []), stages=("instances", "gateway"))
        self.assertEqual(codes(found["gateway"]), ["GW001"], "the replay really evaluates: the record is older than its limit, and an expectation of ALLOW is refused")


class AnInstantThatTheUtcCalendarCannotHold(unittest.TestCase):
    """A time that the schema accepts and that no UTC date can hold (the last day of year 9999 moved past its end by an offset, the first day of year 1 moved before its start) is an instant like any other: nothing
    raises, in the validator, the commit check or the command, and a finding names the instant as it was written."""

    TIMES = ("9999-12-31T23:59:59-23:59", "0001-01-01T00:00:00+23:59")

    def conflict(self, text):
        scenario = fx.Scenario()
        for version in ("v1", "v2"):
            fx.node(scenario, "ANC-X", version, kind="leaf", admitted_text=text, ingested_text=text, effective_text=text)
        return scenario

    def test_every_path_answers_and_the_finding_names_the_instant_as_it_was_written(self):
        for text in self.TIMES:
            with self.subTest(text):
                scenario = self.conflict(text)
                model = scenario.model()
                found = [f for f in semantics.run_all(model) if f.code == "LIFE008"]
                self.assertEqual(len(found), 2, "both versions are in force together at that instant")
                self.assertTrue(all(text in f.message for f in found), [f.message for f in found])
                self.assertEqual(fx.outcome(fx.decide(model)), ("ALLOW", []), "nothing that is cited rests on the record")
                gateway.ledger_from_receipts(model, fx.ATTEMPT_AT)
                result = Command(self).run(scenario, stages=("instances", "semantics"))
                self.assertIn("LIFE008", codes(result["semantics"]))


class TheMatricesThroughThePublicCommand(unittest.TestCase):
    """Rows of the matrices, written to files and judged by the command: the semantic stage says what `run_all` says, and the gateway replay says what the commit check says."""

    ANCESTRY = ("A03", "A15", "A25", "A26", "A09", "A11", "A30", "A31", "A34")
    VERSIONS = ("D03", "D08", "D13", "D14", "D16", "D19", "D20", "D21", "D24")

    def test_ancestry_rows(self):
        for row in (r for r in mx.rows("ancestry") if r["id"] in self.ANCESTRY):
            with self.subTest(row["id"]):
                model = mx.ancestry_model(row)
                expected = (row["expect"]["gateway"][0], row["expect"]["gateway"][1])
                decision = fx.decide(model)
                self.assertEqual(fx.outcome(decision), expected, "the commit check says what the row says")
                found = Command(self).run(self.scenario_of(model), RELEASE_ENTRY, fx.ordered(decision))
                self.assertEqual(found["gateway"], [], "the command's replay says the same, with the codes in the order of the reasons")
                self.assertEqual(codes(found["semantics"]), row["expect"]["validator"])

    def test_version_rows(self):
        for row in (r for r in mx.rows("effective_version") if r["id"] in self.VERSIONS):
            with self.subTest(row["id"]):
                model = mx.version_model(row)
                expected = row["expect"]["gateway"]
                decision = fx.decide(model)
                self.assertEqual(fx.outcome(decision), (expected[0], expected[1]), "the commit check says what the row says")
                found = Command(self).run(self.scenario_of(model), RELEASE_ENTRY, fx.ordered(decision))
                self.assertEqual(found["gateway"], [], "the command's replay says the same, with the codes in the order of the reasons")
                self.assertEqual(codes(found["semantics"]), row["expect"]["validator"])

    @staticmethod
    def scenario_of(model):
        scenario = fx.Scenario()
        scenario.instances = dict(model.instances)
        scenario.registry = model.registry
        return scenario


class TheRealPipelineOnWhatTheSemanticChecksCannotReach(unittest.TestCase):
    """A state that the semantic checks cannot be handed is stopped by an earlier stage of the real command, with a finding that says why. The row says which, and the command must say it."""

    def stopped(self, scenario, stages=("instances", "semantics")):
        found = Command(self).run(scenario, stages=stages)
        return {(stage, f["code"], f["location"]) for stage, findings in found.items() for f in findings}, found

    def test_a_parent_list_that_is_damaged_is_refused_by_the_schema_stage_and_the_semantic_stage_is_not_run(self):
        for row in (r for r in mx.rows("ancestry") if "pipeline" in r):
            with self.subTest(row["id"]):
                scenario = TheMatricesThroughThePublicCommand.scenario_of(mx.ancestry_model(row))
                seen, found = self.stopped(scenario)
                pipeline = row["pipeline"]
                self.assertIn((pipeline["stage"], pipeline["code"], pipeline["location"]), seen)
                self.assertEqual(found["semantics"], [], "the semantic stage did not read the record")
                self.assertEqual((found.status["instances"], found.status["semantics"]), ("FAIL", "NOT ASSESSED"))

    def test_a_review_time_of_the_registry_that_cannot_be_read_is_refused_when_the_registry_is_read(self):
        for row_id in ("C08", "C20"):
            row = next(r for r in mx.rows("review_chronology") if r["id"] == row_id)
            with self.subTest(row_id):
                model, _ = mx.review_model(row)
                seen, found = self.stopped(TheMatricesThroughThePublicCommand.scenario_of(model))
                self.assertIn((row["pipeline"]["stage"], row["pipeline"]["code"]), {(s, c) for s, c, _ in seen})
                self.assertEqual(found["semantics"], [])
                self.assertEqual(found.status["instances"], "INPUT ERROR")

    def test_the_time_of_the_issuance_of_an_approval_that_cannot_be_read_is_an_accountability_finding(self):
        row = next(r for r in mx.rows("review_chronology") if r["id"] == "C19")
        model, _ = mx.review_model(row)
        seen, found = self.stopped(TheMatricesThroughThePublicCommand.scenario_of(model))
        self.assertIn((row["pipeline"]["stage"], row["pipeline"]["code"], row["pipeline"]["location"]), seen)
        self.assertEqual(found.status["semantics"], "FAIL")

    def test_the_as_of_time_of_a_packet_that_cannot_be_read_stops_the_packets_check_and_the_accountability_check_still_says_the_review_does_not_qualify(self):
        row = next(r for r in mx.rows("review_chronology") if r["id"] == "C21")
        model, _ = mx.review_model(row)
        seen, found = self.stopped(TheMatricesThroughThePublicCommand.scenario_of(model))
        self.assertIn((row["pipeline"]["stage"], row["pipeline"]["code"]), {(s, c) for s, c, _ in seen})
        self.assertIn(("semantics", "ROLE004", "/identity_principals/issuance_time"), seen, "nothing shows that the review came after the as-of time")
        self.assertEqual(found.status["semantics"], "INPUT ERROR")


if __name__ == "__main__":
    unittest.main()
