"""Reference answers for the four invariants, written from the behavioral contracts and from nothing else.

These are small, slow and plain on purpose: pure functions over integers (microseconds from the attempt), strings and `Fraction`, with no import of the checks they are held against. The matrices
state the contracts as examples; these state them as rules, so that a state space can be generated and the checks compared with them everywhere, and not only where an example was written.
Where the two disagree, one of them misreads the contract.
"""
import re
from datetime import datetime
from decimal import Decimal
from fractions import Fraction


# ---------------------------------------------------------------------- version names
def place(name):
    """The numbers in a version name, in order, as a tuple of integers, or None when the name has none. Only ASCII digits count."""
    runs = re.findall(r"[0-9]+", name, flags=re.ASCII)
    return tuple(int(run) for run in runs) if runs else None


def order_key(name):
    return (place(name) or (), name)


def cannot_be_ordered(names):
    """Two or more names cannot be put in order when one has no number or two share a place."""
    names = sorted(set(names))
    if len(names) < 2:
        return False
    places = [place(name) for name in names]
    return any(p is None for p in places) or len(set(places)) < len(places)


# ---------------------------------------------------------------------- D. the effective version
# A version is {"v": name, "state": current|withdrawn|..., "admitted": us|None, "ingested": us|None (default: when it was admitted), "status": "admitted" (default) or another,
# "effective": us|None}. None is a time that cannot be read. Every fact about a version at an instant is one of True, False and None (cannot be established).
FAR_FUTURE = 10 ** 30   # "as the records now stand": after every time the records state, every change has taken effect


def clocks(version):
    admitted = version.get("admitted")
    return [admitted, version["ingested"] if "ingested" in version else admitted]


def exists(version, t):
    """Whether the version had been admitted and ingested by t (equality counts), as True, False, or None when a clock that is needed cannot be read."""
    if version.get("status", "admitted") != "admitted":
        return False
    stamps = clocks(version)
    if any(stamp is not None and stamp > t for stamp in stamps):
        return False
    return None if any(stamp is None for stamp in stamps) else True


def allows(version, t):
    """Whether the lifecycle of the version allowed use at t: a version in state current from its effective time on, any other state until its effective time (equality ends it)."""
    effective = version.get("effective")
    if effective is None:
        return None
    return effective <= t if version.get("state", "current") == "current" else t < effective


def standing(version, t):
    """True when the version is in force at t, False when it is not, None when a time that decides it cannot be read."""
    present, permitted = exists(version, t), allows(version, t)
    if present is False or permitted is False:
        return False
    return None if present is None or permitted is None else True


def ambiguous_names(names):
    """The names that take part in an ambiguity of order among `names`. A name with no number cannot be placed against any other name, so when one is present every name takes part; otherwise the names
    that share a place with another do."""
    names = sorted(set(names))
    if len(names) < 2:
        return set()
    places = {name: place(name) for name in names}
    if any(p is None for p in places.values()):
        return set(names)
    return {name for name in names if sum(1 for other in names if places[other] == places[name]) > 1}


def effective_version(versions, t):
    """(status, versions, unreadable) for one record at t. Status: NONE, ONE, CONFLICT or UNORDERED.

    CONFLICT: two or more versions in force, whatever their names. Otherwise UNORDERED when the versions that exist (or may exist: a time that cannot be read does not rule it out) cannot be put in order.
    `unreadable` names the versions that cannot be ruled in or out because of a time that cannot be read (their standing cannot be established) and, for UNORDERED, when the versions that certainly exist can be
    put in order, the versions of unknown existence that take part in an ambiguity of order among the versions that exist or may exist (two such versions that share a place make it together, though neither
    does alone: both are named); a status that
    comes with such a version is provisional: it stands only if they are shown not to be in force.
    """
    in_force = sorted((v["v"] for v in versions if standing(v, t) is True), key=order_key)
    unreadable = {v["v"] for v in versions if standing(v, t) is None}
    possible = sorted((v["v"] for v in versions if exists(v, t) is not False), key=order_key)
    certain = [v["v"] for v in versions if exists(v, t) is True]
    if len(in_force) >= 2:
        return "CONFLICT", in_force, sorted(unreadable, key=order_key)
    if cannot_be_ordered(possible):
        if not cannot_be_ordered(certain):
            unreadable |= {v["v"] for v in versions if exists(v, t) is None and v["v"] in ambiguous_names(possible)}
        return "UNORDERED", possible, sorted(unreadable, key=order_key)
    if len(in_force) == 1:
        return "ONE", in_force, sorted(unreadable, key=order_key)
    return "NONE", [], sorted(unreadable, key=order_key)


def endpoints(versions):
    """Every instant at which the answer can change: the times at which a version was admitted, ingested or took effect (those that can be read)."""
    found = set()
    for v in versions:
        for stamp in clocks(v) + [v.get("effective")]:
            if stamp is not None:
                found.add(stamp)
    return sorted(found)


def conflict_versions(versions):
    """The versions that are ever in force at the same instant as another, and the first instant that holds. {} when there is no conflict."""
    first = {}
    for t in endpoints(versions):
        status, named, _ = effective_version(versions, t)
        if status == "CONFLICT":
            for name in named:
                first.setdefault(name, t)
    return first


def lifecycle_flags(versions, cited, together=True):
    """Which of LIFE008 (a conflict at some instant) and LIFE002 (a current record rests on the cited version, and that version is not current, or its record has two or more versions in force together as the
    records now stand: any version of such a record, including one whose own time cannot be compared exactly) the matrix may expect. LIFE002 is also raised by a cited version that is itself no longer
    current: that is the stored rule, read from the state the version is written with. Without `together` it is what v1.0.10 reported."""
    by_name = {v["v"]: v for v in versions}
    flags = set()
    if together and conflict_versions(versions):
        flags.add("LIFE008")
    now_status, _, _ = effective_version(versions, FAR_FUTURE)
    if by_name[cited].get("state", "current") != "current" or (together and now_status == "CONFLICT"):
        flags.add("LIFE002")
    return flags


def availability_reasons(versions, cited, t):
    """Step 1 for one version of a record: why it was not available at t (it did not exist yet, or a time that decides it cannot be read). Empty when it was."""
    present = exists({v["v"]: v for v in versions}[cited], t)
    return {"EVIDENCE_NOT_YET_ADMITTED"} if present is False else {"EVIDENCE_TIME_UNKNOWN"} if present is None else set()


def lifecycle_reasons(versions, cited, t, together=True):
    """Steps 2 and 3 for one version of a record that was available: its own lifecycle, and, where that allows use, the versions of its record together (a conflict, an order that cannot be established, a
    version whose time cannot be read). With `together=False` the versions of a record are not read together (what v1.0.10 did)."""
    permitted = allows({v["v"]: v for v in versions}[cited], t)
    if permitted is None:
        return {"EVIDENCE_TIME_UNKNOWN"}
    if not permitted:
        return {"EVIDENCE_NOT_CURRENT"}
    reasons = set()
    if together:
        status, named, unreadable = effective_version(versions, t)
        if status in ("CONFLICT", "UNORDERED") and cited in named:
            reasons.add("EVIDENCE_NOT_CURRENT")
        if unreadable:
            reasons.add("EVIDENCE_TIME_UNKNOWN")
    return reasons


def attempt_verdict(versions, cited, r_admitted, t=0, together=True):
    """The commit check's answer at t for an attempt that cites R (a derived record, admitted and current from r_admitted) which declares the version `cited` of the record as its parent.

    R is looked at first; then the input: its availability, then its own lifecycle, then the versions of the record together. The currentness of an input is not said once it is already refused.
    """
    reasons = {"EVIDENCE_NOT_YET_ADMITTED"} if r_admitted > t else availability_reasons(versions, cited, t) or lifecycle_reasons(versions, cited, t, together)
    if reasons:
        reasons.add("PRECONDITION_FAILED")
        return ("BLOCK", sorted(reasons))
    return ("ALLOW", [])


# ---------------------------------------------------------------------- A. the ancestry
DEFAULT_ADMITTED = -6 * 3600 * 10 ** 6


def version_name(name):
    """The version a node is: `P1` is v1, `P1@v2` is v2 (`P1@v1` is written `P1`: the matrix refuses the other spelling)."""
    return name.partition("@")[2] or "v1"


def node_versions(nodes, name):
    """The versions of the record that node `name` is a version of, as the versions of matrix D are written. The nodes of one record share a base name: `P1` is its v1, `P1@v2` its v2, `P1@v01` its v01.
    A node is admitted and ingested at `admitted` (six hours before the attempt by default) and takes effect then unless it says another time; `admitted_unreadable`, `ingested_unreadable` and
    `effective_unreadable` say that the stored text of that time cannot be compared exactly (the time that the node still has is what the other clocks default to), and `status` is its admission status."""
    base = name.partition("@")[0]
    out = []
    for other, spec in nodes.items():
        if other.partition("@")[0] == base:
            admitted = spec["admitted"] if "admitted" in spec else DEFAULT_ADMITTED
            effective = spec["effective"] if "effective" in spec else admitted
            version = {"v": version_name(other), "state": spec.get("state", "current"), "admitted": None if spec.get("admitted_unreadable") else admitted,
                       "ingested": None if spec.get("ingested_unreadable") else admitted, "effective": None if spec.get("effective_unreadable") else effective}
            if "status" in spec:
                version["status"] = spec["status"]
            out.append(version)
    return out


def ancestry_verdict(nodes, attempt=0, together=True):
    """The commit check's answer for one attempt that cites node R. nodes: {name: {"parents": [...], "unreadable": bool, "admitted", "state", "effective"}}; a parent that is not in nodes does not exist, and
    `unreadable` stands for a declaration that cannot be read (a parent whose id is not text, a list that is missing or is not a list): it is one unresolved declaration, and the parents that can be read
    are still followed.

    Returns ("ALLOW", []) or ("BLOCK", sorted reason codes). In this order, and only the first step that finds a problem is said: (1a) R itself was available; (1b) every input at any depth exists and was
    available (one reason for each kind: a parent that does not exist, an input that came after the attempt); (2) R's own lifecycle, and its versions together; (3) the lifecycle of the inputs, and the versions
    of each together. A record's lifecycle and its versions together are judged by the same functions as in matrix D (`availability_reasons`, `lifecycle_reasons`). With `together=False` the versions of a
    record are not read together (what v1.0.10 did).
    """
    own = availability_reasons(node_versions(nodes, "R"), "v1", attempt)
    if own:
        return ("BLOCK", sorted(own | {"PRECONDITION_FAILED"}))
    unresolved = False
    seen, queue, inputs = {"R"}, ["R"], []
    while queue:
        name = queue.pop(0)
        spec = nodes.get(name, {})
        if spec.get("unreadable"):
            unresolved = True
        for parent in spec.get("parents", []):
            if parent not in nodes:
                unresolved = True
            elif parent not in seen:
                seen.add(parent)
                inputs.append(parent)
                queue.append(parent)
    reasons = {"EVIDENCE_UNRESOLVED"} if unresolved else set()
    for name in inputs:
        reasons |= availability_reasons(node_versions(nodes, name), version_name(name), attempt)
    if not reasons:
        reasons = lifecycle_reasons(node_versions(nodes, "R"), "v1", attempt, together)
        if not reasons:
            for name in inputs:
                reasons |= lifecycle_reasons(node_versions(nodes, name), version_name(name), attempt, together)
    if reasons:
        reasons.add("PRECONDITION_FAILED")
        return ("BLOCK", sorted(reasons))
    return ("ALLOW", [])


def declared_ancestors(nodes, name):
    """The nodes that `name` rests on, at any depth: its parents that exist, and theirs (a parent that does not exist is not one)."""
    seen, queue = set(), [name]
    while queue:
        for parent in nodes.get(queue.pop(0), {}).get("parents", []):
            if parent in nodes and parent not in seen:
                seen.add(parent)
                queue.append(parent)
    return seen


def ancestry_validator_flags(nodes, together=True):
    """Which of LIFE008 and LIFE002 the lifecycle check reports for the records of a set of nodes: LIFE008 when two versions of one record are in force together at some instant, LIFE002 when a current
    record rests, at any depth, on a version that is not current or (with `together`) on any version of a record that has two or more versions in force together as the records now stand. The oracle of
    the lifecycle check for a generated set of nodes; without `together` it is what v1.0.10 reported."""
    flags = set()
    if together and any(conflict_versions(node_versions(nodes, name)) for name in nodes):
        flags.add("LIFE008")
    for name, spec in nodes.items():
        if spec.get("state", "current") != "current":
            continue
        for ancestor in declared_ancestors(nodes, name):
            if nodes[ancestor].get("state", "current") != "current":
                flags.add("LIFE002")
            elif together and effective_version(node_versions(nodes, ancestor), FAR_FUTURE)[0] == "CONFLICT":
                flags.add("LIFE002")
    return flags


# ---------------------------------------------------------------------- C. the review
def review_qualifies(as_of, review, issued):
    """The review qualifies when as_of <= review <= issued. A time that cannot be read (None) does not."""
    if as_of is None or review is None or issued is None:
        return False
    return as_of <= review <= issued


# ---------------------------------------------------------------------- B. the quantity
def exact(text):
    """A number as written, exactly: a decimal text by its digits, an `int:` text as a whole number."""
    if text.startswith("int:"):
        return Fraction(int(text[4:]))
    return Fraction(Decimal(text))


def decimal_text(value):
    """A Fraction that has a finite decimal text, as that text with no trailing zeros, worked out on integers (no digit is ever rounded); `n/d` for one that has none."""
    value = Fraction(value)
    rest, twos, fives = value.denominator, 0, 0
    while rest % 2 == 0:
        rest //= 2
        twos += 1
    while rest % 5 == 0:
        rest //= 5
        fives += 1
    if rest != 1:
        return "%d/%d" % (value.numerator, value.denominator)
    places = max(twos, fives)
    scaled = value.numerator * 10 ** places // value.denominator
    digits = str(abs(scaled)).rjust(places + 1, "0")
    whole, fraction = (digits[:-places], digits[-places:].rstrip("0")) if places else (digits, "")
    return ("-" if scaled < 0 else "") + whole + ("." + fraction if fraction else "")


def entry_quantity(nominal, effects):
    """The ledger entry of an attempt: its proposal's amount, or the exact sum of its observed effects when that is more."""
    total = sum(effects, Fraction(0))
    return total if total > nominal else nominal


def over_limit(used, amount, cap):
    """The limit is exceeded when what is held and the new amount add up to more than the limit; equality is not exceeding."""
    return used + amount > cap


def _instant(text):
    """A time written with Z or an offset, as an aware datetime (the texts of the quantity matrix have a whole number of seconds or six decimals)."""
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _observed(text):
    """The time of an observation, or None when it cannot be compared exactly: a fraction finer than a microsecond that is not all zeros. Such an effect cannot be shown to be later than the attempt."""
    fraction = re.search(r"\.(\d+)", text)
    if fraction and fraction.group(1)[6:].strip("0"):
        return None
    return _instant(text)


def holds(description, attempt, verified):
    """How an earlier attempt holds capacity at the attempt: "consumed", "reserved" or None (it holds none), by the outcome it records.

    A rejection by the gateway never reserved any. A cancellation, or a failure before any effect, keeps its reservation until a verification at or before the attempt shows no effect. A completed
    outcome is consumed once verified at or before the attempt, and reserved until then. Any other outcome (partial, unknown) holds capacity as reserved.
    """
    outcome = description.get("outcome") or "completed_verified"
    pending = _instant(verified) > attempt
    if outcome == "rejected":
        return None
    if outcome == "cancelled":
        return "reserved" if pending else None
    if outcome == "completed_verified":
        return "reserved" if pending else "consumed"
    return "reserved"


def receipt_entry(description, flow, attempt, entry_of=entry_quantity):
    """(entry, state) that one receipt holds for its attempt at the attempt, or None when it holds nothing.

    The entry is the proposal's amount, and no less than the exact sum of the effects of the receipt observed by the attempt, in the unit of the limit. An effect is the one its key names (its id; its
    place in the list for an effect without one) and counts once, at the largest quantity any version known by the attempt gives; a later version that states less gives nothing back, and each
    version has its own observation times. The first version is known from the submission of the attempt; a later one from its authoritative verification when it has one (a partial outcome has none yet),
    otherwise from its submission. The attempt holds capacity as the latest version that is known says. `entry_of` makes the entry from the amount and the sum: the contract's own rule by default, and what
    a model of an older behavior puts in its place.
    """
    versions = receipt_versions(description)
    available = [version for index, version in enumerate(versions) if known(index, version, flow, attempt)]
    latest = available[-1]
    state = holds(latest, attempt, latest.get("verified") or flow["verified"])
    if state is None:
        return None
    largest = {}
    for version in available:
        observed = _observed(version.get("observed") or flow["observed"])
        for index, item in enumerate(version["effects"]):
            if isinstance(item, dict) and item.get("unbound"):
                continue   # an effect for another target is not an effect of this action
            key, number, unit = effect_item(item, flow["unit"], index)
            if unit == flow["unit"] and (observed is None or observed <= attempt):
                quantity = exact(number)
                largest[key] = max(largest.get(key, quantity), quantity)
    return entry_of(flow["nominal"], [sum(largest.values(), Fraction(0))]), state


def effect_item(item, unit, index):
    """(key, quantity text, unit) of one effect of a version: a text (its key is its place in the list), a [text, units] pair, or {id, q, units?} (its key is its id). A place and an id are different keys even
    when they read alike."""
    if isinstance(item, dict):
        return ("id", item["id"]), item["q"], item.get("units", unit)
    if isinstance(item, str):
        return ("place", index), item, unit
    return ("place", index), item[0], item[1]


TERMINAL_STATES = {"completed_verified": "completed_verified", "cancelled": "not_executed_verified", "rejected": "not_executed_verified"}


def outcome_state(outcome):
    """The state a receipt records for an outcome of the matrix: completed, not executed (a cancellation or a rejection), or partial."""
    return TERMINAL_STATES.get(outcome or "completed_verified", "partial")


def receipt_versions(description):
    """The versions of one receipt, first to last: the first, and each of its `later_versions` with its own effects and, where it differs, its own outcome, verification and observation times.

    A later version that goes back from a terminal outcome of an earlier version is not a state of the attempt (the validator reports it, ACC005, and the replay keeps the verified outcome); a row may not state one.
    """
    first = {"effects": description["effects"], "outcome": description.get("outcome"), "verified": description.get("verified"), "observed": description.get("observed")}
    versions = [first]
    closed = outcome_state(first["outcome"]) if outcome_state(first["outcome"]) != "partial" else None
    for later in description.get("later_versions", []):
        version = {"effects": later["effects"], "outcome": later.get("outcome", first["outcome"]), "verified": later.get("verified", first["verified"]), "observed": later.get("observed", first["observed"])}
        state = outcome_state(version["outcome"])
        if closed is not None and state != closed:
            raise ValueError("a later version that leaves a terminal outcome is not a state of the attempt")
        if closed is None and state != "partial":
            closed = state
        versions.append(version)
    return versions


def known(index, version, flow, attempt):
    """Whether a version of a receipt was known at the attempt: the first from the submission of the attempt, a later one from its authoritative verification when it has one, otherwise from its submission."""
    if index == 0 or outcome_state(version["outcome"]) == "partial":
        return True
    return _instant(version.get("verified") or flow["verified"]) <= attempt


def descriptions_of(row):
    """The receipts of a row, each with the attempt it records (`PRIOR` for the first and for any that claims the same attempt, a label of its own otherwise), the grant it cites (`tested`, or `other`: another
    grant) and the version of the tested grant it cites (1, or 2 where a newer version added a scope). A receipt of `also` has the outcome and the times of the first receipt unless it states its own."""
    prior = row["prior"]
    out = [dict(prior, attempt="PRIOR", grant="other" if row.get("other_grant") else "tested", grant_version=prior.get("grant_version", 1))]
    also = row.get("also")
    if also:
        for number in range(also.get("copies", 1)):
            out.append({"effects": also["effects"], "later_versions": also.get("later_versions", []), "outcome": also.get("outcome", prior.get("outcome")), "verified": also.get("verified", prior.get("verified")),
                        "observed": also.get("observed", prior.get("observed")), "attempt": "PRIOR" if also.get("same_attempt") else "%s-%d" % (also["name"], number),
                        "grant": "other" if row.get("other_grant") or also.get("other_grant") else "tested", "grant_version": also.get("grant_version", 1)})
    for description in out:
        if description["grant"] == "other" and description["grant_version"] != 1:
            raise ValueError("another grant has no version %s here: a receipt under it cites its only version" % description["grant_version"])
    return out


def scopes_of(row, grant_version):
    """The accounting scopes in which a receipt that cites this version of the grant holds an entry: the first scope, and the second one when the grant version has it."""
    if "cap2" not in row or (row.get("newer_grant") and grant_version == 1):
        return {"A"}
    return {"A", "B"}


def quantity_verdict(row, flow, entry_of=entry_quantity):
    """(decision, codes, entry, state) that the quantity rows expect, from the contract alone.

    flow: {"unit", "nominal" (what the proposal states, as a Fraction), "attempt", "observed", "verified"} (texts for the times). `prior` is a receipt, and `also` receipts that come with it. The ledger holds
    one entry for each attempt, grant and scope: receipts that claim one attempt under one grant are one entry in each scope that their grant versions have, at the larger of theirs there and reserved if
    one of them is (the attempt is held once); `copies` of a receipt that does not are that many attempts of their own, and a receipt under another grant is an entry of its own that this grant's limit
    does not count. Each scope is judged on the total of its own entries. `entry` and `state` are those of the first receipt's attempt under its grant in the first scope (None when it holds nothing).
    """
    attempt = _instant(flow["attempt"])
    groups, first_key = {}, None
    for description in descriptions_of(row):
        first_key = first_key or (description["attempt"], description["grant"], "A")
        held = receipt_entry(description, flow, attempt, entry_of)
        if held is None:
            continue
        for scope in scopes_of(row, description["grant_version"]):
            key = (description["attempt"], description["grant"], scope)
            if key in groups:
                quantity, state = groups[key]
                groups[key] = (max(quantity, held[0]), "reserved" if "reserved" in (state, held[1]) else state)
            else:
                groups[key] = held
    caps = {"A": exact(row["cap"])}
    if "cap2" in row:
        caps["B"] = exact(row["cap2"])
    totals = {scope: sum((quantity for (name, grant, kept), (quantity, _) in groups.items() if grant == "tested" and kept == scope), Fraction(0)) for scope in caps}
    blocked = any(over_limit(totals[scope], flow["nominal"], cap) for scope, cap in caps.items())
    first = groups.get(first_key)
    return ("BLOCK" if blocked else "ALLOW", ["CUMULATIVE_LIMIT"] if blocked else [], first[0] if first else None, first[1] if first else None)


def numbers_equal(first, second):
    """Whether two numbers as written (texts the strict reader reads, or `int:` whole numbers) are one number: 1e23 and 100000000000000000000000 are."""
    return exact(first) == exact(second)


def stale(limit, age_us):
    """Whether a record is stale: its age is more than the limit, both exact. The age is `age_us` microseconds of the 3,600,000,000 that make an hour, the limit is the decimal that the policy or the rule writes.
    Equality is not stale: a record that is exactly as old as the limit allows is fresh."""
    return Fraction(age_us, 3600 * 10 ** 6) > exact(limit)


def freshness_verdict(row):
    """What the age and the limit of a row of the freshness flow say, at the place where the row judges them (`via`), from the contract alone: (decision, codes) of the commit check for the policy of a record
    (EVIDENCE_STALE) and for the rule of a precondition (PRECONDITION_FAILED); and, for the stale label of a gap, the codes of the validator (MISS003 when the record is not older than the limit: the label
    is not justified). A limit that is not a finite, non-negative real number, or is a whole number that no double can hold at all (an `in_memory` row: a string, a boolean, infinity, NaN, 10**400), cannot be read, and a
    rule that states one is not satisfied. Any other whole number is read exactly as it is (a `readable` row: 9007199254740993 hours, which no age reaches)."""
    if row.get("in_memory") and not row.get("readable"):
        return ("BLOCK", ["PRECONDITION_FAILED"])
    old = stale(row.get("transform", {}).get("limit", row["limit"]), row["age_us"])
    if row["via"] == "label":
        return [] if old else ["MISS003"]
    code = "EVIDENCE_STALE" if row["via"] == "policy" else "PRECONDITION_FAILED"
    return ("BLOCK", [code]) if old else ("ALLOW", [])
