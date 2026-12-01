"""Fixtures for the invariant tests: the stored example set, changed in memory or on disk, never in the repository.

A `Scenario` starts from the stored examples and changes copies of what it needs: an evidence record, a receipt, a review time, a grant. It gives the result as a `Model` (for the checks that
take one) or writes a folder (for the command that reads one). Nothing here knows how a check decides; it builds states and asks.

The evidence chain used by the ancestry and version tests stands in for the release attempt of the stored examples (the corrected release under its exact approval at 16:00:05): the proposal and
the grant cite one derived record, `M3W-ANC`, in place of the three-way match, and the match precondition reads that record. With every part current and available the attempt is allowed.
"""
import copy
import json
import shutil
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import support  # noqa: F401  (puts scripts/ on the path)

from eahs.gateway import attempt_receipt_ids, evaluate_commit, ledger_from_receipts, parse_time, ts
from eahs.model import Instance, Model

REPO = support.REPO
EXAMPLES = support.EXAMPLES

#: The attempt every gateway test judges unless it names another: the corrected release (ACT-REL-0417 v2) under its exact approval (GRT-APPR-0417-B v1) at the 16:00 run.
RELEASE = ("C05", "ACT-REL-0417", "v2")
APPROVAL = ("C06", "GRT-APPR-0417-B", "v1")
ATTEMPT = "2026-11-23T16:00:05Z"
ATTEMPT_AT = parse_time(ATTEMPT)
UTC = timezone.utc

#: The stored records the evidence chain is copied from: a derived finding with a payload (the match) and a source assertion (a leaf).
DERIVED_SOURCE = ("C02", "M3W-0417", "v2")
LEAF_SOURCE = ("C02", "PO-77231", "v1")
MATCH_ID = "M3W-ANC"


def iso(moment, spelling="Z"):
    """An RFC 3339 text of an instant. `spelling` writes the same instant another way: "Z", "+00:00", "+01:00", "-05:30" (all name one instant)."""
    if spelling == "Z":
        offset = timedelta(0)
    else:
        sign = -1 if spelling[0] == "-" else 1
        offset = sign * timedelta(hours=int(spelling[1:3]), minutes=int(spelling[4:6]))
    local = (moment + offset).replace(tzinfo=None)
    fraction = ".%06d" % local.microsecond if local.microsecond else ""
    zone = "Z" if spelling == "Z" else spelling
    return local.strftime("%Y-%m-%dT%H:%M:%S") + fraction + zone


def at(offset_us=0, base=ATTEMPT_AT):
    """The instant `offset_us` microseconds from `base` (the attempt by default)."""
    return base + timedelta(microseconds=offset_us)


class Scenario:
    """The example set with changes. Every method returns the scenario, so changes chain; nothing is shared with the stored examples that has been changed."""

    def __init__(self):
        base = support.example_model()
        self.instances = dict(base.instances)
        self.registry = base.registry
        self.root = base.root
        self.extra_files = {}
        self.stored = set(base.instances)

    # ------------------------------------------------------------------ changes
    def copy_data(self, key):
        return copy.deepcopy(self.instances[key].data)

    def edit(self, key, change):
        """Apply `change(data)` to a copy of the record `key` and keep the copy."""
        old = self.instances[key]
        data = copy.deepcopy(old.data)
        change(data)
        self.instances[key] = Instance(old.contract, old.id, old.version, data, old.path)
        return self

    def add(self, key, data, like=None):
        """Add the record `key` with this data. `like` names the stored record whose file name it borrows (a folder and a style), so that findings can name a file."""
        source = self.instances[like] if like else None
        path = (source.path.with_name("%s-%s-%s.json" % (key[0].lower(), key[1], key[2])) if source else Path(EXAMPLES / ("99-synthetic/%s-%s-%s.json" % (key[0].lower(), key[1], key[2]))))
        self.instances[key] = Instance(key[0], key[1], key[2], data, path)
        return self

    def remove(self, key):
        self.instances.pop(key)
        return self

    def registry_edit(self, change, check=True):
        """Apply `change(raw)` to a copy of the registry as the model reads it, and read the copy again.

        With `check=False` the copy is not held to the shape the registry loader demands (a review time finer than a microsecond, which the command refuses at load), so that a check that
        receives such a registry from a caller can be asked what it does with it.
        """
        from dataclasses import replace
        from eahs.model import registry_from_dict
        raw = copy.deepcopy(self.registry.raw)
        change(raw)
        if check:
            self.registry = registry_from_dict(raw)
        else:
            self.registry = replace(self.registry, raw=raw, accountability=raw.get("accountability", {}))
        return self

    # ------------------------------------------------------------------ results
    def model(self, order=None):
        """The model. `order` is "reversed" or a list of keys: the order in which the records were read, which no check may depend on."""
        keys = list(self.instances)
        if order == "reversed":
            keys.reverse()
        elif isinstance(order, (list, tuple)):
            keys = [k for k in order if k in self.instances] + [k for k in keys if k not in order]
        return Model({k: self.instances[k] for k in keys}, self.registry, self.root)

    def write(self, folder, order=None, rewrite=None, keep_scenarios=False):
        """Write the scenario as a folder of JSON files that the command reads (the stored files that are not contract instances are copied as they are).

        The records the scenario added are written to numbered folders below 99-synthetic, one each, so that the order in which the command reads them is the order of the folders: the order the
        records were added in, or, with `order="reversed"`, the opposite. `rewrite` maps a key to a function that changes the text of that record's file (another way of writing a number, for
        one). The stored scenario files are left out unless `keep_scenarios` is true: they replay the stored receipts, which a scenario may have removed.
        """
        folder = Path(folder)
        if folder.exists():
            shutil.rmtree(folder)
        shutil.copytree(EXAMPLES, folder, ignore=shutil.ignore_patterns("*.md"))
        for old in list(folder.rglob("c0*.json")):
            old.unlink()
        if not keep_scenarios:
            for old in list(folder.rglob("gateway-scenarios.json")):
                old.unlink()
        added = [key for key in self.instances if key not in self.stored]
        if order == "reversed":
            added.reverse()
        folders = {key: "%03d" % index for index, key in enumerate(added)}
        for key, inst in self.instances.items():
            if key in folders:
                target = folder / "99-synthetic" / folders[key] / ("%s-%s-%s.json" % (key[0].lower(), key[1], key[2]))
            else:
                target = folder / inst.path.relative_to(EXAMPLES)
            target.parent.mkdir(parents=True, exist_ok=True)
            text = json.dumps(inst.data, indent=1, ensure_ascii=False)
            if rewrite and key in rewrite:
                text = rewrite[key](text)
            target.write_text(text, encoding="utf-8")
        (folder / "registry.json").write_text(json.dumps(self.registry.raw, indent=1, ensure_ascii=False), encoding="utf-8")
        return folder


# ---------------------------------------------------------------------- the evidence chain
def _admission(data, admitted, ingested=None):
    """The record becomes available at `admitted` (an instant): its admission, and its ingestion at `ingested` (when it was admitted by default)."""
    data["producer_admission"]["admission_time"] = iso(admitted)
    data["times"]["ingestion"] = iso(admitted if ingested is None else ingested)


def _lifecycle(data, state, effective, replacement=None):
    data["lifecycle"] = {"state": state, "effective_time": iso(effective), "reason": "Set by a test."}
    if replacement:
        data["lifecycle"]["replacement_reference"] = {"record_id": replacement[0], "version": replacement[1]}


EARLY = at(-6 * 3600 * 10 ** 6)   # six hours before the attempt: long admitted, long current


def node(scenario, record_id, version="v1", parents=(), kind=None, admitted=EARLY, state="current", effective=None, replacement=None, payload_result="PASS", producer=None, effective_text=None, admitted_text=None,
         ingested=None, ingested_text=None, admission_status=None):
    """Add the record `record_id` `version` to the scenario.

    `parents` are (record id, version) pairs it declares (they need not exist). `kind` is "derived" (a copy of the stored three-way match: a deterministic finding with a payload) or "leaf" (a copy of
    a stored source assertion); it defaults to derived where there are parents. It is admitted at `admitted` (and ingested then, unless `ingested` says another time) and, in `state`, has taken effect at
    `effective` (by default when it was admitted). `admission_status` is the status of its admission when that is not "admitted".
    `producer` names the producer of the record (a producer registered as computing outside the records needs no parents). `effective_text`, `admitted_text` and `ingested_text` set the stored text of
    that time as it is, for a time that cannot be read; each clock is its own.
    """
    kind = kind or ("derived" if parents else "leaf")
    data = scenario.copy_data(DERIVED_SOURCE if kind == "derived" else LEAF_SOURCE)
    data["identity_schema"]["record_id"], data["identity_schema"]["version"] = record_id, version
    data["lineage"]["parent_references"] = [{"record_id": pid, "version": pv} for pid, pv in parents]
    data["lineage"]["typed_relationships"] = []
    _admission(data, admitted, ingested)
    _lifecycle(data, state, admitted if effective is None else effective, replacement)
    if effective_text is not None:
        data["lifecycle"]["effective_time"] = effective_text
    if admitted_text is not None:
        data["producer_admission"]["admission_time"] = admitted_text
    if ingested_text is not None:
        data["times"]["ingestion"] = ingested_text
    if admission_status is not None:
        data["producer_admission"]["admission_status"] = admission_status
    if producer:
        data["producer_admission"]["producer_id"] = producer
    if kind == "derived":
        data["content"]["payload"]["value"]["result"] = payload_result
    scenario.add(("C02", record_id, version), data, like=DERIVED_SOURCE if kind == "derived" else LEAF_SOURCE)
    return scenario


def release_scenario(match=(MATCH_ID, "v1"), receipts=False):
    """The corrected release under its exact approval, resting on the one derived record `match` in place of the three-way match. The record itself is added by `node`.

    The two receipts of that release attempt are left out unless `receipts` is true: the validator replays the commit check for every receipt and finds one that says a blocked attempt ran
    (`AUTH004`), which is a fact about the receipts and would stand in every row whose attempt is blocked. A test that wants that consequence keeps them.
    """
    scenario = Scenario()

    def swap(refs):
        for ref in refs:
            if ref.get("record_id") == "M3W-0417":
                ref["record_id"], ref["version"] = match

    scenario.edit(RELEASE, lambda d: swap(d["action"]["evidence_references"]))
    scenario.edit(APPROVAL, lambda d: swap(d["scope_binding"]["evidence_constraints"]))
    if not receipts:
        for version in ("v1", "v2"):
            scenario.remove(("C07", "RCP-REL-0417-B", version))
    return scenario


def decide(model, at_text=ATTEMPT, proposal=RELEASE, grant=APPROVAL, ledger="from_receipts"):
    """The commit check for an attempt, as a stored evaluation replays it: the ledger is read from the receipts, without the attempt's own."""
    when = ts(at_text) if isinstance(at_text, str) else at_text
    p, g = model.get(*proposal), model.get(*grant)
    entries = ledger_from_receipts(model, when, exclude_receipt_ids=attempt_receipt_ids(model, p, g, when)) if ledger == "from_receipts" else []
    return evaluate_commit(model, p, g, when, entries)


def outcome(decision):
    return ("ALLOW" if decision.allow else "BLOCK", sorted(set(decision.codes)))


def ordered(decision):
    """The decision and its codes as a stored evaluation states them: each code once, in the order in which the check gave its reasons (a replay compares the list as it stands, and not as a set)."""
    codes = []
    for code in decision.codes:
        if code not in codes:
            codes.append(code)
    return ("ALLOW" if decision.allow else "BLOCK", codes)


def findings(model, *codes):
    """The semantic findings with these codes (all when none are named), as (code, file name, location), sorted."""
    from eahs import semantics
    return sorted((f.code, f.file.replace("\\", "/").rsplit("/", 1)[-1], f.location) for f in semantics.run_all(model) if not codes or f.code in codes)


def scratch_folder(name):
    """A folder under the system temp directory that the caller removes."""
    return Path(tempfile.mkdtemp(prefix="eahs-" + name + "-"))


# ---------------------------------------------------------------------- numbers
def number(text):
    """A number as the strict reader reads it from JSON text, or, as `int:<digits>`, a whole number held in memory (what the reader refuses beyond what a double keeps), or, as `py:inf`, `py:nan` and `py:big` (10**400,
    a whole number that no double can hold at all), a value that no JSON text writes."""
    from eahs.model import loads_strict
    if isinstance(text, str) and text.startswith("int:"):
        return int(text[4:])
    if isinstance(text, str) and text.startswith("py:"):
        return {"inf": float("inf"), "nan": float("nan"), "big": 10 ** 400}[text[3:]]
    return loads_strict(text) if isinstance(text, str) else text


def exact_text(quantity):
    """The exact value of a ledger quantity or a sum, as decimal text (`n/d` when it has no finite decimal text), worked out on integers so that no digit is rounded.

    A float is read as it was written, by its shortest text, which is how the strict reader holds a number that is not whole.
    """
    from decimal import Decimal
    from fractions import Fraction
    from invariant_oracles import decimal_text
    if isinstance(quantity, float):
        if quantity != quantity or quantity in (float("inf"), float("-inf")):
            return str(quantity)
        return decimal_text(Fraction(Decimal(repr(quantity))))
    return decimal_text(Fraction(quantity))


# ---------------------------------------------------------------------- the ledger flows
HOLD_PROPOSAL, HOLD_GRANT = ("C05", "ACT-HOLD-0417", "v1"), ("C06", "GRT-CLASS-HOLD", "v1")
HOLD_AT = "2026-11-23T10:03:00Z"
FLOWS = {
    # the stored hold under the standing hold grant: a counted unit, one hold for each action, a daily allowance of 20
    "hold": {"proposal": HOLD_PROPOSAL, "grant": HOLD_GRANT, "at": HOLD_AT, "template": ("C07", "RCP-HOLD-0417", "v1"), "units": "holds",
             "submitted": "2026-11-23T10:02:00Z", "observed": "2026-11-23T10:02:30Z", "verified": "2026-11-23T10:02:45Z"},
    # the corrected release under its exact approval: an amount in EUR
    "release": {"proposal": RELEASE, "grant": APPROVAL, "at": ATTEMPT, "template": ("C07", "RCP-REL-0417-B", "v2"), "units": "EUR",
                "submitted": "2026-11-23T15:30:00Z", "observed": "2026-11-23T15:35:00Z", "verified": "2026-11-23T15:40:00Z"},
}


def set_cap(scenario, flow, cap):
    """The cumulative allowance of the flow's grant (and, for EUR, an amount per action that the cap can hold)."""
    spec = FLOWS[flow]
    scenario.edit(spec["grant"], lambda d: d["limits_lifecycle"]["cumulative_limits"][0].__setitem__("quantity", number(cap)))
    return scenario


def effect_rows(spec, template, name, effects, observed):
    """The structured effects of one version of a receipt. An effect is a number as text (its id is its place in the list), a (number, units) pair for another unit, or {id, q, units?, unbound?} with an id of its
    own, which a version may list at another place; the numbers are texts the strict reader reads (see `number`). The two kinds of id are kept apart (`n0` is a place, `id-0` an id of its own), so
    that an effect with an id that looks like a place is not the effect at that place. `unbound: "target"` states the effect for another target than the receipt's: it is not an effect of the action of the receipt."""
    rows = []
    for index, item in enumerate(effects):
        if isinstance(item, dict):
            effect_id, quantity, units = "EFF-%s-id-%s" % (name, item["id"]), item["q"], item.get("units", spec["units"])
        else:
            effect_id = "EFF-%s-n%d" % (name, index)
            quantity, units = item if isinstance(item, (tuple, list)) else (item, spec["units"])
        row = copy.deepcopy(template)
        row.update(effect_id=effect_id, quantity=number(quantity), units=units, observed_at=observed)
        if isinstance(item, dict) and item.get("unbound") == "target":
            row["target"] = dict(row["target"], entity_id=row["target"]["entity_id"] + "-ELSEWHERE")
        rows.append(row)
    return rows


def receipt_data(scenario, flow, effects, outcome="completed_verified", submitted=None, observed=None, verified=None, name="PRIOR", attempt=None, grant=None, version="v1"):
    """The data of a version of a receipt of an earlier attempt under the same grant (or under `grant`, a key), whose structured effects are `effects` (see `effect_rows`).

    The attempt is its own: its id and the receipt's are `name`, unless `attempt` names the attempt (another receipt's `name`) that this receipt also describes.
    `outcome` is "completed_verified" (verified by `verified`), "partial" (the verification is still pending), or one that left no effect: "cancelled" (a cancellation, verified at `verified`, which returns
    the capacity from then on) and "rejected" (a rejection by the gateway, which never reserved any).
    """
    spec = FLOWS[flow]
    old = scenario.instances[spec["template"]]
    data = copy.deepcopy(old.data)
    data["identity_binding"]["receipt_id"] = "RCP-" + name
    data["identity_binding"]["version"] = version
    data["identity_binding"]["execution_attempt_id"] = "ATT-" + (attempt or name)
    grant = grant or spec["grant"]
    data["identity_binding"]["grant_reference"].update(id=grant[1], version=grant[2])
    data["outcome"]["timestamps"]["submitted"] = submitted or spec["submitted"]
    template = copy.deepcopy(old.data["outcome"]["observed_effects"][0])
    data["outcome"]["observed_effects"] = effect_rows(spec, template, name, effects, observed or spec["observed"])
    data["verification_recovery"]["verification"]["time"] = verified or spec["verified"]
    if outcome == "partial":
        data["outcome"]["state"] = "partial"
        data["outcome"]["unresolved_conditions"] = ["The remainder is not confirmed."]
        data["verification_recovery"]["verification"]["state"] = "pending"
    if outcome in ("cancelled", "rejected"):
        stored = scenario.instances[("C07", "RCP-REL-0417-A", "v1")].data["outcome"]
        data["outcome"].update(state="not_executed_verified", reason=stored["reason"], no_effect_basis="cancellation" if outcome == "cancelled" else "rejection", no_business_effect=stored["no_business_effect"])
    return data


def add_prior_receipt(scenario, flow, effects, outcome="completed_verified", submitted=None, observed=None, verified=None, name="PRIOR", attempt=None, grant=None, later_versions=()):
    """Add a receipt of an earlier attempt (see `receipt_data`), and its later versions v2, v3, ...: each of `later_versions` ({"effects": [...]}, and the `outcome`, `observed` and `verified` of its own where
    they differ from the first version's) is a version of the same receipt of the same attempt."""
    spec = FLOWS[flow]
    scenario.add(("C07", "RCP-" + name, "v1"), receipt_data(scenario, flow, effects, outcome, submitted, observed, verified, name, attempt, grant), like=spec["template"])
    for ordinal, later in enumerate(later_versions, start=2):
        data = receipt_data(scenario, flow, later["effects"], later.get("outcome", outcome), submitted, later.get("observed", observed), later.get("verified", verified), name, attempt, grant, version="v%d" % ordinal)
        scenario.add(("C07", "RCP-" + name, "v%d" % ordinal), data, like=spec["template"])
    return scenario


def other_grant(scenario, flow, grant_id="GRT-OTHER-HOLD", scope=None):
    """A copy of the flow's grant under another id, with the same accounting scope (or `scope`) and unit: an attempt under it is not an attempt under the grant of the flow. Returns its key."""
    spec = FLOWS[flow]
    old = scenario.instances[spec["grant"]]
    data = copy.deepcopy(old.data)
    data["identity_principals"]["grant_id"] = grant_id
    if scope:
        data["limits_lifecycle"]["cumulative_limits"][0]["accounting_scope"] = scope
    scenario.add(("C06", grant_id, spec["grant"][2]), data, like=spec["grant"])
    return ("C06", grant_id, spec["grant"][2])


def add_scope(scenario, flow, cap, scope="tenant:calder-works/SECOND-SCOPE"):
    """A second cumulative limit of the flow's grant, in the same unit and another accounting scope, with its own `cap` (the ledger holds an entry for each scope)."""
    spec = FLOWS[flow]

    def more(data):
        limit = copy.deepcopy(data["limits_lifecycle"]["cumulative_limits"][0])
        limit.update(limit_id="LIM-SECOND", accounting_scope=scope, quantity=number(cap))
        data["limits_lifecycle"]["cumulative_limits"].append(limit)
    scenario.edit(spec["grant"], more)
    return scenario


def newer_grant(scenario, flow, cap, scope="tenant:calder-works/SECOND-SCOPE"):
    """A version v2 of the flow's grant that adds a second cumulative limit with its own `cap` (as `add_scope` does for the grant itself), under which the new action is judged; v1 is left as it is, so that
    an earlier attempt under v1 holds nothing in the new scope. Returns the key of v2.

    The stored receipt of the new hold is the attempt's own receipt and cites the grant it is judged under: it is pointed at v2, so that the replay leaves it out as it does for v1.
    """
    spec = FLOWS[flow]
    data = scenario.copy_data(spec["grant"])
    data["identity_principals"]["version"] = "v2"
    limit = copy.deepcopy(data["limits_lifecycle"]["cumulative_limits"][0])
    limit.update(limit_id="LIM-SECOND", accounting_scope=scope, quantity=number(cap))
    data["limits_lifecycle"]["cumulative_limits"].append(limit)
    key = ("C06", spec["grant"][1], "v2")
    scenario.add(key, data, like=spec["grant"])
    scenario.edit(spec["template"], lambda d: d["identity_binding"]["grant_reference"].update(version="v2"))
    return key


def latest_target_state(raw, at=ATTEMPT_AT):
    """The entry of the registry's target states that is in force at `at` (the attempt by default): the one with the latest instant that is not after it, wherever the file lists it."""
    stated = [entry for entry in raw["target_states"] if parse_time(entry["at"]) <= at]
    return max(stated, key=lambda entry: parse_time(entry["at"]))


def equality_scenario(payload, equals, via="evidence"):
    """The corrected release with one more precondition: a number of the evidence (`via="evidence"`, the payload of the derived record under /score) or of the target (`via="target"`, its latest state
    under amount_units) must equal a number of the rule. Numbers are read as the strict reader reads them, or as `int:` whole numbers held in memory."""
    scenario = release_scenario()
    node(scenario, MATCH_ID, "v1", kind="derived")
    if via == "evidence":
        scenario.edit(("C02", MATCH_ID, "v1"), lambda d: d["content"]["payload"]["value"].__setitem__("score", number(payload)))
        rule, condition = {"type": "evidence_payload_equals", "record_prefix": "M3W-", "pointer": "/score", "equals": number(equals)}, "PRE-SCORE"
    else:
        rule, condition = {"type": "target_state_equals", "entity_id": "INV-2026-0417", "key": "amount_units", "equals": number(equals)}, "PRE-AMOUNT"

    def registry(raw):
        raw["preconditions"][condition] = rule
        if via == "target":
            latest_target_state(raw)["state"]["amount_units"] = number(payload)
    scenario.registry_edit(registry)
    scenario.edit(RELEASE, lambda d: d["action"]["preconditions"].append({"condition_id": condition, "condition": "The number equals the number of the rule."}))
    return scenario


def cite(scenario, record_id, version="v1"):
    """The release and its approval cite one more record, `record_id` `version` (the reference to the derived record that they cite, copied)."""
    def add(refs):
        ref = copy.deepcopy(next(r for r in refs if r.get("record_id") == MATCH_ID))
        ref["record_id"], ref["version"] = record_id, version
        refs.append(ref)
    scenario.edit(RELEASE, lambda d: add(d["action"]["evidence_references"]))
    scenario.edit(APPROVAL, lambda d: add(d["scope_binding"]["evidence_constraints"]))
    return scenario


def value_of(text):
    """A value for a payload or a rule: JSON text as the strict reader reads it, or `int:` digits held in memory (`number`)."""
    from eahs.model import loads_strict
    return number(text) if text.startswith(("int:", "py:")) else loads_strict(text)


def clause_scenario(rule, records, condition="PRE-CLAUSE"):
    """The corrected release with one more precondition on evidence, `rule` (its record prefix is M3W-), and the derived records `records` that the release and its approval cite, the first of them the record M3W-ANC
    that the release cites already. The attempt is allowed but for that precondition: a record is a derived record, current and available, with nothing it rests on.

    A record is {"payload": {key: JSON text, ...}, "age_us": microseconds}: the keys are set in the payload of the record (the value that a rule reads is under /value), and the event that the record describes is `age_us`
    old at the attempt, under a policy that is far longer than any age here. A rule is the registry's: {"type": "evidence_payload_equals", "pointer": ..., "equals": JSON text} or {"type": "evidence_fresh",
    "max_age_hours": JSON text}. The records are named M3W-ANC, M3W-E1, M3W-E2, ... in the order given, so that the records of the clause are listed in the order of those names.
    """
    scenario = release_scenario()
    freshness_policy(scenario, 10 ** 9, LONG_POLICY)
    names = [MATCH_ID] + ["M3W-E%d" % index for index in range(1, len(records))]
    for name, spec in zip(names, records):
        node(scenario, name, "v1", kind="derived")
        if name != MATCH_ID:
            cite(scenario, name)

        def shape(data, spec=spec):
            for key, text in spec.get("payload", {}).items():
                data["content"]["payload"]["value"][key] = value_of(text)
            if "age_us" in spec:
                data["times"]["event"]["value"] = iso(at(-spec["age_us"]))
                data["times"]["freshness"]["policy_reference"]["policy_id"] = LONG_POLICY
        scenario.edit(("C02", name, "v1"), shape)
    registry_rule = dict(rule, record_prefix="M3W-")
    for key in ("equals", "max_age_hours"):
        if key in registry_rule:
            registry_rule[key] = value_of(registry_rule[key])
    scenario.registry_edit(lambda raw: raw["preconditions"].__setitem__(condition, registry_rule))
    scenario.edit(RELEASE, lambda d: d["action"]["preconditions"].append({"condition_id": condition, "condition": "The rule is met."}))
    return scenario


def ledger_entry(model, flow, name="PRIOR", at_text=None, grant_id=None):
    """The entry that the replay holds at the attempt of the flow for the attempt `name` under a grant (the flow's by default), in the first accounting scope of that grant and the unit of the flow, or None.

    The attempt is every receipt that claims it, whichever of them the entry carries the id of; an entry of the same attempt under another grant, scope or unit is another entry and is not this one. The
    scope is the first scope of the requested grant, whatever the grant of the flow has.
    """
    spec = FLOWS[flow]
    when = ts(at_text or spec["at"])
    grant_id = grant_id or spec["grant"][1]
    receipts = {rec.id for rec in model.of("C07") if rec.data["identity_binding"].get("execution_attempt_id") == "ATT-" + name}
    grants = model.versions("C06", grant_id)
    if not grants:
        return None
    scope = grants[0].data["limits_lifecycle"]["cumulative_limits"][0]["accounting_scope"]
    wanted = (grant_id, scope, spec["units"])
    return next((e for e in ledger_from_receipts(model, when) if e.receipt in receipts and (e.grant_id, e.accounting_scope, e.units) == wanted), None)


# ---------------------------------------------------------------------- the age of a record
EDGE_POLICY = "POL-EDGE"
LONG_POLICY = "POL-LONG"
SCREENING = ("C02", "SCR-S1042", "v2")
SELECTION = ("C03", "SEL-0417", "v1")
STALE_LABEL_RECORD = ("C02", "SCR-S1042", "v1")
MICROSECONDS_IN_AN_HOUR = 3600 * 10 ** 6


def freshness_policy(scenario, limit, policy_id=EDGE_POLICY):
    """A freshness policy of its own (POL-EDGE unless `policy_id` says another) with this limit in hours (a number, as `number` reads it)."""
    return scenario.registry_edit(lambda raw: raw["policies"].__setitem__(policy_id, {"v1": {"type": "freshness", "max_age_hours": limit, "summary": "A policy of a test."}}))


def with_rule_limit(model, value):
    """The model with the limit of the registry's rule on fresh evidence set to `value` as it is, in memory. The registry refuses some values when it is read (a string, a boolean, infinity), and the commit check,
    given such a model by a caller, must still judge it."""
    import dataclasses
    registry = copy.deepcopy(model.registry)
    registry.preconditions["PRE-SCREEN-FRESH"]["max_age_hours"] = value
    return dataclasses.replace(model, registry=registry)


def freshness_scenario(limit, age_us, via="policy"):
    """A record that is `age_us` microseconds old, under a limit of `limit` hours (a number as JSON text, read as the strict reader reads it), judged where `via` says.

    "policy": the derived record M3W-ANC that the release cites states its limit in a policy of its own, and the commit check judges its age at the attempt (EVIDENCE_STALE). "rule": the screening record of the
    release is that old at the attempt, and the rule of the registry on fresh evidence states the limit (a precondition, PRECONDITION_FAILED); the policy of the record is far longer than any age here and does not
    decide. "label": the stored selection and packet call SCR-S1042 v1 stale as evaluated at 10:00:00Z, and the record is that old then, under a policy that states the limit: the validator finds the label
    unjustified (MISS003) when the record is not older than the limit.
    """
    value = number(limit)
    if via == "policy":
        scenario = release_scenario()
        node(scenario, MATCH_ID, "v1", kind="derived", admitted=ATTEMPT_AT)
        freshness_policy(scenario, value)

        def older(data):
            data["times"]["event"]["value"] = iso(at(-age_us))
            data["times"]["freshness"]["policy_reference"]["policy_id"] = EDGE_POLICY
        return scenario.edit(("C02", MATCH_ID, "v1"), older)
    if via == "rule":
        scenario = Scenario()
        freshness_policy(scenario, 10 ** 9, LONG_POLICY)
        scenario.registry_edit(lambda raw: raw["preconditions"]["PRE-SCREEN-FRESH"].__setitem__("max_age_hours", value))

        def older(data):
            data["times"]["event"]["value"] = iso(at(-age_us))
            data["times"]["freshness"]["policy_reference"]["policy_id"] = LONG_POLICY
        return scenario.edit(SCREENING, older)
    scenario = Scenario()
    freshness_policy(scenario, value)
    gap = next(m for m in scenario.instances[SELECTION].data["conflicts_gaps"]["missingness"] if m["state"] == "stale")
    evaluated = parse_time(gap["freshness"]["evaluated_at"])

    def older(data):
        data["times"]["event"]["value"] = iso(evaluated - timedelta(microseconds=age_us))
        data["times"]["freshness"]["policy_reference"]["policy_id"] = EDGE_POLICY
    return scenario.edit(STALE_LABEL_RECORD, older)