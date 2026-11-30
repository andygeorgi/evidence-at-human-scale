"""The rows of the invariant matrices, run: each row builds a state from the stored examples and asks the checks about it.

`run_*` returns what the checks answer, as plain data, for any code that has the functions it asks (a function that does not exist yet answers None, and `MISSING` names those that were asked for). The matrices
state a contract in prose and in rows; a row that is a permutation of another (the parents, the records, the log or the effects in another order) has no expectation of its own: it must answer exactly as the
row it permutes, with the entries of a reversed log reversed.
"""
import copy
import json
from pathlib import Path

import support  # noqa: F401  (puts scripts/ on the path)

import invariant_fixtures as fx
import invariant_oracles as oracle
from eahs import gateway, semantics
from eahs.gateway import parse_time

MATRICES = Path(__file__).resolve().parent / "invariants"
NAMES = ("ancestry", "exact_quantity", "review_chronology", "effective_version")
#: The canonical functions the rows ask for, by where they live. A run on code that lacks one reports it here: a missing function is not a behavior.
CANONICAL = {"effective_c02_version": gateway, "resolve_declared_ancestry": gateway, "exact_quantity": gateway, "qualifying_review": semantics}
MISSING = sorted(name for name, module in CANONICAL.items() if not hasattr(module, name))


def load(name):
    return json.loads((MATRICES / (name + ".json")).read_text(encoding="utf-8"))


def rows(name):
    """The rows of a matrix. A row with `permutation_of` takes the case of the row it permutes, except its own id, description and transform; the entries of a reversed log are reversed."""
    matrix = load(name)
    by_id = {row["id"]: row for row in matrix["rows"] if "permutation_of" not in row}
    out = []
    for row in matrix["rows"]:
        if "permutation_of" in row:
            base = copy.deepcopy(by_id[row["permutation_of"]])
            base.update(id=row["id"], case=row["case"], permutation_of=row["permutation_of"], transform=row["transform"])
            if row["transform"].get("reverse_log") and "entries" in base.get("expect", {}):
                base["expect"]["entries"] = list(reversed(base["expect"]["entries"]))
            out.append(base)
        else:
            out.append(row)
    return out


def codes_of(findings):
    return sorted({f.code for f in findings})


HOUR = 3600 * 10 ** 6
DEFAULT_ADMITTED = -6 * HOUR


# ---------------------------------------------------------------------- A. ancestry
def _key(name):
    """('P1' -> ANC-P1 v1), ('P1@v2' -> ANC-P1 v2), ('R' -> the cited record), ('R@v2' -> the cited record at v2)."""
    base, _, version = name.partition("@")
    return (fx.MATCH_ID if base == "R" else "ANC-" + base), version or "v1"


def canonical(name):
    """The name of a node, with the first version written without its version: `P1@v1` is `P1` (the same record and version), whichever way a row writes it."""
    base, _, version = name.partition("@")
    return base if version in ("", "v1") else name


def canonical_nodes(row):
    """The nodes of a row under their canonical names, each with its parents under theirs. Two nodes that are one record and version once written canonically are a fault of the row."""
    nodes = {}
    for name, spec in row["nodes"].items():
        if canonical(name) in nodes:
            raise ValueError("the nodes %r and %r are the same record and version" % (name, canonical(name)))
        nodes[canonical(name)] = dict(spec, parents=[canonical(p) for p in spec.get("parents", [])])
    return nodes


def ancestry_model(row):
    transform = row.get("transform", {})
    scenario = fx.release_scenario()
    for name, spec in canonical_nodes(row).items():
        record_id, version = _key(name)
        parents = [_key(p) for p in spec.get("parents", [])]
        if transform.get("reverse_parents"):
            parents.reverse()
        derived = name.partition("@")[0] == "R" or bool(parents)
        fx.node(scenario, record_id, version, parents=parents, kind="derived" if derived else "leaf",
                admitted=fx.at(spec.get("admitted_us", DEFAULT_ADMITTED)), state=spec.get("state", "current"),
                effective=fx.at(spec["effective_us"]) if "effective_us" in spec else None,
                replacement=_key(canonical(spec["replacement"])) if "replacement" in spec else None,
                producer="producer:ledger-check" if spec.get("outside_records") else None,
                admitted_text=spec.get("admitted_text"), ingested_text=spec.get("ingested_text"), effective_text=spec.get("effective_text"), admission_status=spec.get("admission_status"))
        key = ("C02", record_id, version)
        if spec.get("extra_raw"):
            scenario.edit(key, lambda d, raw=spec["extra_raw"]: d["lineage"]["parent_references"].extend(copy.deepcopy(raw)))
        if spec.get("damage") == "not_a_list":
            scenario.edit(key, lambda d: d["lineage"].__setitem__("parent_references", {"damaged": True}))
        if spec.get("damage") == "absent":
            scenario.edit(key, lambda d: d["lineage"].pop("parent_references"))
    return scenario.model(order="reversed" if transform.get("reverse_model") else None)


def run_ancestry(row):
    model = ancestry_model(row)
    out = {"gateway": list(fx.outcome(fx.decide(model)))}
    out["eligible"] = gateway.usable_at(model.get("C02", fx.MATCH_ID, "v1"), fx.ATTEMPT_AT, model)
    if not row.get("gateway_only"):
        out["validator"] = codes_of(semantics.run_all(model))
    return out


def oracle_nodes(row):
    """The nodes of a row in the terms of the oracle (microseconds, canonical names). A declaration that cannot be read (extra raw parents, a list that is damaged) is `unreadable`: one unresolved
    declaration, while the parents that can be read stay. A time whose stored text cannot be compared exactly (`admitted_text`, `ingested_text`, `effective_text`) is `*_unreadable`."""
    nodes = {}
    for name, spec in canonical_nodes(row).items():
        entry = {"parents": list(spec.get("parents", []))}
        if "admitted_us" in spec:
            entry["admitted"] = spec["admitted_us"]
        if "effective_us" in spec:
            entry["effective"] = spec["effective_us"]
        if "state" in spec:
            entry["state"] = spec["state"]
        if spec.get("extra_raw") or "damage" in spec:
            entry["unreadable"] = True
        for clock in ("admitted", "ingested", "effective"):
            if clock + "_text" in spec:
                entry[clock + "_unreadable"] = True
        if "admission_status" in spec:
            entry["status"] = spec["admission_status"]
        nodes[name] = entry
    return nodes


# ---------------------------------------------------------------------- D. versions
def version_model(row):
    """The record ANC-P1 in the versions of the row, and R (M3W-ANC v1, derived) that declares the version `cited` as its parent.

    A version is {v, state, admitted_us, ingested_us, effective_us, replacement, admission_status, admitted_text, effective_text}; the times are microseconds from the attempt, and the texts store a time that
    cannot be read. By default a version is admitted and ingested six hours before the attempt and current from then.
    """
    transform = row.get("transform", {})
    scenario = fx.release_scenario()
    for v in row["versions"]:
        fx.node(scenario, "ANC-P1", v["v"], kind="leaf", admitted=fx.at(v.get("admitted_us", DEFAULT_ADMITTED)), state=v.get("state", "current"),
                effective=fx.at(v["effective_us"]) if "effective_us" in v else None, replacement=("ANC-P1", v["replacement"]) if v.get("replacement") else None,
                effective_text=v.get("effective_text"), admitted_text=v.get("admitted_text"), ingested_text=v.get("ingested_text"), admission_status=v.get("admission_status"),
                ingested=fx.at(v["ingested_us"]) if "ingested_us" in v else None)
    fx.node(scenario, fx.MATCH_ID, "v1", parents=[("ANC-P1", row["cited"])], admitted=fx.at(row.get("r_admitted_us", DEFAULT_ADMITTED)))
    return scenario.model(order="reversed" if transform.get("reverse_model") else None)


def oracle_versions(row):
    """The versions of a row in the terms of the oracle: every time in microseconds, or None where the text cannot be read; each clock is its own."""
    out = []
    for v in row["versions"]:
        admitted = None if "admitted_text" in v else v.get("admitted_us", DEFAULT_ADMITTED)
        ingested = None if "ingested_text" in v else v.get("ingested_us", v.get("admitted_us", DEFAULT_ADMITTED))
        out.append({"v": v["v"], "state": v.get("state", "current"), "admitted": admitted, "ingested": ingested, "status": v.get("admission_status", "admitted"),
                    "effective": None if "effective_text" in v else v.get("effective_us", v.get("admitted_us", DEFAULT_ADMITTED))})
    return out


def query(model, at_us):
    """The answer of the canonical function for ANC-P1 at an instant, as plain data (None where the function does not exist)."""
    function = getattr(gateway, "effective_c02_version", None)
    if function is None:
        return None
    result = function(model, "ANC-P1", fx.at(at_us))
    return {"status": result.status, "versions": list(result.versions), "unreadable": list(result.unreadable)}


def run_versions(row):
    model = version_model(row)
    out = {"queries": [query(model, q["at_us"]) for q in row.get("queries", [])], "validator": codes_of(semantics.run_all(model))}
    if "gateway" in row.get("expect", {}):
        out["gateway"] = list(fx.outcome(fx.decide(model)))
    return out


# ---------------------------------------------------------------------- C. the review
AS_OF = parse_time("2026-11-23T14:10:00Z")
PACKET, APPROVAL = ("C04", "PKT-0417", "v2"), fx.APPROVAL
ACTORS = {"owner": "person:ap-controller-01", "requestor": "person:ap-analyst-02", "owner_case": "person:AP-Controller-01"}
ROLE_CODES = ("ROLE003", "ROLE004", "ROLE009")


def review_model(row):
    """The scenario of a row: the stored log keeps its row for the first packet (the first approval needs it) and gets the rows of the matrix for the second.

    A log item says when it was made as `at_us` (a time written with `spelling`) or as a stored text, `time_text`, that denotes `reads_as_us` when it can be read at all. `approval_text` stores the issuance
    time of the approval as a text that cannot be read; `as_of_text` stores the as-of time of the packet as a text that denotes `as_of_reads_us` when it can be read at all. The packet is invalidated at
    `history_us`, or, with `history: "reviewed"`, is marked reviewed by the Decision Owner at `history_review_us` (the log is the registry's, and has the rows of `log` only). With `together: false` the
    registry no longer lets one person hold the Decision Owner and approver roles.
    """
    transform = row.get("transform", {})
    entries = []
    for item in row["log"]:
        when = item["time_text"] if "time_text" in item else fx.iso(fx.at(item["at_us"], AS_OF), item.get("spelling", "Z"))
        entries.append({"packet": item.get("packet", "PKT-0417 v2"), "action": item.get("action", "reviewed"), "actor": ACTORS[item.get("actor", "owner")], "time": when})
    if transform.get("reverse_log"):
        entries.reverse()
    scenario = fx.Scenario()
    kept = [e for e in scenario.registry.raw["accountability"]["review_log"] if e["packet"] == "PKT-0417 v1"]

    def registry(raw):
        raw["accountability"]["review_log"] = kept + entries
        if row.get("together") is False:
            raw["accountability"]["may_hold_together"] = []
    scenario.registry_edit(registry, check=False)
    issued = row.get("approval_text") or fx.iso(fx.at(row["approval_us"], AS_OF), row.get("approval_spelling", "Z"))
    scenario.edit(APPROVAL, lambda d: d["identity_principals"].__setitem__("issuance_time", issued))

    def changed(d):
        history = d["review_version_history"]
        if row.get("history") == "reviewed":
            history["state"] = "reviewed"
            history["actor"] = {"state": "known", "value": ACTORS["owner"]}
            history["time"] = {"state": "known", "value": fx.iso(fx.at(row.get("history_review_us", 1800 * 10 ** 6), AS_OF))}
        else:
            history["state"] = "invalidated"
            history["actor"] = {"state": "known", "value": "workload:lineage-service"}
            history["time"] = {"state": "known", "value": fx.iso(fx.at(row.get("history_us", 3 * HOUR), AS_OF))}
        if "as_of_text" in row:
            d["decision_context_as_of"]["as_of"] = row["as_of_text"]
    scenario.edit(PACKET, changed)
    return scenario.model(), entries


def run_review(row):
    model, entries = review_model(row)
    approval, packet = model.get(*APPROVAL), model.get(*PACKET)

    def about_this(finding):
        return finding.file in (approval.file, packet.file)
    found = [f for f in semantics.check_accountability(model) if about_this(f)]
    out = {"role": sorted({f.code for f in found if f.code in ROLE_CODES}), "lifecycle": sorted({f.code for f in semantics.check_lifecycle(model) if f.code == "LIFE005" and about_this(f)})}
    function = getattr(semantics, "qualifying_review", None)
    owners = {ACTORS["owner"]}
    out["entries"] = None if function is None else [bool(function(packet, entry, approval, owners).qualifies) for entry in entries]
    return out


def oracle_review(row):
    """What the oracle says about each log entry of a row (its own list, in the order the row gives them, reversed for a reverse_log transform)."""
    issued = None if "approval_text" in row else row["approval_us"]
    as_of = (row.get("as_of_reads_us") if "as_of_text" in row else 0)
    verdicts = []
    for item in row["log"]:
        review = item.get("reads_as_us") if "time_text" in item else item["at_us"]
        eligible = item.get("packet", "PKT-0417 v2") == "PKT-0417 v2" and item.get("action", "reviewed") == "reviewed" and item.get("actor", "owner") == "owner"
        verdicts.append(eligible and oracle.review_qualifies(as_of, review, issued))
    if row.get("transform", {}).get("reverse_log"):
        verdicts.reverse()
    return verdicts


# ---------------------------------------------------------------------- B. the quantity
OTHER_GRANT = "GRT-OTHER-HOLD"


def quantity_model(row):
    """The scenario of a row: the earlier attempt as a receipt with the row's effects (and `later_versions` of that receipt), and, for `also`, more receipts, each with its own outcome and times (the first
    receipt's by default): of the same attempt when same_attempt, otherwise `copies` attempts of their own.

    `other_grant` binds the earlier attempt (the receipts of `also` too, or those alone when `also` says it) to a copy of the grant under another id; `cap2` adds a second accounting scope with its own
    limit, in the grant itself or, with `newer_grant`, only in a version v2 of it under which the new hold is judged (a receipt cites v1 unless it says `grant_version: 2`); a flow `equality` is not a
    ledger row at all: a precondition compares a number of the evidence (or of the target) with a number of its rule, and a flow `freshness` compares the age of a record with a limit in hours (`run_freshness`). The transform `reverse_effects` reverses the list of effects of every version of every
    receipt on its own: a row whose versions give an effect an id of its own keeps each effect, and a row whose effects have no id (their place is their id) has one version only.
    """
    transform = row.get("transform", {})
    if row["flow"] == "equality":
        return fx.equality_scenario(row["payload"], row["equals"], via=row.get("via", "evidence")).model()

    def placed(effects):
        effects = list(effects)
        if transform.get("reverse_effects"):
            effects.reverse()
        return effects

    def versions_of(description):
        return [dict(version, effects=placed(version["effects"])) for version in description.get("later_versions", [])]
    flow, prior = row["flow"], row["prior"]
    scenario = fx.Scenario()
    fx.set_cap(scenario, flow, row["cap"])
    newer = None
    if "cap2" in row:
        if row.get("newer_grant"):
            newer = fx.newer_grant(scenario, flow, row["cap2"])
        else:
            fx.add_scope(scenario, flow, row["cap2"])
    also = row.get("also")
    other = fx.other_grant(scenario, flow, OTHER_GRANT, row.get("other_scope")) if row.get("other_grant") or (also and also.get("other_grant")) else None

    def cited(is_other, version):
        if is_other and version != 1:
            raise ValueError("another grant has no version %s here: a receipt under it cites its only version" % version)
        return other if is_other else (newer if version == 2 else None)
    fx.add_prior_receipt(scenario, flow, placed(prior["effects"]), outcome=prior.get("outcome", "completed_verified"), observed=prior.get("observed"), verified=prior.get("verified"),
                         grant=cited(row.get("other_grant"), prior.get("grant_version", 1)), later_versions=versions_of(prior))
    if also:
        for copy_number in range(also.get("copies", 1)):
            name = also["name"] if also.get("copies", 1) == 1 else "%s-%d" % (also["name"], copy_number)
            fx.add_prior_receipt(scenario, flow, placed(also["effects"]), outcome=also.get("outcome", prior.get("outcome", "completed_verified")), observed=also.get("observed", prior.get("observed")),
                                 verified=also.get("verified", prior.get("verified")), name=name, attempt="PRIOR" if also.get("same_attempt") else None,
                                 grant=cited(row.get("other_grant") or also.get("other_grant"), also.get("grant_version", 1)), later_versions=versions_of(also))
    return scenario.model()


def run_freshness(row):
    """The age of a record against its limit, judged where the row says (`via`): the decision of the commit check (the policy of the record, or the rule of a precondition), or the stale labels that the
    validator finds unjustified (MISS003). The transform `limit` writes the limit another way (24.0 for 24). A row that is `in_memory` states the limit of the rule as a value that the registry would refuse
    when it is read (a string, a boolean, infinity), and gives it to the commit check in a model built in memory."""
    limit = row.get("transform", {}).get("limit", row["limit"])
    if row.get("in_memory"):
        model = fx.with_rule_limit(fx.freshness_scenario("24", row["age_us"], row["via"]).model(), fx.number(limit))
    else:
        model = fx.freshness_scenario(limit, row["age_us"], row["via"]).model()
    if row["via"] == "label":
        return {"codes": sorted({f.code for f in semantics.check_missingness(model) if f.code == "MISS003"})}
    kind, codes = fx.outcome(fx.decide(model))
    return {"decision": kind, "codes": codes}


def run_quantity(row):
    if row["flow"] == "freshness":
        return run_freshness(row)
    model = quantity_model(row)
    if row["flow"] == "equality":
        kind, codes = fx.outcome(fx.decide(model))
        return {"decision": kind, "codes": codes}
    spec = fx.FLOWS[row["flow"]]
    judged_under = (spec["grant"][0], spec["grant"][1], "v2") if row.get("newer_grant") else spec["grant"]
    decision = fx.decide(model, spec["at"], spec["proposal"], judged_under)
    entry = fx.ledger_entry(model, row["flow"], grant_id=OTHER_GRANT if row.get("other_grant") else None)
    kind, codes = fx.outcome(decision)
    return {"decision": kind, "codes": codes, "entry": None if entry is None else fx.exact_text(entry.quantity), "state": None if entry is None else entry.state}


def compare(actual, expect):
    """The parts of `actual` that differ from `expect`, over the keys that `expect` names: {key: (actual, expected)}."""
    return {key: (actual.get(key), value) for key, value in expect.items() if actual.get(key) != value}
