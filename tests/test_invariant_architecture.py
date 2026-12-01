"""One implementation of each invariant, and every consumer using it.

v1.0.10 decided each of these rules more than once (the commit check, the validator and the ledger each had a version of its own), and a fix that closed one path left its neighbor open. These tests hold the
structure that prevents that: the rule is decided in one function, each consumer asks that function, and nothing else in the code base decides it again.

The canonical functions are `gateway.resolve_declared_ancestry`, `gateway.exact_quantity`, `gateway.effective_c02_version` and `semantics.qualifying_review`. Two kinds of test are used. A spy wraps a
canonical function, in every module that holds it, however the module imported it, and shows that a consumer calls it. A stub replaces the canonical function by one that gives a fixed answer and shows
that the consumer's verdict follows that answer and nothing else: if a consumer kept a rule of its own, the stub would not change what it says. Source tests (on the syntax tree) list the few places that
may touch the raw data.
"""
import ast
import contextlib
import copy
import itertools
import json
import os
import re
import subprocess
import sys
import unittest
from datetime import timedelta
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from unittest import mock

import support  # noqa: F401  (puts scripts/ on the path)

import invariant_fixtures as fx
import invariant_matrix as mx
from eahs import gateway, model as model_module, semantics

SCRIPTS = Path(support.REPO) / "scripts" / "eahs"


def source_functions(path):
    """{function name: syntax tree} for every function (and method) of a module, by its bare name; a name that is defined twice keeps the last."""
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    return {node.name: node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}


def calls_in(node):
    """The names of the functions that the syntax tree calls (a call of a method or a function in a module counts under its last name)."""
    names = []
    for item in ast.walk(node):
        if isinstance(item, ast.Call):
            target = item.func
            names.append(target.id if isinstance(target, ast.Name) else target.attr if isinstance(target, ast.Attribute) else "")
    return names


def strings_in(node):
    """The string literals inside a function, without its docstring."""
    skip = None
    body = getattr(node, "body", [])
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
        skip = body[0].value
    return [item.value for item in ast.walk(node) if isinstance(item, ast.Constant) and isinstance(item.value, str) and item is not skip]


@contextlib.contextmanager
def replacing(name, home, replacement):
    """The canonical function `name` of module `home` replaced by `replacement`, in every module of the package that holds it, whatever name the module gave it."""
    real = getattr(home, name)
    with contextlib.ExitStack() as stack:
        for module in list(sys.modules.values()):
            if not getattr(module, "__name__", "").startswith("eahs"):
                continue
            for attribute, value in list(vars(module).items()):
                if value is real:
                    stack.enter_context(mock.patch.object(module, attribute, replacement))
        yield


@contextlib.contextmanager
def spying_on(name, home):
    """A spy on the canonical function: it calls through and records the calls."""
    spy = mock.Mock(wraps=getattr(home, name))
    with replacing(name, home, spy):
        yield spy


def two_current():
    scenario = fx.release_scenario()
    fx.node(scenario, "ANC-P1", "v1", kind="leaf")
    fx.node(scenario, "ANC-P1", "v2", kind="leaf", admitted=fx.at(-3600 * 10 ** 6))
    fx.node(scenario, fx.MATCH_ID, "v1", parents=[("ANC-P1", "v1")])
    return scenario.model()


def derived_model(present=True):
    scenario = fx.release_scenario()
    if present:
        fx.node(scenario, "ANC-P1", "v1", kind="leaf")
    fx.node(scenario, fx.MATCH_ID, "v1", parents=[("ANC-P1", "v1")])
    return scenario.model()


class Ancestry(unittest.TestCase):
    def test_the_canonical_resolver_returns_what_resolved_and_what_did_not(self):
        scenario = fx.release_scenario()
        fx.node(scenario, "ANC-P1", "v1", kind="leaf")
        fx.node(scenario, fx.MATCH_ID, "v1", parents=[("ANC-P1", "v1"), ("ANC-GONE", "v1")])
        model = scenario.model()
        record = model.get("C02", fx.MATCH_ID, "v1")
        found = gateway.resolve_declared_ancestry(model, record)
        self.assertEqual([r.key for r in found.resolved], [("C02", "ANC-P1", "v1")])
        self.assertEqual([(u.record_id, u.version, u.path, u.child) for u in found.unresolved], [("ANC-GONE", "v1", "/lineage/parent_references/1", record.key)])

    def test_a_resolved_parent_is_found_once_at_any_depth_and_never_lost(self):
        scenario = fx.release_scenario()
        fx.node(scenario, "ANC-P3", "v1", kind="leaf")
        fx.node(scenario, "ANC-P2", "v1", parents=[("ANC-P3", "v1")])
        fx.node(scenario, "ANC-P1", "v1", parents=[("ANC-P2", "v1"), ("ANC-P3", "v1")])
        fx.node(scenario, fx.MATCH_ID, "v1", parents=[("ANC-P1", "v1")])
        model = scenario.model()
        found = gateway.resolve_declared_ancestry(model, model.get("C02", fx.MATCH_ID, "v1"))
        self.assertEqual([r.id for r in found.resolved], ["ANC-P1", "ANC-P2", "ANC-P3"], "nearest first, once each")
        self.assertEqual(found.unresolved, [])

    def test_a_declaration_that_cannot_be_read_is_unresolved_and_never_dropped(self):
        for damage in ("not_a_list", "absent"):
            with self.subTest(damage):
                model = mx.ancestry_model({"nodes": {"R": {"damage": damage}}})
                found = gateway.resolve_declared_ancestry(model, model.get("C02", fx.MATCH_ID, "v1"))
                self.assertEqual([u.path for u in found.unresolved], ["/lineage/parent_references"] if damage == "not_a_list" else ["/lineage"])

    def test_each_declaration_that_cannot_be_read_is_an_unresolved_entry_of_its_own_and_the_parents_that_can_be_read_stay(self):
        row = next(r for r in mx.rows("ancestry") if r["id"] == "A36")
        model = mx.ancestry_model(row)
        found = gateway.resolve_declared_ancestry(model, model.get("C02", fx.MATCH_ID, "v1"))
        self.assertEqual([r.id for r in found.resolved], ["ANC-P1"])
        self.assertEqual([(u.path, u.record_id, u.version) for u in found.unresolved], [("/lineage/parent_references/1", 5, "v1"), ("/lineage/parent_references/2", 6, "v1")])
        reasons = [r.message for r in fx.decide(model).reasons if r.code == "EVIDENCE_UNRESOLVED"]
        self.assertEqual(len(reasons), 2, "one reason for each declaration: " + str(reasons))
        self.assertTrue(any("/lineage/parent_references/1" in m for m in reasons) and any("/lineage/parent_references/2" in m for m in reasons), reasons)

    def test_an_empty_list_of_extra_declarations_adds_none(self):
        row = next(r for r in mx.rows("ancestry") if r["id"] == "A35")
        model = mx.ancestry_model(row)
        found = gateway.resolve_declared_ancestry(model, model.get("C02", fx.MATCH_ID, "v1"))
        self.assertEqual((found.resolved, found.unresolved), ([], []))

    def test_each_declaration_that_does_not_resolve_is_named_as_it_is_declared_and_where(self):
        """The reason says what is wrong with the declaration (a parent that does not exist, an identity that is not two texts, a list that is missing or is not a list) and where it is written, so that it can be corrected there."""
        for row, text in (
                ({"nodes": {"R": {"parents": ["P1"]}}}, "is derived from an input that does not exist: ANC-P1 v1 (declared by M3W-ANC v1 at /lineage/parent_references/0)"),
                ({"nodes": {"R": {"extra_raw": [{"record_id": 5, "version": "v1"}]}}}, "is derived from an input that cannot be read as a record identity, a record id and a version that are both text (declared by M3W-ANC v1 at /lineage/parent_references/0)"),
                ({"nodes": {"R": {"damage": "not_a_list"}}}, "the list of parents of M3W-ANC v1 is missing or is not a list (at /lineage/parent_references)"),
                ({"nodes": {"R": {"damage": "absent"}}}, "the list of parents of M3W-ANC v1 is missing or is not a list (at /lineage)")):
            with self.subTest(text[:60]):
                model = mx.ancestry_model(row)
                reasons = gateway.unresolved_input_problems(model, model.get("C02", fx.MATCH_ID, "v1"))
                self.assertEqual([r.code for r in reasons], ["EVIDENCE_UNRESOLVED"])
                self.assertIn(text, reasons[0].message)

    def test_a_missing_parent_is_reported_by_the_reference_check_where_it_is_declared_and_nowhere_else(self):
        scenario = fx.release_scenario()
        fx.node(scenario, "ANC-P1", "v1", parents=[("ANC-GONE", "v1")])
        fx.node(scenario, fx.MATCH_ID, "v1", parents=[("ANC-P1", "v1")])
        found = [(f.code, f.file.replace("\\", "/").rsplit("/", 1)[-1], f.location) for f in semantics.check_references(scenario.model()) if f.code == "REF001"]
        self.assertEqual(found, [("REF001", "c02-ANC-P1-v1.json", "/lineage/parent_references/0")])

    def test_a_parent_that_became_available_after_its_child_was_admitted_is_reported_at_the_child_and_not_at_what_rests_on_the_child(self):
        """LIN008 judges the parents that a record declares against its own admission. ANC-B arrived after ANC-A was admitted (a fault of ANC-A), and before the record that rests on ANC-A was admitted: that
        record is not at fault, and nothing at its level is reported, though ANC-B is one of its ancestors."""
        hour = 3600 * 10 ** 6
        scenario = fx.release_scenario()
        fx.node(scenario, "ANC-B", "v1", kind="leaf", admitted=fx.at(-4 * hour))
        fx.node(scenario, "ANC-A", "v1", parents=[("ANC-B", "v1")], admitted=fx.at(-6 * hour), ingested=fx.at(-6 * hour))
        fx.node(scenario, fx.MATCH_ID, "v1", parents=[("ANC-A", "v1")], admitted=fx.at(-5 * hour))
        found = [(f.file.replace("\\", "/").rsplit("/", 1)[-1], f.location) for f in semantics.check_lineage(scenario.model()) if f.code == "LIN008"]
        self.assertEqual(found, [("c02-ANC-A-v1.json", "/lineage/parent_references/0")])

    def test_what_a_record_rests_on_is_the_resolved_ancestry_and_a_record_that_declares_only_parents_that_do_not_exist_is_not_a_root(self):
        """`roots` and `origins` are views of the canonical resolver. A record that declares parents is not the root of a derivation, whether or not those parents exist: a parent that does not exist leaves no origin
        to count, and it does not make the record that declares it one (that would count an origin that nothing declares)."""
        scenario = fx.release_scenario()
        fx.node(scenario, "ANC-L", "v1", kind="leaf")
        fx.node(scenario, "ANC-A", "v1", parents=[("ANC-X", "v1")])                        # declares one parent, and it does not exist
        fx.node(scenario, "ANC-B", "v1", parents=[("ANC-X", "v1"), ("ANC-L", "v1")])       # declares two parents, one of them exists
        fx.node(scenario, "ANC-ON-A", "v1", parents=[("ANC-A", "v1")])
        fx.node(scenario, "ANC-ON-B", "v1", parents=[("ANC-B", "v1")])
        fx.node(scenario, fx.MATCH_ID, "v1", parents=[("ANC-ON-A", "v1")])
        model = scenario.model()
        roots = lambda record_id: semantics.roots(model, model.get("C02", record_id, "v1"))
        self.assertEqual(roots("ANC-ON-A"), set(), "ANC-A declares a parent, so it is not a root, and its parent is not there")
        self.assertEqual(roots(fx.MATCH_ID), set())
        self.assertEqual(semantics.origins(model, model.get("C02", "ANC-ON-A", "v1")), {})
        self.assertEqual(roots("ANC-ON-B"), {("ANC-L", "v1")}, "the parent that exists is followed to its root")
        self.assertEqual(roots("ANC-A"), {("ANC-A", "v1")}, "a record whose parent list names nothing that exists rests on no ancestry of the set: it stands for itself")
        self.assertEqual(roots("ANC-L"), {("ANC-L", "v1")}, "a record with no parents is its own root")

    def test_a_record_whose_list_of_parents_cannot_be_read_is_not_a_root_and_what_rests_on_it_has_no_origin(self):
        """A parent list that is missing, or is not a list, is a declaration that cannot be read (an unresolved entry of its own), and the record that holds it is not the root of a derivation: nothing says what it
        rests on, and an origin is not made up for it. What rests on such a record has no origin either, and a record that has no ancestry at all is still its own root."""
        for name, damage, place in (("missing", lambda lineage: lineage.pop("parent_references"), "/lineage"),
                                    ("a text", lambda lineage: lineage.__setitem__("parent_references", "ANC-B v1"), "/lineage/parent_references"),
                                    ("null", lambda lineage: lineage.__setitem__("parent_references", None), "/lineage/parent_references")):
            with self.subTest(name):
                scenario = fx.release_scenario()
                fx.node(scenario, "ANC-B", "v1", kind="leaf")
                fx.node(scenario, "ANC-A", "v1", parents=[("ANC-B", "v1")])
                scenario.edit(("C02", "ANC-A", "v1"), lambda d, damage=damage: damage(d["lineage"]))
                fx.node(scenario, "ANC-R", "v1", parents=[("ANC-A", "v1")])
                fx.node(scenario, fx.MATCH_ID, "v1", parents=[("ANC-R", "v1")])
                model = scenario.model()
                record = lambda record_id: model.get("C02", record_id, "v1")
                self.assertEqual(semantics.roots(model, record("ANC-R")), set())
                self.assertEqual(semantics.origins(model, record("ANC-R")), {})
                self.assertEqual(semantics.roots(model, record("ANC-B")), {("ANC-B", "v1")})
                self.assertEqual([(u.child[1], u.path) for u in gateway.resolve_declared_ancestry(model, record("ANC-R")).unresolved], [("ANC-A", place)])

    def test_the_order_of_the_parents_decides_neither_the_order_of_what_a_record_rests_on_nor_the_order_of_the_reasons(self):
        """Two inputs of one level each declare a parent that does not exist. The records of a level are taken in the order of their identities, so the resolver and the commit check give the same list, in the same order,
        whichever way the cited record lists its parents."""
        answers = []
        for order in ("AB", "BA"):
            scenario = fx.release_scenario()
            fx.node(scenario, "ANC-A", "v1", parents=[("ANC-X", "v1")])
            fx.node(scenario, "ANC-B", "v1", parents=[("ANC-Y", "v1")])
            fx.node(scenario, fx.MATCH_ID, "v1", parents=[("ANC-%s" % name, "v1") for name in order])
            model = scenario.model()
            found = gateway.resolve_declared_ancestry(model, model.get("C02", fx.MATCH_ID, "v1"))
            answers.append(([record.id for record in found.resolved], [(gone.child[1], gone.record_id) for gone in found.unresolved], [(r.code, r.message) for r in fx.decide(model).reasons]))
        self.assertEqual(answers[0], answers[1])
        self.assertEqual(answers[0][0], ["ANC-A", "ANC-B"])
        self.assertEqual(answers[0][1], [("ANC-A", "ANC-X"), ("ANC-B", "ANC-Y")])
        self.assertEqual([code for code, _ in answers[0][2]], ["EVIDENCE_UNRESOLVED", "EVIDENCE_UNRESOLVED", "PRECONDITION_FAILED"])

    def test_a_current_record_with_two_ancestors_that_are_not_current_is_reported_once_and_names_the_first_by_identity(self):
        """LIFE002 is one finding for the record, and the ancestor it names does not depend on the order in which the record declares its parents. It holds for ancestors that are withdrawn and for ancestors whose
        versions are in force together."""
        for parents in ([("ANC-P1", "v1"), ("ANC-P2", "v1")], [("ANC-P2", "v1"), ("ANC-P1", "v1")]):
            for how in ("withdrawn", "in conflict"):
                with self.subTest(parents=[name for name, _ in parents], how=how):
                    scenario = fx.Scenario()
                    for name in ("ANC-P1", "ANC-P2"):
                        if how == "withdrawn":
                            fx.node(scenario, name, "v1", kind="leaf", state="withdrawn", effective=fx.at(-60 * 10 ** 6))
                        else:
                            fx.node(scenario, name, "v1", kind="leaf")
                            fx.node(scenario, name, "v2", kind="leaf")
                    fx.node(scenario, "ANC-R", "v1", parents=parents)
                    found = [f for f in semantics.check_lifecycle(scenario.model()) if f.code == "LIFE002" and f.file.replace("\\", "/").endswith("c02-ANC-R-v1.json")]
                    self.assertEqual(len(found), 1)
                    self.assertIn("derived from ANC-P1 v1" + (" which is withdrawn" if how == "withdrawn" else ", a version of a record whose versions v1 and v2 are in force together"), found[0].message)

    def test_a_record_that_is_not_current_is_named_before_a_conflict_between_versions_of_another_ancestor(self):
        """A current record rests on ANC-A v1, a version of a record whose two versions are current together, and on ANC-Z v1, which a later version replaced without any overlap. v1.0.10 named ANC-Z v1, the only
        ancestor that is not current, and the finding keeps that text: the conflict is named only where no ancestor is non-current, whichever of the two sorts first and whichever way the parents are listed."""
        hour = 3600 * 10 ** 6
        for parents, expected in (([("ANC-A", "v1"), ("ANC-Z", "v1")], "derived from ANC-Z v1 which is superseded: a correction must invalidate its derivatives"),
                                  ([("ANC-Z", "v1"), ("ANC-A", "v1")], "derived from ANC-Z v1 which is superseded: a correction must invalidate its derivatives"),
                                  ([("ANC-A", "v1")], "derived from ANC-A v1, a version of a record whose versions v1 and v2 are in force together: a conflict between versions must be settled before a record that rests on one of them stays current")):
            with self.subTest(parents=parents):
                scenario = fx.release_scenario()
                fx.node(scenario, "ANC-A", "v1")
                fx.node(scenario, "ANC-A", "v2")
                fx.node(scenario, "ANC-Z", "v1", state="superseded", effective=fx.at(-hour), replacement=("ANC-Z", "v2"))
                fx.node(scenario, "ANC-Z", "v2", admitted=fx.at(-hour))
                fx.node(scenario, fx.MATCH_ID, "v1", parents=parents)
                found = [f.message for f in semantics.check_lifecycle(scenario.model()) if f.code == "LIFE002" and f.file.replace("\\", "/").endswith("c02-M3W-ANC-v1.json")]
                self.assertEqual(found, ["still current, but " + expected])

    def test_the_first_ancestor_by_identity_is_named_at_any_distance_from_the_record(self):
        """ANC-B is the nearest ancestor and ANC-A the one it rests on: both are withdrawn, and the finding names ANC-A, the first by identity, as it does for two ancestors at one distance."""
        hour = 3600 * 10 ** 6
        scenario = fx.release_scenario()
        fx.node(scenario, "ANC-A", "v1", kind="leaf", state="withdrawn", effective=fx.at(-2 * hour))
        fx.node(scenario, "ANC-B", "v1", parents=[("ANC-A", "v1")], state="withdrawn", effective=fx.at(-2 * hour))
        fx.node(scenario, fx.MATCH_ID, "v1", parents=[("ANC-B", "v1")])
        found = [f.message for f in semantics.check_lifecycle(scenario.model()) if f.code == "LIFE002" and f.file.replace("\\", "/").endswith("c02-M3W-ANC-v1.json")]
        self.assertEqual(found, ["still current, but derived from ANC-A v1 which is withdrawn: a correction must invalidate its derivatives"])

    def test_an_input_that_is_cited_itself_is_judged_at_its_own_citation_and_is_not_named_a_second_time(self):
        scenario = fx.release_scenario()
        fx.node(scenario, "ANC-P1", "v1", kind="leaf", state="withdrawn", effective=fx.at(-60 * 10 ** 6))
        fx.node(scenario, fx.MATCH_ID, "v1", parents=[("ANC-P1", "v1")])
        model = scenario.model()
        not_current = lambda: [r.message for r in fx.decide(model).reasons if r.code == "EVIDENCE_NOT_CURRENT"]
        self.assertEqual(len(not_current()), 1, "cited through the record that rests on it: named once, as an input of that record")

        def cite_the_input_too(d):
            d["action"]["evidence_references"].append(dict(d["action"]["evidence_references"][0], record_id="ANC-P1", version="v1"))
        scenario.edit(fx.RELEASE, cite_the_input_too)
        model = scenario.model()
        self.assertEqual(len(not_current()), 1, "cited itself as well: judged at its own citation, and not named again as an input of the record that rests on it")
        self.assertTrue(not_current()[0].startswith("ANC-P1 v1"), not_current())

    def test_a_record_that_is_asked_about_alone_is_usable_when_it_was_admitted_and_is_current_and_with_its_model_when_what_it_rests_on_is_too(self):
        """Without a model there is no ancestry to read, and the record's own admission and lifecycle decide. With the model, the inputs it declares decide as well."""
        scenario = fx.release_scenario()
        fx.node(scenario, "ANC-OK", "v1", kind="leaf")
        fx.node(scenario, "ANC-LATE", "v1", kind="leaf", admitted=fx.at(3600 * 10 ** 6))
        fx.node(scenario, "ANC-GONE", "v1", kind="leaf", state="withdrawn", effective=fx.at(-60 * 10 ** 6))
        fx.node(scenario, "ANC-ORPHAN", "v1", parents=[("ANC-MISSING", "v1")])
        fx.node(scenario, fx.MATCH_ID, "v1", kind="leaf")
        model = scenario.model()
        record = lambda record_id: model.get("C02", record_id, "v1")
        names = ("ANC-OK", "ANC-LATE", "ANC-GONE", "ANC-ORPHAN")
        self.assertEqual([gateway.usable_at(record(name), fx.ATTEMPT_AT) for name in names], [True, False, False, True])
        self.assertEqual([gateway.usable_at(record(name), fx.ATTEMPT_AT, model) for name in names], [True, False, False, False])

    def test_every_commit_path_reads_ancestry_from_the_canonical_resolver(self):
        model = derived_model()
        record = model.get("C02", fx.MATCH_ID, "v1")
        paths = {
            "evaluate_commit": lambda: fx.decide(model),
            "usable_at": lambda: gateway.usable_at(record, fx.ATTEMPT_AT, model),
            "input_availability_problems": lambda: gateway.input_availability_problems(model, record, fx.ATTEMPT_AT),
            "input_lifecycle_problems": lambda: gateway.input_lifecycle_problems(model, record, fx.ATTEMPT_AT),
            "declared_inputs": lambda: gateway.declared_inputs(model, record),
        }
        for name, run in paths.items():
            with self.subTest(name), spying_on("resolve_declared_ancestry", gateway) as spy:
                run()
                self.assertTrue(spy.called, "%s decides what the record rests on without asking the canonical resolver" % name)

    def test_every_semantic_check_reads_ancestry_from_the_canonical_resolver(self):
        model = derived_model()
        record = model.get("C02", fx.MATCH_ID, "v1")
        paths = {
            "ancestors": lambda: semantics.ancestors(model, record),
            "origins": lambda: semantics.origins(model, record),
            "roots": lambda: semantics.roots(model, record),
            "check_lineage": lambda: semantics.check_lineage(model),
            "check_lifecycle": lambda: semantics.check_lifecycle(model),
            "check_references": lambda: semantics.check_references(model),
        }
        for name, run in paths.items():
            with self.subTest(name), spying_on("resolve_declared_ancestry", gateway) as spy:
                run()
                self.assertTrue(spy.called, "%s resolves parents without asking the canonical resolver" % name)

    def test_a_consumer_does_not_keep_a_rule_of_its_own_for_a_missing_parent(self):
        """A stub that says every parent resolved removes the unresolved-parent block: the block comes from the canonical resolver and from nowhere else."""
        model = derived_model(present=False)
        self.assertEqual(fx.outcome(fx.decide(model))[0], "BLOCK")
        real = gateway.resolve_declared_ancestry

        def says_nothing_is_missing(model_, record, *args, **kwargs):
            found = real(model_, record, *args, **kwargs)
            found.unresolved = []
            return found
        with replacing("resolve_declared_ancestry", gateway, says_nothing_is_missing):
            self.assertEqual(fx.outcome(fx.decide(model)), ("ALLOW", []))

    def test_a_consumer_does_not_keep_a_rule_of_its_own_for_a_parent_that_resolved(self):
        """And a stub that says a parent is missing blocks a record whose parents all exist: nothing else decides that a parent exists."""
        model = derived_model(present=True)
        self.assertEqual(fx.outcome(fx.decide(model)), ("ALLOW", []))
        real = gateway.resolve_declared_ancestry

        def says_a_parent_is_missing(model_, record, *args, **kwargs):
            found = real(model_, record, *args, **kwargs)
            if found.resolved:
                found.unresolved = [gateway.Unresolved(record.key, "/lineage/parent_references/0", "ANC-STUB", "v1")]
            return found
        with replacing("resolve_declared_ancestry", gateway, says_a_parent_is_missing):
            self.assertEqual(fx.outcome(fx.decide(model))[0], "BLOCK")

    def test_nothing_else_reads_the_parents_a_record_declares(self):
        """The raw list of parent references is read by the resolver, and by the checks that judge the declaration itself (LIN004, LIN006 and LIN007 count or compare what is written)."""
        allowed = {"gateway.py": {"resolve_declared_ancestry"}, "semantics.py": {"check_lineage"}, "model.py": {"iter_refs"}}
        found = {}
        for path in sorted(SCRIPTS.glob("*.py")):
            for name, node in source_functions(path).items():
                if any("parent_references" in text for text in strings_in(node)):
                    found.setdefault(path.name, set()).add(name)
        for module, names in found.items():
            self.assertLessEqual(names, allowed.get(module, set()), "%s reads the parent references outside the resolver" % module)

    def test_the_availability_check_of_a_packet_does_not_read_unresolved_parents(self):
        """A packet that rests on a record with an unresolved parent is reported by the reference check, and not as a packet that rests on something that was not available."""
        scenario = fx.Scenario()
        scenario.edit(("C02", "M3W-0417", "v2"), lambda d: d["lineage"]["parent_references"].append({"record_id": "GONE-PARENT", "version": "v1"}))
        found = {f.code for f in semantics.run_all(scenario.model())}
        self.assertIn("REF001", found)
        self.assertNotIn("PKT007", found)


class TheDiagnosticsNameWhatIsWrong(unittest.TestCase):
    def test_each_unresolved_parent_is_one_reason_naming_its_identity_and_its_place(self):
        def decision(parents, order=None):
            scenario = fx.release_scenario()
            fx.node(scenario, "ANC-P1", "v1", kind="leaf")
            fx.node(scenario, "ANC-P2", "v1", parents=[("ANC-DEEP-GONE", "v7")])
            fx.node(scenario, fx.MATCH_ID, "v1", parents=parents)
            return [r.message for r in fx.decide(scenario.model(order=order)).reasons if r.code == "EVIDENCE_UNRESOLVED"]
        parents = [("ANC-GONE", "v1"), ("ANC-P1", "v1"), ("ANC-P2", "v1")]
        messages = decision(parents)
        self.assertEqual(len(messages), 2, "one reason for each declaration that does not resolve")
        self.assertTrue(any("ANC-GONE v1" in m and "/lineage/parent_references/0" in m and "M3W-ANC v1" in m for m in messages), messages)
        self.assertTrue(any("ANC-DEEP-GONE v7" in m and "/lineage/parent_references/0" in m and "ANC-P2 v1" in m for m in messages), messages)
        reversed_messages = decision(list(reversed(parents)))
        self.assertEqual(len(reversed_messages), 2)
        self.assertTrue(any("ANC-GONE v1" in m and "/lineage/parent_references/2" in m for m in reversed_messages), "the same identity, now declared in the third place: " + str(reversed_messages))
        self.assertEqual(decision(parents, order="reversed"), messages, "the order the records were read in decides nothing")

    def test_a_conflict_names_the_versions_that_are_current_and_the_instant_it_starts(self):
        model = two_current()
        found = [f for f in semantics.check_lifecycle(model) if f.code == "LIFE008"]
        self.assertEqual(sorted((f.file.replace("\\", "/").rsplit("/", 1)[-1], f.location) for f in found), [("c02-ANC-P1-v1.json", "/lifecycle"), ("c02-ANC-P1-v2.json", "/lifecycle")], "one finding for each version in force")
        for finding in found:
            for part in ("ANC-P1", "v1", "v2", "2026-11-23T15:00:05Z"):
                self.assertIn(part, finding.message)

    def test_a_conflict_that_started_later_is_found_from_the_instant_it_holds(self):
        scenario = fx.release_scenario()
        fx.node(scenario, "ANC-P1", "v1", kind="leaf")
        fx.node(scenario, "ANC-P1", "v2", kind="leaf", admitted=fx.at(3600 * 10 ** 6))
        fx.node(scenario, fx.MATCH_ID, "v1", parents=[("ANC-P1", "v1")])
        found = [f for f in semantics.check_lifecycle(scenario.model()) if f.code == "LIFE008"]
        self.assertTrue(found)
        for finding in found:
            self.assertIn("2026-11-23T17:00:05Z", finding.message)

    def test_the_commit_check_names_the_record_whose_versions_are_in_conflict(self):
        reasons = [r.message for r in fx.decide(two_current()).reasons if r.code == "EVIDENCE_NOT_CURRENT"]
        self.assertEqual(len(reasons), 1)
        for part in ("ANC-P1", "v1", "v2"):
            self.assertIn(part, reasons[0])

    def test_every_version_that_is_ever_in_force_together_with_another_is_reported_once_at_its_first_instant(self):
        row = next(r for r in mx.rows("effective_version") if r["id"] == "D27")
        found = [f for f in semantics.check_lifecycle(mx.version_model(row)) if f.code == "LIFE008"]
        files = [f.file.replace("\\", "/").rsplit("/", 1)[-1] for f in found]
        self.assertEqual(len(found), 3, "one finding for each version, and not one for the first overlap only, and none twice: " + str(files))
        self.assertEqual(sorted(files), ["c02-ANC-P1-v1.json", "c02-ANC-P1-v2.json", "c02-ANC-P1-v3.json"])
        by_file = dict(zip(files, (f.message for f in found)))
        self.assertIn("2026-11-23T12:00:05Z", by_file["c02-ANC-P1-v1.json"])
        self.assertIn("2026-11-23T12:00:05Z", by_file["c02-ANC-P1-v2.json"])
        self.assertIn("2026-11-23T15:00:05Z", by_file["c02-ANC-P1-v3.json"])

    def test_the_instant_named_is_the_first_one_that_the_readable_times_establish_and_the_message_claims_no_more(self):
        row = next(r for r in mx.rows("effective_version") if r["id"] == "D32")
        found = [f for f in semantics.check_lifecycle(mx.version_model(row)) if f.code == "LIFE008"]
        files = sorted(f.file.replace("\\", "/").rsplit("/", 1)[-1] for f in found)
        self.assertEqual(files, ["c02-ANC-P1-v1.json", "c02-ANC-P1-v2.json"], "v3 is never shown to be in force, so it is not one of the versions reported")
        for finding in found:
            self.assertIn("2026-11-23T15:00:05Z", finding.message, "v2 is admitted at 15:00:05Z, the first instant at which two versions are shown to be in force")
            self.assertNotIn("2026-11-23T14:00:05", finding.message, "v3 was admitted earlier, but its effective time cannot be compared exactly, so no overlap with it is claimed")
            self.assertIn("times that can be read", finding.message, "the message says what the instant rests on")

    def test_each_unresolved_declaration_is_a_reference_finding_at_its_own_place(self):
        scenario = fx.release_scenario()
        fx.node(scenario, "ANC-P1", "v1", kind="leaf")
        fx.node(scenario, "ANC-P2", "v1", parents=[("ANC-DEEP-GONE", "v7")])
        fx.node(scenario, fx.MATCH_ID, "v1", parents=[("ANC-GONE", "v1"), ("ANC-P1", "v1"), ("ANC-P2", "v1"), ("ANC-GONE", "v2")])
        self.assertEqual(fx.findings(scenario.model(), "REF001"), [("REF001", "c02-ANC-P2-v1.json", "/lineage/parent_references/0"), ("REF001", "c02-M3W-ANC-v1.json", "/lineage/parent_references/0"),
                                                                    ("REF001", "c02-M3W-ANC-v1.json", "/lineage/parent_references/3")])


class Quantities(unittest.TestCase):
    ENTRY_STATES = ("B03", "B19", "B06", "B27", "B01", "B28")

    def entry_of(self, row_id):
        row = next(r for r in mx.rows("exact_quantity") if r["id"] == row_id)
        model = mx.quantity_model(row)
        return fx.ledger_entry(model, row["flow"]), row

    def test_the_ledger_holds_a_whole_number_as_an_integer_and_any_other_as_an_exact_fraction(self):
        for row_id in self.ENTRY_STATES:
            with self.subTest(row_id):
                entry, _ = self.entry_of(row_id)
                self.assertIsInstance(entry.quantity, (int, Fraction))
                self.assertNotIsInstance(entry.quantity, bool)
                if isinstance(entry.quantity, Fraction):
                    self.assertNotEqual(entry.quantity.denominator, 1)

    def test_a_quantity_that_a_double_cannot_hold_survives_the_ledger(self):
        entry, _ = self.entry_of("B03")
        self.assertEqual(entry.quantity, Fraction(19) + Fraction(1, 10 ** 17))
        self.assertGreater(entry.quantity, 19)
        far, _ = self.entry_of("B28")
        self.assertEqual(far.quantity, Fraction(19) + Fraction(1, 10 ** 200))

    def test_two_descriptions_of_one_attempt_are_compared_exactly_and_the_larger_is_kept_whole(self):
        """`max` over a float and a `Fraction` reads the binary value of the float: 0.1 would outrank 1/10 + 10**-20, which is larger as written."""
        def written(value):
            return Fraction(Decimal(repr(value))) if isinstance(value, float) else Fraction(value)
        small = gateway.LedgerEntry("G", "scope", "EUR", 0.1, "consumed", None, "RCP-1")
        large = gateway.LedgerEntry("G", "scope", "EUR", Fraction(1, 10) + Fraction(1, 10 ** 20), "reserved", None, "RCP-2")
        for first, second in ((small, large), (large, small)):
            with self.subTest(first=first.receipt):
                merged = gateway._one_attempt(first, second)
                self.assertEqual(written(merged.quantity), Fraction(1, 10) + Fraction(1, 10 ** 20))
                self.assertEqual(merged.state, "reserved")
        unlimited = gateway.LedgerEntry("G", "scope", "EUR", float("inf"), "reserved", None, "RCP-3")
        for first, second in ((unlimited, large), (large, unlimited)):
            with self.subTest(unlimited_first=first is unlimited):
                self.assertEqual(gateway._one_attempt(first, second).quantity, float("inf"), "an amount that could not be read stays without limit")

    def test_a_fractional_amount_does_not_lose_the_increment_of_a_second_description_of_the_attempt(self):
        """The prior attempt states 0.1 EUR and is described twice: by effects that add up to what it states (the ledger holds the stated 0.1 as a double) and by effects that exceed it by 1e-20 (held as an exact
        fraction). Python reads the binary value of 0.1 when it compares the double with the fraction, so 0.1 would outrank 1/10 + 10**-20. The larger description wins, whichever receipt comes first, and the
        new action of 0.1 EUR under an allowance of 0.2 is over it."""
        for small, large in (("PRIOR", "PRIOR2"), ("PRIOR2", "PRIOR")):
            with self.subTest(larger=large):
                scenario = fx.Scenario()
                scenario.edit(fx.RELEASE, lambda d: next(p for p in d["action"]["typed_parameters"] if p["name"] == "amount_eur").__setitem__("value", fx.number("0.1")))
                fx.set_cap(scenario, "release", "0.2")
                fx.add_prior_receipt(scenario, "release", ["0.1"], name=small, attempt="PRIOR")
                fx.add_prior_receipt(scenario, "release", ["0.1", "1e-20"], name=large, attempt="PRIOR")
                model = scenario.model()
                entry = fx.ledger_entry(model, "release")
                self.assertEqual(fx.exact_text(entry.quantity), "0.10000000000000000001", "the attempt is held once, at the larger description, to the last digit")
                self.assertEqual(entry.state, "consumed")
                decision = fx.decide(model)
                self.assertFalse(decision.allow, "0.1 and 0.1 and 1e-20 are more than 0.2")
                self.assertEqual(sorted(set(decision.codes)), ["CUMULATIVE_LIMIT"])

    def test_effects_that_name_no_id_are_not_the_same_effect_in_two_versions_of_a_receipt(self):
        """An effect that has an id is the same effect wherever a version lists it, and it counts once, at the largest quantity. An effect that names no id cannot be told from another by anything but its place in its
        version, and two versions are not one place: each counts. The attempt holds what they add up to."""
        for named, expected in ((False, 2), (True, 1)):
            with self.subTest(named=named):
                scenario = fx.Scenario()
                scenario.edit(fx.RELEASE, lambda d: next(p for p in d["action"]["typed_parameters"] if p["name"] == "amount_eur").__setitem__("value", fx.number("1")))
                fx.set_cap(scenario, "release", "10")
                effects = [{"id": "SAME", "q": "1"}] if named else ["1"]
                fx.add_prior_receipt(scenario, "release", effects, later_versions=[{"effects": effects}])
                if not named:
                    for version in ("v1", "v2"):
                        scenario.edit(("C07", "RCP-PRIOR", version), lambda d: [effect.pop("effect_id") for effect in d["outcome"]["observed_effects"]])
                self.assertEqual(fx.ledger_entry(scenario.model(), "release").quantity, expected)

    def test_two_descriptions_of_one_attempt_are_held_from_the_earlier_start_and_from_an_unknown_one_when_either_is_unknown(self):
        hour = 3600 * 10 ** 6
        early, late = fx.at(-2 * hour), fx.at(-hour)
        entry = lambda start, receipt: gateway.LedgerEntry("G", "scope", "EUR", 1, "consumed", start, receipt)
        for first, second in ((entry(early, "RCP-2"), entry(late, "RCP-1")), (entry(late, "RCP-1"), entry(early, "RCP-2"))):
            merged = gateway._one_attempt(first, second)
            self.assertEqual((merged.start, merged.receipt), (early, "RCP-1"))
        for first, second in ((entry(None, "RCP-1"), entry(early, "RCP-2")), (entry(early, "RCP-2"), entry(None, "RCP-1"))):
            self.assertIsNone(gateway._one_attempt(first, second).start)

    def test_an_attempt_that_two_receipts_describe_is_held_from_its_earliest_submission(self):
        for first, second in (("PRIOR", "PRIOR2"), ("PRIOR2", "PRIOR")):
            with self.subTest(earlier=first):
                scenario = fx.Scenario()
                fx.set_cap(scenario, "release", "10")
                fx.add_prior_receipt(scenario, "release", ["1"], name=first, attempt="PRIOR", submitted="2026-11-23T15:00:00Z")
                fx.add_prior_receipt(scenario, "release", ["1"], name=second, attempt="PRIOR", submitted="2026-11-23T15:10:00Z")
                self.assertEqual(fx.ledger_entry(scenario.model(), "release").start, fx.ts("2026-11-23T15:00:00Z"))

    def test_a_limit_that_is_not_a_quantity_cannot_be_read_and_blocks_without_raising(self):
        """No document can state NaN (the strict reader refuses it), but a caller can hand one over: it is a number that is not a quantity, and the check blocks, in the per-action limit and in the cumulative limit
        alike. A cap of infinity is the one limit that is not one: it holds everything."""
        for place, code in (("per_action_limits", "PER_ACTION_LIMIT"), ("cumulative_limits", "CUMULATIVE_LIMIT")):
            for value, verdict in ((float("nan"), "BLOCK"), (float("-inf"), "BLOCK"), (-1, "BLOCK"), (True, "BLOCK"), ("5", "BLOCK"), (None, "BLOCK"), (float("inf"), "ALLOW")):
                with self.subTest(place=place, value=repr(value)):
                    scenario = fx.Scenario()
                    scenario.edit(fx.APPROVAL, lambda d, place=place, value=value: d["limits_lifecycle"][place][0].__setitem__("quantity", value))
                    self.assertEqual(fx.outcome(fx.decide(scenario.model())), (verdict, [code] if verdict == "BLOCK" else []))

    def test_the_decision_does_not_read_the_display_form_of_a_sum(self):
        """`_plain` makes the number that is shown (the reservation's `counted_before`). Corrupting it changes what is shown and nothing that is decided."""
        def corrupt(value):
            return -1.5
        for row in mx.rows("exact_quantity"):
            if row["flow"] in ("equality", "freshness"):
                continue
            with self.subTest(row["id"]):
                spec = fx.FLOWS[row["flow"]]
                model = mx.quantity_model(row)
                before = fx.decide(model, spec["at"], spec["proposal"], spec["grant"])
                entry_before = fx.ledger_entry(model, row["flow"])
                with mock.patch.object(gateway, "_plain", corrupt):
                    after = fx.decide(model, spec["at"], spec["proposal"], spec["grant"])
                    entry_after = fx.ledger_entry(model, row["flow"])
                self.assertEqual((before.allow, before.codes), (after.allow, after.codes))
                self.assertEqual(None if entry_before is None else entry_before.quantity, None if entry_after is None else entry_after.quantity)

    def test_no_function_that_accumulates_or_compares_quantities_converts_one_to_a_double(self):
        functions = source_functions(SCRIPTS / "gateway.py")
        for name in ("_known_effects", "_one_attempt", "ledger_from_receipts", "_used", "_over", "exact_quantity"):
            with self.subTest(name):
                node = functions[name]
                converted = [item for item in ast.walk(node) if isinstance(item, ast.Call) and isinstance(item.func, ast.Name) and item.func.id in ("float", "_plain")]
                for call in converted:
                    argument = call.args[0] if call.args else None
                    self.assertTrue(call.func.id == "float" and isinstance(argument, ast.Constant) and argument.value == "inf",
                                    "%s converts a quantity with %s(...) at line %d" % (name, call.func.id, call.lineno))

    def test_a_quantity_is_made_exact_in_one_place(self):
        """The shortest-decimal reading of a number is `exact_quantity`. Nothing else builds a Fraction from the text of a float."""
        for path in sorted(SCRIPTS.glob("*.py")):
            for name, node in source_functions(path).items():
                if name == "exact_quantity":
                    continue
                for call in ast.walk(node):
                    if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "Fraction":
                        self.assertNotIn("repr", ast.dump(call), "%s in %s builds a Fraction from repr(...) itself" % (name, path.name))

    def test_a_double_is_read_by_its_shortest_text_in_one_place(self):
        """Nothing but `gateway.shortest_decimal` reads a double as the decimal text that wrote it. The strict reader (model.py) compares a number with the text that prints back from its double: that is its own rule for what
        it accepts, and it makes no number for a decision."""
        for path in sorted(SCRIPTS.glob("*.py")):
            if path.name == "model.py":
                continue
            for name, node in source_functions(path).items():
                if name == "shortest_decimal":
                    continue
                for call in ast.walk(node):
                    if (isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "Decimal" and call.args and isinstance(call.args[0], ast.Call)
                            and isinstance(call.args[0].func, ast.Name) and call.args[0].func.id == "repr"):
                        self.fail("%s in %s reads a double with Decimal(repr(...)) itself: ask gateway.shortest_decimal" % (name, path.name))

    def test_the_two_readings_of_a_number_that_the_checks_make_are_one(self):
        """The validator compares the figures of a claim with the content it rests on as decimals (`semantics._decimal`), and the commit check compares quantities as fractions (`exact_quantity`): a double is read
        by the same text in both."""
        for value in (0.1, 0.2, 1e-17, 2.7777777777777777e-10, 2251799813685248.5, 18400.0, 1e22):
            with self.subTest(value):
                self.assertEqual(Fraction(semantics._decimal(value)), gateway.exact_quantity(value))
                self.assertEqual(gateway.shortest_decimal(value), Decimal(repr(value)))
        self.assertEqual(gateway.exact_quantity(Decimal("18400.00")), Fraction(18400))

    def test_the_quantity_function_is_exact_for_what_the_strict_reader_accepts(self):
        for text, expected in (("0.1", Fraction(1, 10)), ("19", Fraction(19)), ("1e-17", Fraction(1, 10 ** 17)), ("1.3", Fraction(13, 10)), ("1e22", Fraction(10 ** 22)), ("2251799813685248.5", Fraction(4503599627370497, 2))):
            with self.subTest(text):
                self.assertEqual(gateway.exact_quantity(model_module.loads_strict(text)), expected)
        self.assertEqual(gateway.exact_quantity(model_module.loads_strict("2251799813685248.5")) + gateway.exact_quantity(model_module.loads_strict("0.125")), Fraction(2251799813685248625, 1000), "an exact sum is not itself a number of the reader")
        self.assertEqual(gateway.exact_quantity(Fraction(1, 3)), Fraction(1, 3))
        self.assertEqual(gateway.exact_quantity(10 ** 400), Fraction(10 ** 400))

    def test_a_rule_compares_numbers_as_they_are_written(self):
        inf, nan = float("inf"), float("nan")
        for first, second, expected in ((1e23, 10 ** 23, True), (10 ** 23, 1e23, True), (18400, 18400.0, True), (0.1, 0.1, True), (1e23, 10 ** 23 + 1, False), (1e23, 99999999999999991611392, False), (True, 1, False), (1, True, False), (0, False, False),
                                        ({"a": [1e23, 0.5]}, {"a": [10 ** 23, 0.5]}, True), ({"a": [1e23]}, {"a": [10 ** 23 + 1]}, False), ({"a": [1e23]}, {"a": [99999999999999991611392]}, False), ([1], [1, 1], False),
                                        (inf, inf, True), (inf, -inf, False), (inf, 5, False), (5, inf, False), (inf, 10 ** 400, False), (nan, nan, False), (nan, 5, False), (5, nan, False), (nan, inf, False)):
            with self.subTest(first=first, second=second):
                self.assertEqual(gateway.same_value(first, second), expected, "a number that is not finite is not read as a fraction: it is the same only as itself (and a number that is not a number is not even that)")

    def test_two_records_of_the_state_of_the_target_that_state_one_number_two_ways_agree(self):
        """The records of the latest instant of the state of the target are merged with the same comparison: one number written two ways is one value, and two numbers that a double cannot tell apart are two."""
        for first, second, equals, expected in (("1e23", "int:100000000000000000000000", "1e23", "ALLOW"), ("int:100000000000000000000000", "1e23", "int:100000000000000000000000", "ALLOW"),
                                                ("1e23", "int:99999999999999991611392", "1e23", "BLOCK"), ("1e23", "int:100000000000000000000001", "1e23", "BLOCK"), ("18400", "18400.0", "18400", "ALLOW")):
            with self.subTest(first=first, second=second):
                scenario = fx.equality_scenario(first, equals, via="target")

                def add_second(raw, second=second):
                    entry = copy.deepcopy(fx.latest_target_state(raw))
                    entry["state"]["amount_units"] = fx.number(second)
                    raw["target_states"].append(entry)
                scenario.registry_edit(add_second)
                verdict, codes = fx.outcome(fx.decide(scenario.model()))
                self.assertEqual(verdict, expected)
                self.assertEqual(codes, [] if expected == "ALLOW" else ["PRECONDITION_FAILED"])


class AgeAndLimit(unittest.TestCase):
    """The age of a record and the limit on it are read once each, exactly, and every consumer compares what those two functions give: the commit check (EVIDENCE_STALE), a precondition on fresh evidence
    (PRECONDITION_FAILED) and the validator's check that a gap labelled stale is justified (MISS003)."""

    VIAS = ("policy", "rule", "label")

    def test_the_age_is_an_exact_number_of_microseconds_and_the_limit_is_as_written(self):
        record = fx.freshness_scenario("24", 90, "policy").model().get("C02", fx.MATCH_ID, "v1").data
        age = gateway.age_hours(record, fx.ATTEMPT_AT)
        self.assertIsInstance(age, Fraction)
        self.assertEqual(age, Fraction(90, 3600 * 10 ** 6))
        for text, expected in (("24", Fraction(24)), ("24.0", Fraction(24)), ("2.4e1", Fraction(24)), ("0.1", Fraction(1, 10)), ("1.25e-8", Fraction(1, 80000000)), ("2.7777777777777777e-10", Fraction(27777777777777777, 10 ** 26)), ("0", Fraction(0))):
            with self.subTest(text):
                self.assertEqual(gateway.hours_limit(model_module.loads_strict(text)), expected)
        self.assertEqual(gateway.hours_limit(-0.0), Fraction(0))
        for number in (2 ** 53 + 1, 10 ** 30 + 1, 2 ** 63 + 1):
            with self.subTest(number):
                self.assertNotEqual(Fraction(float(number)), Fraction(number), "premise: no double holds this number")
                self.assertEqual(gateway.hours_limit(number), Fraction(number), "a whole number is read as it is, even where no age can reach it")

    def test_what_is_not_a_limit_on_an_age_is_refused_by_the_one_reader(self):
        for value in (None, "24", True, False, [], {}, float("nan"), float("inf"), float("-inf"), -1, -0.5, 10 ** 400):
            with self.subTest(repr(value)[:24]):
                self.assertIsNone(gateway.hours_limit(value))

    def test_the_registry_refuses_exactly_the_limits_that_the_commit_check_cannot_read(self):
        import copy
        raw = copy.deepcopy(fx.Scenario().registry.raw)
        for value in (24, 24.0, 0, 0.1, 2.7777777777777777e-10, None, "24", True, float("nan"), float("inf"), -1, 10 ** 400):
            with self.subTest(repr(value)[:24]):
                raw["preconditions"]["PRE-SCREEN-FRESH"]["max_age_hours"] = value
                raw["policies"]["POL-FRESH-SCREEN"]["v1"]["max_age_hours"] = value
                self.assertEqual(model_module.registry_problem(raw) is None, gateway.hours_limit(value) is not None)

    def test_every_consumer_asks_the_reader_of_the_age_and_the_reader_of_the_limit(self):
        for via in self.VIAS:
            for reader, home in (("age_hours", gateway), ("freshness_max_age" if via != "rule" else "hours_limit", gateway)):
                with self.subTest(via=via, reader=reader):
                    with spying_on(reader, home) as spy:
                        mx.run_freshness({"via": via, "limit": "0.1", "age_us": 360000001})
                    self.assertGreaterEqual(spy.call_count, 1)

    def test_a_stub_that_gives_an_age_past_every_limit_is_the_whole_verdict_of_every_consumer(self):
        """The stub is global: every record is that old, so the other places that read an age may refuse as well. What is shown is that each consumer says what the stub says, and has no rule of its own."""
        far = lambda record, at: Fraction(10 ** 9)
        for via, fresh_row in (("policy", {"decision": "ALLOW", "codes": []}), ("rule", {"decision": "ALLOW", "codes": []}), ("label", {"codes": ["MISS003"]})):
            row = {"via": via, "limit": "24", "age_us": 1}
            with self.subTest(via=via):
                self.assertEqual(mx.run_freshness(row), fresh_row, "premise: a record one microsecond old is fresh under 24 hours")
                with replacing("age_hours", gateway, far):
                    stale = mx.run_freshness(row)
                if via == "label":
                    self.assertEqual(stale, {"codes": []})
                else:
                    self.assertEqual(stale["decision"], "BLOCK")
                    self.assertIn("EVIDENCE_STALE" if via == "policy" else "PRECONDITION_FAILED", stale["codes"])

    def test_a_stub_that_gives_a_limit_of_nothing_is_the_whole_verdict_of_every_consumer(self):
        for via, reader in (("policy", "freshness_max_age"), ("rule", "hours_limit"), ("label", "freshness_max_age")):
            row = {"via": via, "limit": "24", "age_us": 1}
            with self.subTest(via=via):
                with replacing(reader, gateway, (lambda model, record: Fraction(0)) if reader == "freshness_max_age" else (lambda value: Fraction(0))):
                    answer = mx.run_freshness(row)
                if via == "label":
                    self.assertEqual(answer, {"codes": []})
                else:
                    self.assertEqual(answer["decision"], "BLOCK")
                    self.assertIn("EVIDENCE_STALE" if via == "policy" else "PRECONDITION_FAILED", answer["codes"])

    def test_a_limit_that_cannot_be_read_blocks_in_the_rule_as_in_the_policy(self):
        """In a rule on fresh evidence the precondition is not satisfied; in the freshness policy of a record the record cannot be shown to be fresh, which is not the same as having no limit (that would let it through)."""
        import copy
        import dataclasses
        expected = {"rule": ["PRECONDITION_FAILED"], "policy": ["EVIDENCE_STALE"]}
        for place in ("rule", "policy"):
            for value in (True, "soon", "24", None, float("inf"), float("nan"), -1, 10 ** 400):
                with self.subTest(place=place, limit=repr(value)[:24]):
                    model = fx.Scenario().model()
                    registry = copy.deepcopy(model.registry)
                    if place == "rule":
                        registry.preconditions["PRE-SCREEN-FRESH"]["max_age_hours"] = value
                    else:
                        registry.policies["POL-FRESH-SCREEN"]["v1"]["max_age_hours"] = value
                    decision = fx.decide(dataclasses.replace(model, registry=registry))
                    self.assertEqual(fx.outcome(decision), ("BLOCK", expected[place]))
                    if place == "policy":
                        self.assertTrue(any("cannot be shown to be fresh" in reason.message for reason in decision.reasons if reason.code == "EVIDENCE_STALE"))


class NoNumberIsConvertedToADoubleToDecideAnything(unittest.TestCase):
    """Nothing in the commit check, the validator or the response check turns a number into a double except to show it: the exact reading is `gateway.exact_quantity`, and a double comes into a decision only as
    the text that wrote it. `float("inf")` and its kind (a quantity without limit) are not conversions."""

    DISPLAY = {"_plain"}   # the number that a reservation shows (`counted_before`), which no decision reads

    def float_calls(self, path):
        found = []

        def visit(node, stack):
            for child in ast.iter_child_nodes(node):
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    visit(child, stack + [child.name])
                    continue
                if isinstance(child, ast.Call) and isinstance(child.func, ast.Name) and child.func.id == "float":
                    argument = child.args[0] if child.args else None
                    constant = isinstance(argument, ast.Constant) and argument.value in ("inf", "-inf", "nan")
                    found.append((stack[0] if stack else "<module>", child.lineno, constant))
                visit(child, stack)
        visit(ast.parse(Path(path).read_text(encoding="utf-8")), [])
        return found

    def test_the_decision_modules_convert_nothing(self):
        """Every module of the package except the reader (`model.py`, which turns the text of a number into a number and holds it to what a double keeps)."""
        for path in sorted(SCRIPTS.glob("*.py")):
            if path.name == "model.py":
                continue
            for function, line, constant in self.float_calls(path):
                with self.subTest(module=path.name, line=line):
                    self.assertTrue(constant or function in self.DISPLAY, "%s converts a number with float(...) at line %d (in %s): read it with gateway.exact_quantity" % (path.name, line, function))

    def test_the_figures_a_response_shares_with_a_claim_are_the_same_numbers_and_not_the_same_doubles(self):
        from eahs.response import quantities, states_claim
        self.assertFalse(states_claim("Total 9007199254740992 EUR", "Total 9007199254740993 EUR"), "a double holds both as one")
        self.assertFalse(states_claim("Rate 1.0000000000000001 percent", "The rate is 1.0000000000000002 percent"))
        self.assertTrue(states_claim("Total 18,400.00 EUR", "It is 18400 EUR in total"))
        self.assertTrue(states_claim("Total 184.50 EUR", "It is 184.5 EUR in total"))
        self.assertEqual(quantities("18,400.00 and -0.50"), {Fraction(18400), Fraction(-1, 2)})
        self.assertEqual(quantities("9007199254740993"), {Fraction(9007199254740993)})
        self.assertFalse(states_claim("Rate 0.000000000000000000001 percent", "Rate 0.000000000000000000002 percent"), "figures that differ beyond twenty fractional places are two figures")
        self.assertFalse(states_claim("Total %s EUR" % ("1" * 40), "Total %s2 EUR" % ("1" * 39)), "and so are two long whole numbers")
        self.assertEqual(quantities("0.0000000000000000000000001"), {Fraction(1, 10 ** 25)})

    def test_a_double_is_read_through_the_one_function_by_every_consumer(self):
        for label, consumer in (("the commit check", gateway.exact_quantity), ("the validator's comparison of claim figures", semantics._decimal)):
            with self.subTest(label):
                with spying_on("shortest_decimal", gateway) as spy:
                    consumer(0.1)
                self.assertEqual(spy.call_count, 1)


class TheMessagesNameWhatTheExactComparisonDecided(unittest.TestCase):
    """A message that names the records that disagree, the age of a record or the number of claims that a response states is worked out from the same exact values that decide the verdict: what the message names is
    what the decision rests on."""

    def reason(self, decision, code="PRECONDITION_FAILED"):
        return next(reason.message for reason in decision.reasons if reason.code == code)

    def test_the_clause_that_names_the_cited_records_that_disagree_lists_those_that_satisfy_the_rule_as_written(self):
        """1e23 is the number 10**23, and a double that holds 1e23 is not: of the three records, the first and the third state the rule's number, and the second states another."""
        rule = {"type": "evidence_payload_equals", "pointer": "/n", "equals": "1e23"}
        records = [{"payload": {"n": "1e23"}}, {"payload": {"n": "int:99999999999999991611392"}}, {"payload": {"n": "int:100000000000000000000000"}}]
        message = self.reason(fx.decide(fx.clause_scenario(rule, records).model()))
        self.assertEqual(message, "PRE-CLAUSE is not satisfied: The rule is met. (the cited records disagree: satisfied by M3W-ANC v1, M3W-E2 v1, not by M3W-E1 v1)")

    def test_a_rule_whose_pointer_has_a_malformed_escape_is_met_by_no_record_and_names_none(self):
        records = [{"payload": {"sc~2re": '"PASS"'}}, {"payload": {"sc~2re": '"FAIL"'}}, {"payload": {"sc~2re": '"PASS"'}}]
        decision = fx.decide(fx.clause_scenario({"type": "evidence_payload_equals", "pointer": "/sc~2re", "equals": '"PASS"'}, records).model())
        self.assertEqual(fx.outcome(decision), ("BLOCK", ["PRECONDITION_FAILED"]))
        self.assertEqual(self.reason(decision), "PRE-CLAUSE is not satisfied: The rule is met.")
        everywhere = [{"payload": {"a/b": '"PASS"'}} for _ in range(3)]
        self.assertEqual(fx.outcome(fx.decide(fx.clause_scenario({"type": "evidence_payload_equals", "pointer": "/a~1b", "equals": '"PASS"'}, everywhere).model())), ("ALLOW", []), "a well-formed escape resolves")

    def test_the_records_of_the_target_that_disagree_are_named_by_the_values_that_stay_apart(self):
        """The first two of the three records state one number written two ways, so they state one value; the third states a number that a double cannot tell from it."""
        scenario = fx.equality_scenario("1e23", "7", via="target")

        def add_the_others(raw):
            for text in ("int:100000000000000000000000", "int:99999999999999991611392"):
                entry = copy.deepcopy(fx.latest_target_state(raw))
                entry["state"]["amount_units"] = fx.number(text)
                raw["target_states"].append(entry)
        scenario.registry_edit(add_the_others)
        self.assertEqual(self.reason(fx.decide(scenario.model())), "PRE-AMOUNT is not satisfied: The number equals the number of the rule. "
                                                                    "(the records of INV-2026-0417 at 2026-11-23T10:03:20Z disagree about 'amount_units': 1e+23 and 99999999999999991611392, so its state cannot be established)")

    def test_the_age_that_a_message_shows_is_the_double_nearest_to_the_exact_age(self):
        """Over 478 years old, the quotient of two doubles and the double nearest to the exact age can show another tenth of an hour; the exact age is the one that the verdict reads, and the message shows it."""
        micro = 15117502500000001
        exact = gateway.age_hours(fx.freshness_scenario("24", micro, "policy").model().get("C02", fx.MATCH_ID, "v1").data, fx.ATTEMPT_AT)
        self.assertEqual(exact, Fraction(micro, 3600 * 10 ** 6))
        shown = "%.1f" % float(exact)
        self.assertNotEqual(shown, "%.1f" % (timedelta(microseconds=micro).total_seconds() / 3600.0), "premise: the two readings part ways here")
        stale = [reason.message for reason in fx.decide(fx.freshness_scenario("24", micro, "policy").model()).reasons if reason.code == "EVIDENCE_STALE"]
        self.assertEqual(stale, ["M3W-ANC v1 is %s h old; policy allows 24 h" % shown])
        label = [finding.message for finding in semantics.check_missingness(fx.freshness_scenario("100000000", micro, "label").model()) if finding.code == "MISS003"]
        self.assertTrue(label)
        self.assertEqual(set(label), {"labeled stale, but the record is %s h old and policy allows 100000000 h" % shown})

    def test_the_number_of_claims_that_a_response_states_counts_a_statement_only_if_it_keeps_a_figure_as_written(self):
        from eahs.response import check_structural, render_response
        model = support.example_model()
        response = render_response(model, model.get("C04", "PKT-0417", "v1"))
        claims = [s for s in response["statements"] if s["kind"] == "claim"]
        for statement in claims[1:3]:
            statement["text"] = re.sub(r"\d[\d,]*(?:\.\d+)?", lambda m: m.group(0).replace(",", "") + ("" if "." in m.group(0) else ".") + "000000000000000000001", statement["text"])
        response["statements"] = [s for s in response["statements"] if s["kind"] != "claim"] + claims[:3]
        found = [f for f in check_structural(model, response, "r.json") if f.code == "RESP004"]
        self.assertEqual(len(found), 1)
        self.assertIn("states 1 of the packet's 7 supported claims", found[0].message)


class ReviewChronology(unittest.TestCase):
    def row(self, row_id):
        return next(r for r in mx.rows("review_chronology") if r["id"] == row_id)

    def test_the_accountability_check_asks_the_canonical_function_for_every_candidate_row(self):
        model, entries = mx.review_model(self.row("C10"))
        with spying_on("qualifying_review", semantics) as spy:
            semantics.check_accountability(model)
        self.assertGreaterEqual(spy.call_count, 1)

    def test_a_stub_that_says_no_review_qualifies_is_the_whole_verdict(self):
        model, _ = mx.review_model(self.row("C03"))
        self.assertNotIn("ROLE004", {f.code for f in semantics.check_accountability(model)})
        with replacing("qualifying_review", semantics, lambda *a, **k: semantics.ReviewVerdict(False, "stub")):
            self.assertIn("ROLE004", {f.code for f in semantics.check_accountability(model)})

    def test_a_stub_that_says_every_review_qualifies_is_the_whole_verdict_too(self):
        model, _ = mx.review_model(self.row("C01"))
        self.assertIn("ROLE004", {f.code for f in semantics.check_accountability(model)})
        with replacing("qualifying_review", semantics, lambda *a, **k: semantics.ReviewVerdict(True, "")):
            self.assertNotIn("ROLE004", {f.code for f in semantics.check_accountability(model)})

    def test_no_other_function_compares_a_review_time(self):
        functions = source_functions(SCRIPTS / "semantics.py")
        self.assertNotIn("_at_or_before", functions, "the old chronology helper is gone: the canonical function decides")
        self.assertFalse({"parse_time", "_at_or_before"} & set(calls_in(functions["check_accountability"])), "the accountability check reads no review time itself")

    #: Values that cannot name a person. A list and an object cannot even be hashed. The registry refuses each of them in a file, so only a model built in memory carries one.
    NAMES_NOBODY = (["person:ap-controller-01"], {"person": "person:ap-controller-01"}, ("person:ap-controller-01",), 5, 1.5, True, None)

    def test_a_row_whose_actor_is_not_text_is_not_a_candidate_and_raises_nothing(self):
        model, entries = mx.review_model(self.row("C03"))
        packet, approval = model.get(*mx.PACKET), model.get(*mx.APPROVAL)
        for actor in self.NAMES_NOBODY:
            with self.subTest(repr(actor)):
                self.assertEqual(semantics.qualifying_review(packet, dict(entries[0], actor=actor), approval, {mx.ACTORS["owner"]}), semantics.ReviewVerdict(False))
        for entry in (None, "a row", ["reviewed"], 5):
            with self.subTest(repr(entry)):
                self.assertEqual(semantics.qualifying_review(packet, entry, approval, {mx.ACTORS["owner"]}), semantics.ReviewVerdict(False))

    def checked_with(self, actor, times, position, **row):
        """The model of a log of the Decision Owner's reviews of the packet at `times` (microseconds from its as-of time) in which the one at `position` is made by `actor`, and the role findings about the approval
        and the packet that the whole accountability check gives for it. `row` adds keys of a matrix row (`history`, `transform`)."""
        model, _ = mx.review_model(dict(row, log=[{"at_us": us} for us in times], approval_us=3600 * 10 ** 6))
        [entry for entry in model.registry.accountability["review_log"] if entry["packet"] == "PKT-0417 v2"][position]["actor"] = actor
        approval, packet = model.get(*mx.APPROVAL), model.get(*mx.PACKET)
        return model, sorted({f.code for f in semantics.check_accountability(model) if f.file in (approval.file, packet.file) and f.code in mx.ROLE_CODES})

    def test_a_row_whose_actor_is_not_text_is_not_a_review_by_anyone_in_any_check_of_the_log(self):
        """The whole accountability check goes on to the other rows of the log, as all three readers of a row (the verdict for an approval, the list of who reviewed a packet and the check of the review that a packet
        states about itself) ask the one function that says whom a row names: none of them raises for an actor that cannot be hashed, and the order of the rows decides nothing."""
        owner, early, later = {mx.ACTORS["owner"]}, 1800 * 10 ** 6, 2400 * 10 ** 6
        for actor in self.NAMES_NOBODY:
            for variant in ({}, {"transform": {"reverse_log": True}}):
                with self.subTest(actor=repr(actor), variant=sorted(variant)):
                    model, codes = self.checked_with(actor, [early], 0, **variant)
                    self.assertEqual(codes, ["ROLE004"], "the only row is by nobody, so the approval has no review")
                    self.assertEqual(semantics._owners_who_reviewed(model.get(*mx.PACKET), owner, model.registry.accountability["review_log"]), set())
                    for position in (0, 1):
                        model, codes = self.checked_with(actor, [early, later], position, **variant)
                        self.assertEqual(codes, [], "the other row is the Decision Owner's, and it qualifies")
                        self.assertEqual(semantics._owners_who_reviewed(model.get(*mx.PACKET), owner, model.registry.accountability["review_log"]), owner)
                    model, codes = self.checked_with(actor, [early], 0, history="reviewed", **variant)
                    self.assertEqual(codes, ["ROLE003", "ROLE004"], "the packet states a review that no row of the log records, and the approval has none")
                    model, codes = self.checked_with(actor, [early, early], 0, history="reviewed", **variant)
                    self.assertEqual(codes, [], "the check of the stated review goes past the row of nobody to the row that records it")

    def what_the_packet_states(self, state, requestor_is_a_decision_owner):
        """The role findings about the packet (ROLE003, ROLE009) when it states that the requestor of its context did what `state` says (it was `reviewed` by them, or `invalidated` by them), the log records no review
        of the packet, and the registry lets no one hold the requestor and Decision Owner roles together. The requestor is, or is not, registered as a Decision Owner."""
        model, _ = mx.review_model(self.row("C03"))
        accountability = model.registry.accountability
        accountability["review_log"] = [entry for entry in accountability["review_log"] if entry["packet"] != "PKT-0417 v2"]
        accountability["may_hold_together"] = []
        if requestor_is_a_decision_owner:
            accountability["roles"]["decision_owner"]["holders"] = list(accountability["roles"]["decision_owner"]["holders"]) + [mx.ACTORS["requestor"]]
        packet = model.get(*mx.PACKET)
        history = packet.data["review_version_history"]
        history["state"] = state
        history["actor"] = {"state": "known", "value": mx.ACTORS["requestor"]}
        history["time"] = {"state": "known", "value": fx.iso(fx.at(1800 * 10 ** 6, mx.AS_OF))}
        return [f for f in semantics.check_accountability(model) if f.file == packet.file and f.code in ("ROLE003", "ROLE009")]

    def test_a_packet_names_a_reviewer_only_while_it_is_marked_reviewed_and_only_one_who_is_a_registered_decision_owner(self):
        """The packet states who reviewed it: that person counts as having reviewed it (ROLE009 for the requestor) even where the log has no row for the review, which is reported on its own (ROLE003). A person who is not a
        registered Decision Owner did not take the role, so the packet does not name a Decision Owner and ROLE003 says so; and a packet that was invalidated, whoever did it, states no review."""
        found = self.what_the_packet_states("reviewed", True)
        self.assertEqual(sorted(f.code for f in found), ["ROLE003", "ROLE009"])
        self.assertIn("is not in the registry's review log", next(f.message for f in found if f.code == "ROLE003"))
        found = self.what_the_packet_states("reviewed", False)
        self.assertEqual([f.code for f in found], ["ROLE003"], "a person who is not a registered Decision Owner is not one who reviewed it as Decision Owner")
        self.assertIn("who is not a Decision Owner", found[0].message)
        self.assertEqual(self.what_the_packet_states("invalidated", True), [], "an invalidation is not a review, even by a Decision Owner")

    def test_one_function_reads_the_packet_the_action_and_the_actor_of_a_row_of_the_log(self):
        functions = source_functions(SCRIPTS / "semantics.py")
        for name in ("qualifying_review", "_owners_who_reviewed", "check_accountability"):
            with self.subTest(name):
                self.assertIn("_review_by_owner", calls_in(functions[name]))
                reads = [call.args[0].value for call in ast.walk(functions[name]) if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == "get" and call.args
                         and isinstance(call.args[0], ast.Constant) and call.args[0].value in ("packet", "action", "actor")]
                self.assertEqual(reads, [], "the function reads %s of a row of the log itself" % reads)

    def test_a_stub_that_says_no_row_names_a_decision_owner_is_the_whole_verdict_of_the_three_readers(self):
        owner = {mx.ACTORS["owner"]}
        reviewed, _ = mx.review_model(dict(self.row("C03"), history="reviewed"))
        invalidated, _ = mx.review_model(self.row("C03"))

        def codes(model):
            approval, packet = model.get(*mx.APPROVAL), model.get(*mx.PACKET)
            return {f.code for f in semantics.check_accountability(model) if f.file in (approval.file, packet.file)}

        def who(model):
            return semantics._owners_who_reviewed(model.get(*mx.PACKET), owner, model.registry.accountability["review_log"])
        self.assertFalse({"ROLE003", "ROLE004"} & codes(reviewed), "premise: the row qualifies and the packet states the review the row records")
        self.assertEqual(who(invalidated), owner)
        with replacing("_review_by_owner", semantics, lambda packet, entry, owners: None):
            self.assertTrue({"ROLE003", "ROLE004"} <= codes(reviewed), "the verdict for the approval and the check of the stated review follow the stub")
            self.assertEqual(who(invalidated), set(), "and so does the list of who reviewed the packet")
        with replacing("_review_by_owner", semantics, lambda packet, entry, owners: "person:someone-else"):
            self.assertEqual(who(invalidated), {"person:someone-else"}, "the list is what the one function says of each row, and nothing the row says itself")

    def test_the_finding_says_the_same_whatever_the_order_of_the_rows(self):
        """Several rows that do not qualify each say why in the finding, and the order in which the registry lists them decides nothing, in the words as in the verdict."""
        row = self.row("C12")
        texts = []
        for variant in (row, dict(row, id="C12r", transform={"reverse_log": True})):
            model, _ = mx.review_model(variant)
            texts.append([f.message for f in semantics.check_accountability(model) if f.code == "ROLE004"])
        self.assertEqual(len(texts[0]), 1)
        self.assertEqual(texts[0], texts[1])
        self.assertIn("came before the as-of time", texts[0][0])
        self.assertIn("came after the approval was issued", texts[0][0])


class ThePacketRestsOnCurrentRecords(unittest.TestCase):
    """An active packet rests only on current C02 records (LIFE003): on none that is not current, and on no version of a record whose versions are in force together. Where several do not qualify, the finding names
    the first by identity, and once."""

    PACKET = ("C04", "PKT-0417", "v2")

    def life003(self, model):
        return [f.message for f in semantics.check_lifecycle(model) if f.code == "LIFE003" and f.file.replace("\\", "/").endswith("c04-PKT-0417-v2.json")]

    def withdrawn(self, scenario, *records):
        for record in records:
            scenario.edit(record, lambda d: d.__setitem__("lifecycle", {"state": "withdrawn", "effective_time": fx.iso(fx.at(-60 * 10 ** 6)), "reason": "Set by a test."}))

    def test_the_stored_packet_rests_on_current_records_only(self):
        self.assertEqual(self.life003(fx.Scenario().model()), [])

    def test_records_that_are_not_current_are_found_once_and_the_first_by_identity_is_named(self):
        scenario = fx.Scenario()
        self.withdrawn(scenario, ("C02", "SCR-S1042", "v2"), ("C02", "DUP-0417", "v1"), ("C02", "PO-77231", "v1"))
        found = self.life003(scenario.model())
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0], "packet is still active but cites DUP-0417 v1 which is withdrawn")

    def test_a_version_of_a_record_whose_versions_are_in_force_together_is_found_and_the_conflict_is_named(self):
        scenario = fx.Scenario()
        scenario.edit(("C02", "M3W-0417", "v1"), lambda d: d.__setitem__("lifecycle", {"state": "current", "effective_time": d["producer_admission"]["admission_time"], "reason": "Reopened by a test."}))
        found = self.life003(scenario.model())
        self.assertEqual(found, ["packet is still active but cites M3W-0417 v2, a version of a record whose versions v1 and v2 are in force together"])

    def test_the_first_by_identity_puts_the_versions_of_one_record_in_the_order_of_their_numbers(self):
        """v2 comes before v10, as it does everywhere: the first of two records that are not current is the earlier version of the one record, and not the one whose name sorts first as text."""
        scenario = fx.Scenario()
        for version in ("v2", "v10"):
            fx.node(scenario, "ANC-Z", version, kind="leaf", state="withdrawn", effective=fx.at(-60 * 10 ** 6))
        model = scenario.model()
        cited = [semantics.Ref("evidence", "/x/%d" % i, "ANC-Z", version) for i, version in enumerate(("v10", "v2"))]
        with mock.patch.object(semantics, "packet_basis_refs", lambda packet: cited):
            rec, together = semantics._non_current_basis(model, model.get(*self.PACKET))
        self.assertEqual((rec.id, rec.version, together), ("ANC-Z", "v2", ()))

    def reopened(self, scenario):
        """The earlier version of the record that the packet cites is current again: its two versions are in force together."""
        scenario.edit(("C02", "M3W-0417", "v1"), lambda d: d.__setitem__("lifecycle", {"state": "current", "effective_time": d["producer_admission"]["admission_time"], "reason": "Reopened by a test."}))

    def test_a_record_that_is_not_current_is_named_before_a_conflict_between_versions_of_another_record(self):
        """The packet cites M3W-0417 v2, a version of a record whose two versions are current together, and PO-77231 v1. v1.0.10 named PO-77231 v1 once it was withdrawn, and the finding keeps that text although
        M3W-0417 sorts first: the conflict is named only where no record that the packet cites is non-current."""
        scenario = fx.Scenario()
        self.reopened(scenario)
        self.assertEqual(self.life003(scenario.model()), ["packet is still active but cites M3W-0417 v2, a version of a record whose versions v1 and v2 are in force together"])
        self.withdrawn(scenario, ("C02", "PO-77231", "v1"))
        self.assertEqual(self.life003(scenario.model()), ["packet is still active but cites PO-77231 v1 which is withdrawn"])

    def test_the_record_that_is_named_does_not_depend_on_the_order_in_which_the_records_are_given(self):
        scenario = fx.Scenario()
        self.reopened(scenario)
        self.withdrawn(scenario, ("C02", "PO-77231", "v1"), ("C02", "DUP-0417", "v1"))
        model = scenario.model()
        records = [model.get("C02", record_id, version) for record_id, version in (("M3W-0417", "v2"), ("PO-77231", "v1"), ("DUP-0417", "v1"), ("SCR-S1042", "v2"))]
        for given in itertools.permutations(records):
            rec, together = semantics._first_unsettled(model, given)
            self.assertEqual((rec.id, rec.version, together), ("DUP-0417", "v1", ()), [r.id for r in given])
        for given in itertools.permutations([records[0], records[3]]):
            rec, together = semantics._first_unsettled(model, given)
            self.assertEqual((rec.id, rec.version, together), ("M3W-0417", "v2", ("v1", "v2")))
        self.assertIsNone(semantics._first_unsettled(model, [records[3]]))

    def test_a_record_that_does_not_exist_is_not_a_finding_of_this_check(self):
        scenario = fx.Scenario()

        def cites_a_record_that_is_not_there(data):
            def walk(node):
                if isinstance(node, dict):
                    if node.get("record_id") == "DUP-0417":
                        node["record_id"] = "DUP-GONE"
                    for value in node.values():
                        walk(value)
                elif isinstance(node, list):
                    for item in node:
                        walk(item)
            walk(data)
        scenario.edit(self.PACKET, cites_a_record_that_is_not_there)
        model = scenario.model()
        self.assertEqual(self.life003(model), [], "a packet that cites a record that is not there is reported by the reference check, not by this one")
        self.assertIn("DUP-GONE", {ref.record_id for ref in semantics.packet_basis_refs(model.get(*self.PACKET))})


class EffectiveVersion(unittest.TestCase):
    def test_the_canonical_function_answers_none_one_conflict_or_unordered(self):
        model = two_current()
        answer = gateway.effective_c02_version(model, "ANC-P1", fx.ATTEMPT_AT)
        self.assertEqual((answer.status, list(answer.versions), list(answer.unreadable)), ("CONFLICT", ["v1", "v2"], []))
        self.assertEqual(gateway.effective_c02_version(model, "ANC-P1", fx.at(-2 * 3600 * 10 ** 6)).status, "ONE")
        self.assertEqual(gateway.effective_c02_version(model, "ANC-P1", fx.at(-7 * 3600 * 10 ** 6)).status, "NONE")
        self.assertEqual(gateway.effective_c02_version(model, "ANC-NOT-THERE", fx.ATTEMPT_AT).status, "NONE")

    def test_the_commit_check_and_the_validator_ask_it(self):
        model = two_current()
        with spying_on("effective_c02_version", gateway) as spy:
            fx.decide(model)
        self.assertTrue(spy.called, "the commit check judges what a version rests on without the canonical function")
        with spying_on("effective_c02_version", gateway) as spy:
            semantics.check_lifecycle(model)
        self.assertTrue(spy.called, "the lifecycle check finds conflicts without the canonical function")

    def test_the_precondition_evidence_check_asks_it(self):
        model = two_current()
        record = model.get("C02", fx.MATCH_ID, "v1")
        with spying_on("effective_c02_version", gateway) as spy:
            gateway.usable_at(record, fx.ATTEMPT_AT, model)
        self.assertTrue(spy.called)

    def test_the_reason_for_a_version_whose_time_cannot_be_read_names_it_or_each_of_them(self):
        rows = {row["id"]: row for row in mx.rows("effective_version")}
        for row_id, text in (("D28", "version v2 of ANC-P1"), ("D29", "each of the versions v2, v3 of ANC-P1")):
            with self.subTest(row_id):
                reasons = [r.message for r in fx.decide(mx.version_model(rows[row_id])).reasons if r.code == "EVIDENCE_TIME_UNKNOWN"]
                self.assertEqual(len(reasons), 1)
                self.assertIn("a time of %s (its admission, its ingestion or its lifecycle) is missing or cannot be compared exactly" % text, reasons[0])

    def test_the_names_that_take_part_in_an_ambiguity_of_order(self):
        """Names that share a place are ambiguous with one another and with nothing else, a name with no number is a partner of every name, and one name, or none, needs no order."""
        for names, expected in (([], []), (["v1"], []), (["latest"], []), (["v1", "v1"], []), (["v1", "v2"], []), (["v1", "v01"], ["v01", "v1"]), (["v1", "v01", "v2"], ["v01", "v1"]), (["v2", "v02", "v1"], ["v02", "v2"]),
                                (["latest", "v1"], ["latest", "v1"]), (["latest", "v1", "v2"], ["latest", "v1", "v2"])):
            with self.subTest(names=names):
                self.assertEqual(model_module.ambiguous_versions(names), expected)

    def test_a_stub_that_says_one_version_stands_removes_the_conflict_in_both_components(self):
        """The conflict is found by the canonical function and by nothing that consumers kept for themselves."""
        model = two_current()
        self.assertEqual(fx.outcome(fx.decide(model))[0], "BLOCK")
        self.assertIn("LIFE008", {f.code for f in semantics.check_lifecycle(model)})

        def one(model_, record_id, at=None):
            return gateway.EffectiveVersion("ONE", ("v1",), ())
        with replacing("effective_c02_version", gateway, one):
            self.assertEqual(fx.outcome(fx.decide(model)), ("ALLOW", []))
            self.assertNotIn("LIFE008", {f.code for f in semantics.check_lifecycle(model)})

    def test_a_stub_that_says_conflict_blocks_a_record_that_has_one_version(self):
        scenario = fx.release_scenario()
        fx.node(scenario, "ANC-P1", "v1", kind="leaf")
        fx.node(scenario, fx.MATCH_ID, "v1", parents=[("ANC-P1", "v1")])
        model = scenario.model()
        self.assertEqual(fx.outcome(fx.decide(model)), ("ALLOW", []))

        def conflict(model_, record_id, at=None):
            return gateway.EffectiveVersion("CONFLICT", ("v1", "v2"), ()) if record_id == "ANC-P1" else gateway.EffectiveVersion("ONE", (), ())
        with replacing("effective_c02_version", gateway, conflict):
            self.assertEqual(fx.outcome(fx.decide(model))[0], "BLOCK")

    def test_the_answer_changes_only_at_the_times_the_canonical_module_lists(self):
        """`c02_change_times` lists every instant at which a conflict can start or end, and the validator asks the canonical function at each of them. If the answer could change between two of them, a conflict could be missed:
        so the answer is the same from one listed time up to the next, for every row of the matrix."""
        def answer(model, moment):
            found = gateway.effective_c02_version(model, "ANC-P1", moment)
            return (found.status, found.versions, found.unreadable)
        one_microsecond = timedelta(microseconds=1)
        for row in mx.rows("effective_version"):
            with self.subTest(row["id"]):
                model = mx.version_model(row)
                times = gateway.c02_change_times(model, "ANC-P1")
                self.assertEqual(times, sorted(set(times)), "earliest first, and each time once")
                for earlier, later in zip(times, times[1:]):
                    for moment in (earlier + one_microsecond, later - one_microsecond):
                        if earlier <= moment < later:
                            self.assertEqual(answer(model, moment), answer(model, earlier), "the answer changed between %s and %s" % (earlier, later))
                if times:
                    self.assertEqual(answer(model, None), answer(model, times[-1]), "after the last listed time the answer is the answer as the records now stand")

    def test_the_version_that_stands_does_not_depend_on_the_order_the_records_are_given_in(self):
        scenario = fx.release_scenario()
        fx.node(scenario, "ANC-P1", "v1", kind="leaf")
        fx.node(scenario, "ANC-P1", "v2", kind="leaf", admitted=fx.at(-3600 * 10 ** 6))
        fx.node(scenario, fx.MATCH_ID, "v1", parents=[("ANC-P1", "v1")])
        forward, backward = scenario.model(), scenario.model(order="reversed")
        for moment in (fx.at(-7 * 3600 * 10 ** 6), fx.at(-2 * 3600 * 10 ** 6), fx.ATTEMPT_AT):
            first = gateway.effective_c02_version(forward, "ANC-P1", moment)
            second = gateway.effective_c02_version(backward, "ANC-P1", moment)
            self.assertEqual((first.status, first.versions, first.unreadable), (second.status, second.versions, second.unreadable))

    def test_a_conflict_at_an_instant_that_no_utc_date_can_hold_is_reported_with_the_instant_as_written(self):
        """The schema accepts these times, and a UTC calendar cannot hold them (an offset moves the last day of year 9999 past its end, and the first day of year 1 before its start): the finding is made and names the
        instant as it was written, and nothing raises."""
        for text in ("9999-12-31T23:59:59-23:59", "9999-12-31T23:59:59.999999-23:59", "0001-01-01T00:00:00+23:59"):
            with self.subTest(text):
                scenario = fx.Scenario()
                for version in ("v1", "v2"):
                    fx.node(scenario, "ANC-X", version, kind="leaf", admitted_text=text, ingested_text=text, effective_text=text)
                found = [f for f in semantics.check_lifecycle(scenario.model()) if f.code == "LIFE008"]
                self.assertEqual(len(found), 2)
                self.assertTrue(all(text in f.message for f in found), [f.message for f in found])

    def test_a_year_before_1000_is_written_with_four_digits_on_every_platform(self):
        """The text of an instant is parsed by `parse_time` again, so it is zero-padded without `strftime`, whose `%Y` does not pad a year before 1000 everywhere."""
        for text in ("0001-01-01T12:00:00Z", "0999-12-31T23:59:59.000001Z"):
            with self.subTest(text):
                self.assertEqual(semantics._instant_text(gateway.parse_time(text)), text)
                self.assertIsNotNone(gateway.parse_time(semantics._instant_text(gateway.parse_time(text))))

    def test_as_the_records_now_stand_is_after_every_time_they_state_even_one_that_no_utc_date_can_hold(self):
        """A conflict among versions whose times lie beyond the last UTC date is a conflict as the records now stand, so a current record that rests on one of them is reported (LIFE002) as it is for any other time. The
        latest time that a record can state is the last microsecond of year 9999 (written with the offset that moves it past its end): nothing is added to the latest time, which has no successor."""
        for text in ("9999-12-31T23:59:59-23:59", "9999-12-31T23:59:59.999999-23:59"):
            with self.subTest(text):
                scenario = fx.Scenario()
                for version in ("v1", "v2"):
                    fx.node(scenario, "ANC-X", version, kind="leaf", admitted_text=text, ingested_text=text, effective_text=text)
                fx.node(scenario, "ANC-CHILD", "v1", parents=[("ANC-X", "v1")], kind="derived", admitted_text=text, ingested_text=text, effective_text=text)
                model = scenario.model()
                self.assertEqual(gateway.effective_c02_version(model, "ANC-X", gateway.parse_time(text)).status, "CONFLICT")
                self.assertEqual(gateway.effective_c02_version(model, "ANC-X").status, "CONFLICT", "the answer as the records now stand is the answer at the latest time they state")
                found = {(f.code, f.file.replace("\\", "/").rsplit("/", 1)[-1]) for f in semantics.check_lifecycle(model)}
                self.assertIn(("LIFE002", "c02-ANC-CHILD-v1.json"), found)
                self.assertEqual({code for code, name in found if name.startswith("c02-ANC-X-")}, {"LIFE008"})


class NothingFollowsTheOrderOfASet(unittest.TestCase):
    """A set of strings is iterated in an order that depends on PYTHONHASHSEED. A finding that lists what a set holds, or a list of findings that follows a set of record ids, would differ from one run to the next
    without any change in the records. The state of invariant_hashseed.py makes the checks list four records that are in conflict (LIFE008), four reviews that do not qualify (one ROLE004 that names the four reasons)
    and three origins that two inferences share (COR002 names them): it is answered under eight seeds, and the answers are the same, and in the order of identity."""

    SEEDS = (0, 1, 2, 3, 4, 5, 6, 7)

    @classmethod
    def setUpClass(cls):
        script = str(Path(__file__).resolve().parent / "invariant_hashseed.py")
        running = {seed: subprocess.Popen([sys.executable, script], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", env=dict(os.environ, PYTHONHASHSEED=str(seed))) for seed in cls.SEEDS}
        cls.answers = {}
        for seed, process in running.items():
            out, err = process.communicate()
            if process.returncode:
                raise AssertionError("the state could not be answered under PYTHONHASHSEED=%d: %s" % (seed, err[-800:]))
            cls.answers[seed] = out

    def found(self):
        return json.loads(self.answers[self.SEEDS[0]])["findings"]

    def test_the_answer_is_the_same_under_every_seed(self):
        self.assertEqual(len(set(self.answers.values())), 1, "the findings, or the order of what they list, depend on the hash seed")

    def test_the_names_that_take_part_in_an_ambiguity_of_order_are_in_the_order_of_the_names(self):
        answer = json.loads(self.answers[self.SEEDS[0]])
        self.assertEqual(answer["ambiguous"], ["v0001", "v001", "v01", "v1"])
        self.assertEqual([name for name, why in answer["problems"]], ["v0001", "v001", "v01", "v1"])
        self.assertEqual(answer["unnumbered"], sorted(["v1", "v01", "v001", "v0001", "latest", "next", "draft", "final", "tip", "head"]), "a name with no number is a partner of every name, and they are listed in the order of the names")

    def test_the_records_in_conflict_are_in_the_order_of_their_identity(self):
        files = [name for code, name, location, message in self.found() if code == "LIFE008"]
        self.assertEqual(files, ["c02-ANC-Q%d-v%d.json" % (record, version) for record in (1, 2, 3, 4) for version in (1, 2)])

    def test_the_reasons_that_a_review_does_not_qualify_are_in_the_order_of_their_text(self):
        message = next(message for code, name, location, message in self.found() if code == "ROLE004")
        reasons = message.split("the packet it rests on; ", 1)[1].split("; ")
        self.assertEqual(len(reasons), 4)
        self.assertEqual(reasons, sorted(reasons))

    def test_the_origins_that_two_inferences_share_are_in_the_order_of_their_names(self):
        messages = {message for code, name, location, message in self.found() if code == "COR002"}
        self.assertEqual(len(messages), 1)
        self.assertIn("rest on the same origin (GR-5521 v1, INV-2026-0417 v1, PO-77231 v1);", messages.pop())


if __name__ == "__main__":
    unittest.main()
