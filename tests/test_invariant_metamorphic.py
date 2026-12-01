"""Metamorphic and property tests of the four invariants, over deterministic generated states.

Each family generates states from a recorded seed (SEEDS, below: the seed and the index of the case are in every failure, and rebuild it exactly). Two kinds of property are held:

* the answer of every component is the answer of the oracle (invariant_oracles.py, written from the contracts), at every generated state; and
* the answer does not change when the state is transformed in a way that changes none of the semantics: the parents, the records, the review log or the effects in another order, a time written with
  another offset, a number written another way, the same files written with other JSON formatting.

A failing transformation is a release blocker: the outcome must stay the same unless the transformed state means something else.
"""
import json
import random
import shutil
import unittest
from decimal import Decimal
from pathlib import Path

import support  # noqa: F401  (puts scripts/ on the path)

import invariant_fixtures as fx
import invariant_generators as gen
import invariant_matrix as mx
import invariant_oracles as oracle
from eahs import gateway, semantics
from eahs.model import load_model, loads_strict

#: The recorded seeds. A change to a seed or to a count changes the states that were tried, and is a change to the evidence: they are fixed for v1.0.11.
SEEDS = {"ancestry": 20261130, "versions": 20261131, "review": 20261132, "quantity": 20261133, "boundary": 20261134, "serialization": 20261135, "receipts": 20261136, "age": 20261137}
COUNT = {"ancestry": 90, "versions": 90, "review": 90, "quantity": 160, "boundary": 60, "serialization": 12, "receipts": 120, "age": 120}
FLOW = {
    "hold": {"unit": "holds", "nominal": oracle.Fraction(1), "attempt": "2026-11-23T10:03:00Z", "observed": "2026-11-23T10:02:30Z", "verified": "2026-11-23T10:02:45Z"},
    "release": {"unit": "EUR", "nominal": oracle.Fraction(18400), "attempt": "2026-11-23T16:00:05Z", "observed": "2026-11-23T15:35:00Z", "verified": "2026-11-23T15:40:00Z"},
}


def rows(family, make):
    r = random.Random(SEEDS[family])
    return [make(r, index) for index in range(COUNT[family])]


def label(family, row):
    return "seed %d, %s: %s" % (SEEDS[family], row["id"], json.dumps(row, sort_keys=True))


def shown(entry):
    """The exact text of the quantity of a ledger entry, or None when the ledger holds none."""
    return None if entry is None else fx.exact_text(entry.quantity)


# ---------------------------------------------------------------------- A. ancestry
class AncestryProperties(unittest.TestCase):
    def outcome(self, row):
        out = mx.run_ancestry(row)
        return (out["gateway"][0], tuple(out["gateway"][1]), out["eligible"], tuple(out.get("validator", ())))

    def test_every_generated_state_is_decided_as_the_contract_says(self):
        for row in rows("ancestry", gen.ancestry_row):
            with self.subTest(row["id"]):
                verdict = oracle.ancestry_verdict(mx.oracle_nodes(row))
                found = mx.run_ancestry(row)
                self.assertEqual(found["gateway"], list(verdict), label("ancestry", row))
                self.assertEqual(found["eligible"], verdict[0] == "ALLOW", label("ancestry", row))
                if "validator" in found and row["nodes"]["R"].get("admitted_us", mx.DEFAULT_ADMITTED) <= 0:
                    self.assertEqual("REF001" in found["validator"], "EVIDENCE_UNRESOLVED" in verdict[1], "the validator and the commit check agree about an unresolved parent: " + label("ancestry", row))

    def test_the_order_of_the_parents_and_of_the_records_changes_nothing(self):
        for row in rows("ancestry", gen.ancestry_row):
            base = self.outcome(row)
            for transform in ({"reverse_parents": True}, {"reverse_model": True}, {"reverse_parents": True, "reverse_model": True}):
                with self.subTest(row["id"], transform=transform):
                    self.assertEqual(self.outcome(dict(row, transform=transform)), base, label("ancestry", row))

    def test_one_microsecond_either_side_of_the_attempt_moves_the_answer_only_where_the_contract_says(self):
        """An admission one microsecond after the attempt blocks, at the attempt it does not; a withdrawal at the attempt blocks, one microsecond after it does not."""
        for admitted, blocked in ((-1, False), (0, False), (1, True)):
            with self.subTest(admitted=admitted):
                row = {"id": "E", "case": "edge", "nodes": {"R": {"parents": ["P1"]}, "P1": {"admitted_us": admitted}}}
                self.assertEqual(mx.run_ancestry(row)["gateway"][0] == "BLOCK", blocked)
        for effective, blocked in ((-1, True), (0, True), (1, False)):
            with self.subTest(withdrawn=effective):
                row = {"id": "E", "case": "edge", "nodes": {"R": {"parents": ["P1"]}, "P1": {"state": "withdrawn", "effective_us": effective}}}
                self.assertEqual(mx.run_ancestry(row)["gateway"][0] == "BLOCK", blocked)


# ---------------------------------------------------------------------- D. versions
class VersionProperties(unittest.TestCase):
    def facts(self, row, instants):
        model = mx.version_model(row)
        return ([mx.query(model, t) for t in instants], fx.outcome(fx.decide(model)), "LIFE008" in {f.code for f in semantics.check_lifecycle(model)})

    def test_every_generated_state_is_decided_as_the_contract_says(self):
        for row in rows("versions", gen.version_row):
            with self.subTest(row["id"]):
                versions, instants = mx.oracle_versions(row), gen.query_instants(row)
                queries, decision, conflict = self.facts(row, instants)
                expected_queries = []
                for t in instants:
                    status, named, unreadable = oracle.effective_version(versions, t)
                    expected_queries.append({"status": status, "versions": named, "unreadable": unreadable})
                self.assertEqual(queries, expected_queries, label("versions", row))
                self.assertEqual(list(decision), list(oracle.attempt_verdict(versions, row["cited"], mx.DEFAULT_ADMITTED)), label("versions", row))
                self.assertEqual(conflict, bool(oracle.conflict_versions(versions)), label("versions", row))

    def test_the_order_of_the_records_changes_nothing(self):
        for row in rows("versions", gen.version_row):
            instants = gen.query_instants(row)
            with self.subTest(row["id"]):
                self.assertEqual(self.facts(dict(row, transform={"reverse_model": True}), instants), self.facts(row, instants), label("versions", row))

    def test_a_state_with_two_versions_in_force_is_a_conflict_at_every_instant_from_the_boundary_on(self):
        for name_pair in (("v1", "v2"), ("v2", "v10"), ("v1", "v01"), ("v3", "latest")):
            for boundary in (-US, 0, US, HOUR):
                row = {"id": "E", "case": "edge", "versions": [{"v": name_pair[0]}, {"v": name_pair[1], "admitted_us": boundary}], "cited": name_pair[0], "queries": []}
                model = mx.version_model(row)
                with self.subTest(pair=name_pair, boundary=boundary):
                    for t, status in ((boundary - 1, "ONE"), (boundary, "CONFLICT"), (boundary + 1, "CONFLICT")):
                        self.assertEqual(mx.query(model, t)["status"], status)


US, HOUR = gen.US, gen.HOUR


# ---------------------------------------------------------------------- C. review
class ReviewProperties(unittest.TestCase):
    def facts(self, row):
        found = mx.run_review(row)
        return found["role"], found["entries"]

    def test_every_generated_state_is_decided_as_the_contract_says(self):
        for row in rows("review", gen.review_row):
            with self.subTest(row["id"]):
                verdicts = mx.oracle_review(row)
                role, entries = self.facts(row)
                self.assertEqual(entries, verdicts, label("review", row))
                self.assertEqual(role, ["ROLE004"] if not any(verdicts) else [], label("review", row))

    def test_the_order_of_the_rows_changes_nothing_but_their_place_in_the_list(self):
        for row in rows("review", gen.review_row):
            with self.subTest(row["id"]):
                role, entries = self.facts(row)
                role_back, entries_back = self.facts(dict(row, transform={"reverse_log": True}))
                self.assertEqual(role_back, role, label("review", row))
                self.assertEqual(entries_back, list(reversed(entries)), label("review", row))

    def test_the_same_instants_written_with_other_offsets_decide_the_same(self):
        for row in rows("review", gen.review_row):
            plain = dict(row, approval_spelling="Z", log=[dict(item, spelling="Z") if "spelling" in item else item for item in row["log"]])
            with self.subTest(row["id"]):
                self.assertEqual(self.facts(plain), self.facts(row), label("review", row))

    def test_one_microsecond_either_side_of_each_boundary(self):
        for review, expected in ((-1, False), (0, True), (1, True), (3600000000 - 1, True), (3600000000, True), (3600000001, False)):
            with self.subTest(review=review):
                row = {"id": "E", "case": "edge", "log": [{"at_us": review}], "approval_us": 3600000000}
                self.assertEqual(self.facts(row)[1], [expected])
                self.assertEqual(self.facts(row)[0], [] if expected else ["ROLE004"])


# ---------------------------------------------------------------------- B. quantity
def reordered(row, seed):
    """The row with the list of effects of each version of its earlier receipt put in another order, each version on its own: an effect that has an id keeps it whatever its place in the list."""
    r = random.Random(seed)
    prior = dict(row["prior"], effects=r.sample(row["prior"]["effects"], len(row["prior"]["effects"])))
    if "later_versions" in row["prior"]:
        prior["later_versions"] = [dict(version, effects=r.sample(version["effects"], len(version["effects"]))) for version in row["prior"]["later_versions"]]
    return dict(row, prior=prior)


def respelled(text):
    """The same number written another way the strict reader accepts, or the text itself when no other spelling is accepted."""
    if text.startswith("int:"):
        return text
    value = Decimal(text)
    for candidate in (format(value, "f") + (".0" if "." not in format(value, "f") else ""), format(value, "E"), format(value, "e"), "%s0" % format(value, "f") if "." in format(value, "f") else format(value, "f")):
        try:
            if Decimal(str(loads_strict(candidate))) == value and candidate != text:
                return candidate
        except ValueError:
            continue
    return text


def respelled_effect(item):
    if isinstance(item, str):
        return respelled(item)
    if isinstance(item, dict):
        return dict(item, q=respelled(item["q"]))
    return [respelled(item[0]), item[1]]


def respelled_row(row):
    """The row with every number of the effects of its earlier receipt, in every version, written another way."""
    prior = dict(row["prior"], effects=[respelled_effect(e) for e in row["prior"]["effects"]])
    if "later_versions" in row["prior"]:
        prior["later_versions"] = [dict(version, effects=[respelled_effect(e) for e in version["effects"]]) for version in row["prior"]["later_versions"]]
    return dict(row, prior=prior)


def quantity_rows():
    """The generated states of invariant B as (family, row): the earlier attempts of every kind, the versions of one receipt, and the states at the boundary of a limit."""
    return ([("quantity", row) for row in rows("quantity", gen.quantity_row)] + [("receipts", row) for row in rows("receipts", gen.receipt_row)] + [("boundary", row) for row in rows("boundary", gen.exact_cap_row)])


class QuantityProperties(unittest.TestCase):
    def answer(self, row):
        found = mx.run_quantity(row)
        return (found["decision"], tuple(found["codes"]), found["entry"], found["state"])

    def expected(self, row):
        decision, codes, entry, state = oracle.quantity_verdict(row, FLOW[row["flow"]])
        return (decision, tuple(codes), None if entry is None else oracle.decimal_text(entry), state)

    def test_every_generated_state_is_decided_as_the_contract_says(self):
        for family, row in quantity_rows():
            with self.subTest(family, row=row["id"]):
                self.assertEqual(self.answer(row), self.expected(row), label(family, row))

    def test_the_boundary_is_between_the_limit_and_the_smallest_exact_amount_above_it(self):
        for row in rows("boundary", gen.exact_cap_row):
            with self.subTest(row["id"]):
                above = "1e-17" in row["prior"]["effects"]
                answer = self.answer(row)
                self.assertEqual(answer, self.expected(row), label("boundary", row))
                self.assertEqual(answer[0], "BLOCK" if above else "ALLOW", "the limit is reached exactly, or exceeded by 1e-17: " + label("boundary", row))

    def test_the_order_of_the_effects_changes_nothing(self):
        for family, row in quantity_rows():
            with self.subTest(family, row=row["id"]):
                self.assertEqual(self.answer(dict(row, transform={"reverse_effects": True})), self.answer(row), label(family, row))
                self.assertEqual(self.answer(reordered(row, len(row["id"]) + int(row["id"][1:]))), self.answer(row), label(family, row))

    def test_a_number_written_another_way_changes_nothing(self):
        changed = 0
        for family, row in quantity_rows():
            other = respelled_row(row)
            changed += other["prior"] != row["prior"]
            with self.subTest(family, row=row["id"]):
                self.assertEqual(self.answer(other), self.answer(row), label(family, row))
        self.assertGreater(changed, 40, "the transformation really rewrote the numbers")

    def test_a_decision_never_depends_on_a_binary_floating_point_sum(self):
        """The decision is made on exact numbers: where a double would have rounded the sum onto the limit, the exact sum above it still blocks."""
        for effects in (["19", "1e-17"], ["1e-17", "19"], ["0.1", "0.2", "18.7", "1e-17"], ["9.5", "9.5", "1e-17"]):
            with self.subTest(effects=effects):
                row = {"id": "E", "case": "edge", "flow": "hold", "cap": "20", "prior": {"effects": effects}}
                self.assertEqual(self.answer(row)[:2], ("BLOCK", ("CUMULATIVE_LIMIT",)))


class AgeProperties(unittest.TestCase):
    """The age of a record against its limit (the extension of invariant B to a limit in hours): the answer of every place that judges an age is the exact comparison, at the boundary of the limit and a few
    microseconds either side of it, and it does not change when the limit is written another way."""

    def answer(self, row):
        found = mx.run_quantity(row)
        return (found.get("decision"), tuple(found["codes"]))

    def expected(self, row):
        verdict = oracle.freshness_verdict(row)
        return (None, tuple(verdict)) if row["via"] == "label" else (verdict[0], tuple(verdict[1]))

    def test_every_generated_state_is_decided_as_the_contract_says(self):
        generated = rows("age", gen.freshness_row)
        self.assertEqual({row["via"] for row in generated}, {"policy", "rule", "label"}, "every place that judges an age is tried")
        self.assertTrue({True, False} <= {oracle.stale(row["limit"], row["age_us"]) for row in generated}, "and both sides of the boundary")
        for row in generated:
            with self.subTest(row["id"]):
                self.assertEqual(self.answer(row), self.expected(row), label("age", row))

    def test_the_limit_written_another_way_changes_nothing(self):
        rewritten = 0
        for row in rows("age", gen.freshness_row):
            for spelling in gen.spelled(row["limit"]):
                rewritten += spelling != row["limit"]
                with self.subTest(row["id"], spelling=spelling):
                    self.assertEqual(self.answer(dict(row, transform={"limit": spelling})), self.answer(row), label("age", row))
        self.assertGreater(rewritten, 100, "the transformation really rewrote the limits")

    def test_the_three_places_say_the_same_about_one_age_and_one_limit(self):
        pairs = sorted({(row["limit"], row["age_us"]) for row in rows("age", gen.freshness_row)})
        for limit, age in pairs:
            with self.subTest(limit=limit, age_us=age):
                places = {via: self.answer({"flow": "freshness", "via": via, "limit": limit, "age_us": age}) for via in ("policy", "rule", "label")}
                stale = {places["policy"][0] == "BLOCK", places["rule"][0] == "BLOCK", "MISS003" not in places["label"][1]}
                self.assertEqual(len(stale), 1, "the places disagree: %s" % places)


# ---------------------------------------------------------------------- serialization
def reserialize(folder, style):
    """Rewrite every JSON file of the folder in another formatting that means the same: compact, or with sorted keys and escaped characters."""
    for path in Path(folder).rglob("*.json"):
        text = path.read_text(encoding="utf-8")
        data = loads_strict(text)
        if style == "compact":
            path.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
        else:
            path.write_text(json.dumps(data, indent=4, sort_keys=True, ensure_ascii=True), encoding="utf-8")


class SerializationProperties(unittest.TestCase):
    """The state is written as files, read back by the strict reader and decided: the answer is the one of the state in memory."""

    def reload(self, scenario, style, order=None):
        folder = fx.scratch_folder("serial")
        self.addCleanup(shutil.rmtree, folder, True)
        scenario.write(folder / "set", order=order)
        reserialize(folder / "set", style)
        model, problems = load_model(folder / "set")
        self.assertEqual([p.code for p in problems], [], "the rewritten files are read without a problem")
        return model

    def test_ancestry_and_versions_survive_another_formatting_and_another_file_order(self):
        r = random.Random(SEEDS["serialization"])
        for index in range(COUNT["serialization"]):
            row = gen.ancestry_row(r, index) if index % 2 == 0 else gen.version_row(r, index)
            model = mx.ancestry_model(row) if "nodes" in row else mx.version_model(row)
            scenario = fx.Scenario()
            scenario.instances = dict(model.instances)
            scenario.registry = model.registry
            direct = fx.outcome(fx.decide(model))
            for style in ("compact", "sorted"):
                for order in (None, "reversed"):
                    with self.subTest(row["id"], style=style, order=order):
                        self.assertEqual(fx.outcome(fx.decide(self.reload(scenario, style, order))), direct, label("serialization", row))

    def test_quantities_survive_another_formatting_and_the_strict_reader(self):
        r = random.Random(SEEDS["serialization"] + 1)
        for index in range(COUNT["serialization"]):
            row = gen.quantity_row(r, index)
            if row["cap"].startswith("int:"):
                continue
            model = mx.quantity_model(row)
            scenario = fx.Scenario()
            scenario.instances = dict(model.instances)
            scenario.registry = model.registry
            spec = fx.FLOWS[row["flow"]]
            direct = fx.outcome(fx.decide(model, spec["at"], spec["proposal"], spec["grant"]))
            entry = fx.ledger_entry(model, row["flow"])
            for style in ("compact", "sorted"):
                with self.subTest(row["id"], style=style):
                    again = self.reload(scenario, style)
                    self.assertEqual(fx.outcome(fx.decide(again, spec["at"], spec["proposal"], spec["grant"])), direct, label("serialization", row))
                    self.assertEqual(shown(entry), shown(fx.ledger_entry(again, row["flow"])), label("serialization", row))


if __name__ == "__main__":
    unittest.main()
