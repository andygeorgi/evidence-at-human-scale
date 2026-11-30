"""Deterministic generators of invariant states, as rows in the format of the matrices.

Every generator takes a `random.Random` made from a recorded seed, so a failing state can be rebuilt exactly (the seed and the index of the case are in the message of the failure). A row carries no
expectation: the test asks the oracles of invariant_oracles.py for it, and runs the row through the interpreters of invariant_matrix.py, the same ones the matrices use.
"""
import random

US = 1
SECOND = 10 ** 6
HOUR = 3600 * SECOND
#: Instants around the attempt at which the boundaries are tried: one microsecond before, at, and one microsecond after, and an hour either side.
EDGES = (-HOUR, -2 * US, -US, 0, US, 2 * US, HOUR)
STATES = ("current", "withdrawn", "revoked", "expired", "superseded")
NAMES = ("v1", "v2", "v3", "v10", "v01", "v1.1", "latest")
SPELLINGS = ("Z", "+00:00", "+01:00", "-05:30", "+14:00", "-12:00")
UNREADABLE = "2026-11-23T16:00:05.1234567Z"


def rng(seed):
    return random.Random(seed)


# ---------------------------------------------------------------------- A. ancestry
def ancestry_row(r, index):
    """A cited record with parents down to depth three, some of them shared. A name that is declared as a parent and never defined is a parent that does not exist (probability 0.15 for each).

    Names are numbered in the order they are made, and a parent is always a later number than the record that declares it, so the ancestry has no cycle (the cycles are rows of the matrix).
    """
    nodes, counter = {}, [0]

    def make(depth):
        counter[0] += 1
        name = "P%d" % counter[0]
        children = [make(depth + 1) for _ in range(r.choice((0, 0, 1, 1, 2)))] if depth < 3 else []
        spec = {"parents": children}
        if r.random() < 0.3:
            spec["admitted_us"] = r.choice(EDGES)
        if r.random() < 0.3:
            spec["state"] = r.choice(("withdrawn", "revoked", "expired"))
            spec["effective_us"] = r.choice(EDGES)
        if r.random() >= 0.15:
            nodes[name] = spec
        return name

    roots = [make(1) for _ in range(r.choice((1, 1, 2, 3)))]
    defined = sorted(nodes, key=lambda n: int(n[1:]))
    for name in defined:
        later = [other for other in defined if int(other[1:]) > int(name[1:]) and other not in nodes[name]["parents"]]
        if later and r.random() < 0.15:
            nodes[name]["parents"].append(r.choice(later))
    nodes["R"] = {"parents": roots}
    if r.random() < 0.1:
        nodes["R"]["admitted_us"] = r.choice(EDGES)   # the cited record itself may have come after the attempt
    if r.random() < 0.15:
        nodes["R"]["effective_us"] = r.choice(EDGES)   # ... or become current after it
    if r.random() < 0.1:
        nodes["R"]["state"], nodes["R"]["effective_us"] = r.choice(("withdrawn", "revoked", "expired")), r.choice(EDGES)
    if r.random() < 0.1:
        nodes["R"]["damage"] = r.choice(("not_a_list", "absent"))
        nodes["R"]["parents"] = []
    elif r.random() < 0.05:
        nodes["R"]["extra_raw"] = [{"record_id": 5, "version": "v1"}]
    reachable, queue = {"R"}, ["R"]
    while queue:
        for parent in nodes[queue.pop()]["parents"]:
            if parent in nodes and parent not in reachable:
                reachable.add(parent)
                queue.append(parent)
    row = {"id": "G%03d" % index, "case": "generated ancestry %d" % index, "nodes": {name: spec for name, spec in nodes.items() if name in reachable}}
    for name in sorted(row["nodes"]):
        # other versions of the same record (probability 0.15 for each record): they rest on the same parents, are admitted, current or not, at the edges, and sometimes have a time that cannot be read
        if r.random() < 0.15:
            for version in r.sample(SIBLINGS, r.choice((1, 1, 2))):
                row["nodes"]["%s@%s" % (name, version)] = sibling(r, row["nodes"][name])
    if "damage" in nodes["R"] or "extra_raw" in nodes["R"]:
        row["gateway_only"] = True   # the semantic checks read records that the schema has accepted: a parent that cannot be read, or no list of parents, is the schema's finding
    return row


SIBLINGS = ("v2", "v3", "v01", "latest")


def sibling(r, base):
    """Another version of a record, resting on the same parents as the base node. It is admitted at the edges of the attempt or six hours before, current or not, and may carry a time that cannot be
    compared exactly or an admission status other than admitted."""
    spec = {"parents": list(base["parents"])}
    if r.random() < 0.6:
        spec["admitted_us"] = r.choice(EDGES)
    if r.random() < 0.5:
        spec["state"], spec["effective_us"] = r.choice(("withdrawn", "revoked", "expired")), r.choice(EDGES)
    elif r.random() < 0.3:
        spec["effective_us"] = r.choice(EDGES)
    for clock, chance in (("admitted", 0.15), ("ingested", 0.1), ("effective", 0.1)):
        if r.random() < chance:
            spec[clock + "_text"] = UNREADABLE
    if r.random() < 0.05:
        spec["admission_status"] = "quarantined"
    return spec


# ---------------------------------------------------------------------- D. versions
def version_row(r, index):
    names = r.sample(NAMES, r.choice((1, 2, 2, 3, 4)))
    versions = []
    for name in names:
        spec = {"v": name}
        if r.random() < 0.6:
            spec["admitted_us"] = r.choice(EDGES)
        if r.random() < 0.15:
            spec["ingested_us"] = r.choice(EDGES)
        if r.random() < 0.55:
            spec["state"] = r.choice(STATES[1:])
            spec["effective_us"] = r.choice(EDGES)
        elif r.random() < 0.25:
            spec["effective_us"] = r.choice(EDGES)
        if r.random() < 0.08:
            spec["effective_text"] = UNREADABLE
        if r.random() < 0.06:
            spec["admitted_text"] = UNREADABLE
        if r.random() < 0.05:
            spec["ingested_text"] = UNREADABLE
        if r.random() < 0.05:
            spec["admission_status"] = "quarantined"
        versions.append(spec)
    return {"id": "G%03d" % index, "case": "generated versions %d" % index, "versions": versions, "cited": r.choice(names), "queries": []}


def query_instants(row):
    """The instants at which the effective version of a generated row is asked: the attempt, and one microsecond either side of every time a version was admitted, ingested or took effect."""
    found = {0}
    for v in row["versions"]:
        for key in ("admitted_us", "ingested_us", "effective_us"):
            if key in v:
                found.update({v[key] - US, v[key], v[key] + US})
    return sorted(found)


# ---------------------------------------------------------------------- C. review
def review_row(r, index):
    approval = r.choice((HOUR, 30 * 60 * SECOND, 1, -1, 0, 2 * HOUR))
    log = []
    for _ in range(r.choice((1, 1, 2, 3, 4))):
        item = {"at_us": r.choice((-HOUR, -US, 0, US, approval - US, approval, approval + US, 90 * 60 * SECOND)), "spelling": r.choice(SPELLINGS)}
        if r.random() < 0.15:
            item["actor"] = "requestor"
        if r.random() < 0.1:
            item["packet"] = "PKT-0417 v1"
        if r.random() < 0.1:
            item["action"] = "commented"
        if r.random() < 0.08:
            item = {"time_text": UNREADABLE}
        log.append(item)
    row = {"id": "G%03d" % index, "case": "generated review %d" % index, "log": log, "approval_us": approval, "approval_spelling": r.choice(SPELLINGS)}
    if r.random() < 0.1:
        row["history_us"] = r.choice((approval - US, approval, approval + US))
    return row


# ---------------------------------------------------------------------- B. quantity
def decimal_text(r, digits):
    """A decimal number with `digits` digits after the point, that the strict reader accepts (a double holds every digit)."""
    whole = r.choice((0, 1, 17, 18, 19, 2 ** 50 - 3, 18400))
    tail = "".join(r.choice("0123456789") for _ in range(digits))
    return "%d.%s" % (whole, tail) if tail else str(whole)


NOMINAL = {"hold": 1, "release": 18400}
CAPS = {"hold": ("20", "2.3", "20.5", "2251799813685249.5", "int:9007199254740993"), "release": ("36800", "36800.5", "int:36801")}
#: One microsecond after, at, and one microsecond before the attempt of each flow.
AROUND = {"hold": ("2026-11-23T10:03:00.000001Z", "2026-11-23T10:03:00Z", "2026-11-23T10:02:59.999999Z"),
          "release": ("2026-11-23T16:00:05.000001Z", "2026-11-23T16:00:05Z", "2026-11-23T16:00:04.999999Z")}


def named(effects):
    """The effects with an id of their own (E0, E1, ...): a text or a pair becomes {id, q, units?}, so that a version may list them in another order."""
    return [{"id": "E%d" % index, "q": item} if isinstance(item, str) else {"id": "E%d" % index, "q": item[0], "units": item[1]} for index, item in enumerate(effects)]


def later_versions(r, flow, effects, outcome):
    """One or two later versions of a receipt whose effects are named: each lists them in another order, with another quantity for each, sometimes with one fewer and sometimes with one more. It keeps the
    outcome of the receipt or, from a partial one, becomes completed (and every later version stays completed: no version goes back from a terminal outcome), and it may carry a verification time or an
    observation time of its own."""
    versions, closed = [], outcome != "partial"
    for number in range(r.choice((1, 2))):
        items = [dict(item, q=r.choice(("1e-17", "0.5", "19", "2.25", "0.1"))) for item in effects]
        if len(items) > 1 and r.random() < 0.2:
            items.pop(r.randrange(len(items)))
        if r.random() < 0.3:
            items.append({"id": "X%d" % number, "q": r.choice(("1e-17", "0.5", "2.25"))})
        r.shuffle(items)
        version = {"effects": items}
        if not closed and r.random() < 0.5:
            version["outcome"], closed = "completed_verified", True
        elif closed and outcome == "partial":
            version["outcome"] = "completed_verified"
        if r.random() < 0.3:
            version["verified"] = r.choice(AROUND[flow])
        if r.random() < 0.2:
            version["observed"] = r.choice(AROUND[flow])
        versions.append(version)
    return versions


def quantity_row(r, index):
    from eahs.model import loads_strict

    flow = r.choice(("hold", "release"))
    effects = []
    for _ in range(r.choice((1, 2, 2, 3, 4))):
        for _ in range(20):
            text = r.choice(("1e-17", "1e-9", "0.5", "0.125", "2.25", "19", "18400", "17.5", "0.1", "0.2", "0.3", decimal_text(r, r.choice((0, 1, 3, 6)))))
            try:
                loads_strict(text)
            except ValueError:
                continue
            break
        item = text if r.random() > 0.15 else [text, "EUR" if flow == "hold" else "holds"]
        effects.append(item)
    prior = {"effects": effects}
    if r.random() < 0.25:
        prior["outcome"] = "partial"
    elif r.random() < 0.1:
        prior = {"effects": [], "outcome": r.choice(("cancelled", "rejected"))}
    if prior["effects"] and r.random() < 0.2:
        prior["effects"] = named(effects)
        prior["later_versions"] = later_versions(r, flow, prior["effects"], prior.get("outcome"))
    elif prior["effects"] and r.random() < 0.1:
        # an effect with an id of its own beside the effects that are known by their place: an id that reads like a place is not the place
        prior["effects"] = list(prior["effects"]) + [{"id": r.choice(("0", "1", "E0")), "q": r.choice(("0.5", "1e-17", "2.25"))}]
    if r.random() < 0.2:
        prior["observed"] = r.choice(AROUND[flow])
    if r.random() < 0.2 or prior.get("outcome") in ("cancelled", "rejected"):
        prior["verified"] = r.choice(AROUND[flow])
    row = {"id": "G%03d" % index, "case": "generated quantity %d" % index, "flow": flow, "cap": r.choice(CAPS[flow]), "prior": prior}
    if r.random() < 0.2:
        same = r.random() < 0.5
        row["also"] = {"effects": [r.choice(("0.5", "1", "2.25"))], "name": "PRIOR2", "same_attempt": same}
        if r.random() < 0.4:
            row["also"]["outcome"] = r.choice(("partial", "completed_verified"))
        if not same and r.random() < 0.3:
            row["also"]["copies"] = r.choice((2, 3, 5))
        if r.random() < 0.15:
            row["also"]["other_grant"] = True
            if r.random() < 0.5:
                row["other_scope"] = "tenant:calder-works/OTHER-SCOPE"
        if r.random() < 0.25:
            row["also"]["effects"] = named(row["also"]["effects"])
            row["also"]["later_versions"] = later_versions(r, flow, row["also"]["effects"], row["also"].get("outcome", prior.get("outcome")))
    if flow == "hold" and r.random() < 0.2:
        row["cap2"] = r.choice(("5", "20", "2.5", "19.5"))
        row["newer_grant"] = r.random() < 0.7
        if row["newer_grant"]:
            prior["grant_version"] = r.choice((1, 2))
            if "also" in row and not row["also"].get("other_grant"):
                row["also"]["grant_version"] = r.choice((1, 2))
    return row


def receipt_row(r, index):
    """A hold whose earlier attempt is one receipt with one to three later versions: every effect has an id, a version lists some of them (and sometimes one more) in any order with quantities of its own,
    and each version has its own outcome (never going back from a completed one), its own verification time and its own observation time, around the attempt. The limit is one that these amounts reach."""
    ids = ["A", "B", "C"][: r.choice((1, 2, 3))]
    quantities = ("0.5", "1", "2.25", "1e-17", "0.125")

    def listed(first):
        items = [{"id": name, "q": r.choice(quantities)} for name in ids if first or r.random() < 0.8]
        if not first and r.random() < 0.25:
            items.append({"id": "D", "q": r.choice(quantities)})
        r.shuffle(items)
        return items or [{"id": ids[0], "q": r.choice(quantities)}]
    outcome = "partial" if r.random() < 0.5 else None
    prior = {"effects": listed(True), "later_versions": []}
    if outcome:
        prior["outcome"] = outcome
    if r.random() < 0.6:
        prior["verified"] = r.choice(AROUND["hold"])
    if r.random() < 0.25:
        prior["observed"] = r.choice(AROUND["hold"])
    closed = outcome is None
    for _ in range(r.choice((1, 2, 3))):
        version = {"effects": listed(False)}
        if outcome == "partial":
            if closed or r.random() < 0.5:
                version["outcome"], closed = "completed_verified", True
        if r.random() < 0.6:
            version["verified"] = r.choice(AROUND["hold"])
        if r.random() < 0.3:
            version["observed"] = r.choice(AROUND["hold"])
        prior["later_versions"].append(version)
    return {"id": "G%03d" % index, "case": "generated receipt versions %d" % index, "flow": "hold", "cap": r.choice(("2", "3", "3.5", "4", "5", "6.25", "7", "9")), "prior": prior}


def exact_cap_row(r, index):
    """A row whose earlier attempt holds exactly what the limit allows before the new action, plus, half of the time, the smallest amount a decimal text can add (1e-17): the limit is reached or is exceeded
    by that amount, and nothing else tells the two apart. The same boundary the matrices try by hand, at a random place and with the effects in a random order."""
    from fractions import Fraction

    from eahs.model import loads_strict
    from invariant_oracles import decimal_text as shown, exact

    flow = r.choice(("hold", "release"))
    cap = r.choice(CAPS[flow])
    allowance = exact(cap) - NOMINAL[flow]
    pieces = [Fraction(1, 2), allowance - Fraction(1, 2)] if allowance > 1 and r.random() < 0.5 else [allowance]
    try:
        for piece in pieces:
            loads_strict(shown(piece))
    except ValueError:
        pieces = [allowance]   # a double does not hold the split (near 2**53): the whole allowance in one effect
    effects = [shown(piece) for piece in pieces]
    if r.random() < 0.5:
        effects.append("1e-17")
    r.shuffle(effects)
    return {"id": "G%03d" % index, "case": "generated boundary %d" % index, "flow": flow, "cap": cap, "prior": {"effects": effects}}


#: Limits on an age, in hours, as the strict reader reads them: whole, binary-looking, not exact in binary, and a hair either side of a whole number of microseconds.
AGE_LIMITS = ("24", "72", "8760", "0.5", "0.1", "0.3333333333333333", "1e-6", "7.2e-4", "1.25e-8", "2.7777777777777777e-10", "5.555555555555555e-10", "1.9444444444444442e-9")


def freshness_row(r, index):
    """A record whose age is the largest whole number of microseconds that is within the limit, or one more, or one less, or a few more (the boundary of the exact comparison), judged in one of the three places
    that judge an age (the commit check by the policy of the record, a precondition, the stale label of a gap)."""
    from invariant_oracles import exact

    limit = r.choice(AGE_LIMITS)
    boundary = int(exact(limit) * 3600 * SECOND)
    age = max(0, boundary + r.choice((-2, -1, 0, 0, 1, 1, 2)))
    return {"id": "G%03d" % index, "case": "generated age %d" % index, "flow": "freshness", "via": r.choice(("policy", "rule", "label")), "limit": limit, "age_us": age}


def spelled(limit):
    """The same limit written other ways that the strict reader reads as the same number: in full, in scientific form, and with a trailing zero where it is whole."""
    from decimal import Decimal

    exact = Decimal(limit)
    ways = {limit, format(exact, "f"), format(exact, "E")}
    if "." not in limit and "e" not in limit.lower():
        ways.add(limit + ".0")
    return sorted(ways)
