"""Reference commit-time check for the synthetic examples.

This is a small, pure function that shows the questions an action gateway must ask at commit. It is not an
implementation of a gateway: it has no state of its own, no concurrency control and no connection to a target.

Every decision is made as of the attempt (`attempted_at`). Information counts only if it was available then:
evidence admitted at or before the attempt, and a revocation observation made at or before it. A time that is
missing, tagged unknown or malformed never passes. The attempt is blocked, and the reason names the time to supply.
Equality counts as available: a time equal to `attempted_at` was reached when the attempt was made.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from fractions import Fraction
from typing import Collection, Dict, Iterable, List, Optional, Tuple, Union

from .model import Instance, Key, Model, VersionOrderError, ambiguous_versions, claims_of, is_later, ordered, payload_of, resolve_pointer, version_problems

# The same shape as the schema's date-time pattern: a zone designator is required. ASCII digits only: \d would also match the digits of other scripts.
_RFC3339 = re.compile(r"(\d{4})-(\d{2})-(\d{2})[Tt](\d{2}):(\d{2}):(\d{2})(?:\.(\d+))?(?:([Zz])|([+-])(\d{2}):(\d{2}))", re.ASCII)


def parse_time(value) -> Optional[datetime]:
    """An aware datetime for an RFC 3339 timestamp, or None if it cannot be compared exactly.

    None means missing, tagged unknown, malformed, without a zone, with a zone offset that is not a real offset (hours 00-23, minutes
    00-59), or finer than a microsecond: a time is compared to the microsecond, and a fraction beyond that which is not zero would be
    rounded down, so that an observation made after the attempt could look as if it had been made at it. A time that cannot be
    compared exactly is not trusted.
    """
    if not isinstance(value, str):
        return None
    match = _RFC3339.fullmatch(value)
    if match is None:
        return None
    year, month, day, hour, minute, second = (int(match.group(i)) for i in range(1, 7))
    fraction = match.group(7) or ""
    if fraction[6:].strip("0"):
        return None
    micro = int(fraction[:6].ljust(6, "0"))
    try:
        zone = timezone.utc
        if match.group(9):
            offset_hours, offset_minutes = int(match.group(10)), int(match.group(11))
            if offset_hours > 23 or offset_minutes > 59:
                return None
            offset = timedelta(hours=offset_hours, minutes=offset_minutes)
            zone = timezone(offset if match.group(9) == "+" else -offset)
        return datetime(year, month, day, hour, minute, second, micro, tzinfo=zone)
    except ValueError:
        return None


def ts(value: str) -> datetime:
    """Parse an RFC 3339 timestamp into an aware datetime. Raises ValueError for anything else."""
    parsed = parse_time(value)
    if parsed is None:
        raise ValueError("%r is not an RFC 3339 timestamp with a time zone" % (value,))
    return parsed


def time_problem(value) -> Optional[str]:
    """Why `value` is not a time that can be compared exactly, as words that finish the sentence "has a time that ...", or None when it is one.

    A time that is valid except for digits beyond the sixth fractional digit cannot be compared exactly (it is never rounded): that is not the fault of a text that is not an RFC 3339 time with a zone, and the
    two are told apart here so that every message says the one that is true.
    """
    if parse_time(value) is not None:
        return None
    match = _RFC3339.fullmatch(value) if isinstance(value, str) else None
    if match is not None and (match.group(7) or "")[6:].strip("0"):
        if parse_time(value[:match.start(7)] + match.group(7)[:6] + value[match.end(7):]) is not None:
            return "cannot be compared exactly (it is finer than a microsecond: at most six fractional digits are read, and a finer time is never rounded)"
    return "is not an RFC 3339 time with a zone"


def same_instant(first, second) -> bool:
    """Whether two timestamps name the same instant, however each is written: 10:00:00Z, 11:00:00+01:00 and 10:00:00.000+00:00 are one instant.

    A time that cannot be compared exactly (see `parse_time`) is the same as another only when the two are written alike.
    """
    a, b = parse_time(first), parse_time(second)
    return a == b if a is not None and b is not None else first == second


@dataclass
class Reason:
    code: str
    message: str

    def as_dict(self) -> dict:
        return {"code": self.code, "message": self.message}


GATE_CODES = (
    "GRANT_REVOKED", "REVOCATION_NOT_YET_OBSERVED", "REVOCATION_TIME_UNKNOWN", "REVOCATION_UNVERIFIED",
    "GRANT_EXPIRED", "GRANT_NOT_YET_VALID", "GRANT_TIME_UNKNOWN", "GRANT_SUPERSEDED", "GRANT_NOT_BOUND",
    "ACTION_NOT_PERMITTED", "TARGET_NOT_PERMITTED", "PARAMETER_NOT_PERMITTED",
    "EVIDENCE_UNRESOLVED", "EVIDENCE_NOT_YET_ADMITTED", "EVIDENCE_TIME_UNKNOWN", "EVIDENCE_NOT_CURRENT", "EVIDENCE_STALE",
    "PRECONDITION_UNDEFINED", "PRECONDITION_FAILED", "PER_ACTION_LIMIT", "CUMULATIVE_LIMIT",
)


@dataclass
class Decision:
    allow: bool
    reasons: List[Reason] = field(default_factory=list)
    reserve: Optional[dict] = None

    @property
    def codes(self) -> List[str]:
        return [r.code for r in self.reasons]

    def as_dict(self) -> dict:
        out = {"decision": "ALLOW" if self.allow else "BLOCK", "reasons": [r.as_dict() for r in self.reasons]}
        if self.reserve:
            out["reserve"] = self.reserve
        return out


@dataclass
class LedgerEntry:
    grant_id: str
    accounting_scope: str
    units: str
    quantity: Union[int, float, Fraction]   # a number, exact as stated: the amount of the proposal as written, or the exact sum of the structured effects (an integer when it is whole, otherwise a Fraction); infinity stands for an attempt whose amount could not be read, which counts without limit
    state: str          # consumed | reserved
    start: Optional[datetime]   # None: the attempt's time is unknown, so the entry counts in every window (the conservative reading)
    receipt: str = ""


def action_quantity(proposal: dict, units: str) -> Optional[float]:
    """Quantity a proposal would consume in `units` (EUR from the amount parameter; one per action for counted units).

    None when the proposal states no readable amount in EUR: a limit in EUR cannot then be checked, and the check blocks. An amount
    is readable when it is one number that is finite and not negative. A negative amount would give capacity back to the limit
    instead of using it, a parameter that is stated twice leaves it unclear which amount counts, and neither is guessed. The amount
    is returned as it is written (an integer stays an integer), so that nothing is rounded before it is compared.
    """
    if units == "EUR":
        amounts = [p.get("value") for p in _list(_object(proposal.get("action")).get("typed_parameters")) if isinstance(p, dict) and p.get("name") == "amount_eur"]
        if len(amounts) != 1 or isinstance(amounts[0], bool) or not isinstance(amounts[0], (int, float)):
            return None
        amount = amounts[0]
        if isinstance(amount, float) and not math.isfinite(amount):
            return None
        return amount if amount >= 0 else None
    return 1.0


def shortest_decimal(value: float) -> Decimal:
    """A double read as the decimal text that wrote it (`repr`, its shortest text): 0.1 is one tenth, and not the 0.1000000000000000055... that the double holds.

    This is the one place that reads a double so, for a decision (`exact_quantity`) as for the validator's comparison of the figures of a claim with the content it rests on. The strict reader holds every number it accepts
    to this reading (it refuses a number that a double cannot print back as written), so no number of a record has been rounded on the way in.
    """
    return Decimal(repr(value))


def exact_quantity(value) -> Fraction:
    """A number as it was written, exactly: an integer, a `Fraction` or a `Decimal` as it is, any other number by its shortest decimal text (`shortest_decimal`), so that 0.1 and 0.2 add up to 0.3 and a number beyond the 53 bits of a double is not rounded.

    This is the one place where a number that a decision depends on is read: the amount of a proposal, a limit, the quantity of a structured effect, a ledger quantity, the number of a rule, a limit on an age and the
    figures that a response shares with a claim are all compared, added and shown through it, and nothing converts one of them to a double before the last decision. A double comes into a decision only as the text that
    wrote it (`repr`), which the strict reader has already held to the number itself.
    """
    if isinstance(value, Fraction):
        return value
    if isinstance(value, Decimal):
        return Fraction(value)
    return Fraction(value) if isinstance(value, int) else Fraction(shortest_decimal(value))


def ledger_number(value: Fraction):
    """The quantity that a ledger holds for an exact sum: the integer when the sum is whole, and otherwise the exact fraction. Never a double."""
    return int(value) if value.denominator == 1 else value


def larger_quantity(first, second):
    """The larger of two ledger quantities, compared exactly (`exact_quantity`), and the first when they are equal. A quantity without limit (infinity: an amount that could not be read) is the larger.

    Python compares a double with a `Fraction` by the binary value of the double, so 0.1 would outrank 1/10 + 10**-20, which is larger as it was written: the comparison is made on the exact readings.
    """
    for unlimited in (first, second):
        if isinstance(unlimited, float) and math.isinf(unlimited) and unlimited > 0:
            return unlimited
    return second if exact_quantity(second) > exact_quantity(first) else first


def _plain(value: Optional[Fraction]):
    """A sum as the plain number a reader expects: an integer when it is one, infinity when it was without limit (None). This is what a reservation shows (`counted_before`), and nothing is decided on it."""
    if value is None:
        return float("inf")
    if value.denominator == 1:
        return int(value)
    try:
        return float(value)
    except OverflowError:
        return int(value)


def _used(entries: List["LedgerEntry"]) -> Optional[Fraction]:
    """What the entries hold together, exactly. None when one of them is without limit (an attempt whose amount could not be read)."""
    total = Fraction(0)
    for entry in entries:
        if isinstance(entry.quantity, float) and math.isinf(entry.quantity):
            return None
        total += exact_quantity(entry.quantity)
    return total


def _over(used: Optional[Fraction], qty, cap) -> bool:
    """Whether what is already used (None: without limit) plus this amount is more than the cap, compared exactly."""
    if isinstance(cap, float) and math.isinf(cap):
        return cap < 0
    if used is None:
        return True
    return used + exact_quantity(qty) > exact_quantity(cap)


def _object(value) -> dict:
    return value if isinstance(value, dict) else {}


def _list(value) -> list:
    return value if isinstance(value, list) else []


def _record(model: Model, ref) -> Optional[Instance]:
    ref = _object(ref)
    record_id, version = ref.get("record_id"), ref.get("version")
    if not isinstance(record_id, str) or not isinstance(version, str):
        return None
    return model.get("C02", record_id, version)


def availability_problem(record: Instance, at: datetime, moment: str = "the attempt") -> Optional[Reason]:
    """Why the record could not be relied on at `at` because it had not been admitted by then, or None if it was available.

    A record is available from the later of its admission time and its ingestion time. The business event it
    describes does not matter here: an event is not known to the system until a record of it has been admitted.
    `moment` names what `at` is in the messages: the attempt of a commit check, or the as-of time of a decision packet.
    """
    label = "%s %s" % (record.id, record.version)
    admission, times = _object(record.data.get("producer_admission")), _object(record.data.get("times"))
    if admission.get("admission_status") != "admitted":
        return Reason("EVIDENCE_NOT_YET_ADMITTED", "%s has admission status %r, not 'admitted'" % (label, admission.get("admission_status")))
    stamps = [("admitted", admission.get("admission_time")), ("ingested", times.get("ingestion"))]
    late = [(name, value) for name, value in stamps if parse_time(value) is not None and parse_time(value) > at]
    if late:
        return Reason("EVIDENCE_NOT_YET_ADMITTED", "%s was %s at %s, after %s" % (label, late[0][0], late[0][1], moment))
    unknown = [name for name, value in stamps if parse_time(value) is None]
    if unknown:
        return Reason("EVIDENCE_TIME_UNKNOWN", "the time %s was %s is missing or unknown, so it cannot be shown to have been available at %s" % (label, unknown[0], moment))
    return None


@dataclass(frozen=True)
class Unresolved:
    """A parent that a record declares and that is not a record of the set.

    `child` is the key of the record that declares it, `path` the place of the declaration inside that record, and `record_id` and `version` are what it declares, as written. A declaration that cannot be read
    (an id that is not text, an item that is not an object, or no list of parents at all) names no record, and is unresolved all the same: it is never dropped from the traversal.
    """
    child: Key
    path: str
    record_id: object
    version: object


@dataclass(frozen=True)
class Declaration:
    """One declaration of a parent as it is written, and the record it names (None when no record of the set has that identity). `index` is its place in the list, and None for a list that cannot be read."""
    owner: Key
    index: Optional[int]
    path: str
    record_id: object
    version: object
    parent: Optional[Instance]


@dataclass
class Ancestry:
    """What a record declares it rests on (`resolve_declared_ancestry`)."""
    record: Instance
    resolved: List[Instance]            # the records of the set that it rests on, at any depth: nearest first, by identity within one distance, and once each
    unresolved: List[Unresolved]        # every declaration, at any depth, that names no record of the set
    cyclic: bool                        # whether the record is among its own ancestors
    declarations: List[Declaration]     # every declaration that was read, with the record it names


def resolve_declared_ancestry(model: Model, record: Instance) -> Ancestry:
    """What `record` declares it rests on: the parents it names, and theirs in turn, both the ones that resolve and the ones that do not.

    This is the one place that reads the parents a record declares, and every consumer asks it: the commit check, the evidence that a precondition may read, and the lineage, reference and lifecycle checks of the validator.
    A parent is resolved by its exact identity, a record id and a version, to a record of the set. The traversal goes level by level, nearest first, and the records of one level are taken in the order of their identities, so that
    neither the order in which a record lists its parents nor the order in which the records were read decides anything. A parent that is not a record of the set stays in the answer, with the identity it declares and the place
    that declares it: it is never dropped from the traversal. A declaration that cannot be read (a parent whose id is not text, a list of parents that is not a list or is missing) is an unresolved entry of its own, and
    the parents that can be read beside it are followed all the same.

    A parent that is the record itself (the record is among its own ancestors) is not unresolved: it is left out of `resolved`, `cyclic` says so, and the traversal goes no further through it.
    """
    resolved: List[Instance] = []
    unresolved: List[Unresolved] = []
    declarations: List[Declaration] = []
    cyclic = False
    seen = {record.key}
    level = [record]
    while level:
        found: Dict[Key, Instance] = {}
        for owner in level:
            lineage = owner.data.get("lineage")
            listed = isinstance(lineage, dict) and "parent_references" in lineage
            parents = lineage["parent_references"] if listed else None
            if not isinstance(parents, list):
                path = "/lineage/parent_references" if listed else "/lineage"
                declarations.append(Declaration(owner.key, None, path, None, None, None))
                unresolved.append(Unresolved(owner.key, path, None, None))
                continue
            for index, item in enumerate(parents):
                ref = item if isinstance(item, dict) else {}
                path = "/lineage/parent_references/%d" % index
                parent = model.get("C02", ref.get("record_id"), ref.get("version"))
                declarations.append(Declaration(owner.key, index, path, ref.get("record_id"), ref.get("version"), parent))
                if parent is None:
                    unresolved.append(Unresolved(owner.key, path, ref.get("record_id"), ref.get("version")))
                elif parent.key == record.key:
                    cyclic = True
                elif parent.key not in seen:
                    seen.add(parent.key)
                    found[parent.key] = parent
        level = sorted(found.values(), key=lambda r: (r.id, r.version))
        resolved.extend(level)
    return Ancestry(record, resolved, unresolved, cyclic, declarations)


def declared_inputs(model: Model, record: Instance) -> List[Instance]:
    """The records that `record` names as its parents, and theirs in turn: every input it rests on that exists in the set, nearest first and once each (`resolve_declared_ancestry`).

    A parent that does not exist is not in this list: it is in `Ancestry.unresolved`, and `unresolved_input_problems` says so. A damaged list of parents names none that can be followed.
    """
    return list(resolve_declared_ancestry(model, record).resolved)


def unresolved_input_problems(model: Model, record: Instance) -> List[Reason]:
    """Why a record cannot be relied on because an input it declares is not a record of the set: one reason, EVIDENCE_UNRESOLVED, for each declaration that does not resolve, at any depth.

    A record that rests on an input that cannot be found rests on something that nothing can show to have been available or current, so it is not relied on. Each reason names the input as it is declared and the
    place that declares it, so that it can be corrected where it is written.
    """
    label = "%s %s" % (record.id, record.version)
    out: List[Reason] = []
    for gone in resolve_declared_ancestry(model, record).unresolved:
        where = "%s %s at %s" % (gone.child[1], gone.child[2], gone.path)
        at_an_item = gone.path.rsplit("/", 1)[-1].isdigit()   # a declaration in the list, and not the list as a whole
        if isinstance(gone.record_id, str) and isinstance(gone.version, str):
            out.append(Reason("EVIDENCE_UNRESOLVED", "%s is derived from an input that does not exist: %s %s (declared by %s)" % (label, gone.record_id, gone.version, where)))
        elif not at_an_item:
            out.append(Reason("EVIDENCE_UNRESOLVED", "%s cannot be shown to rest on what it declares: the list of parents of %s %s is missing or is not a list (at %s)" % (label, gone.child[1], gone.child[2], gone.path)))
        else:
            out.append(Reason("EVIDENCE_UNRESOLVED", "%s is derived from an input that cannot be read as a record identity, a record id and a version that are both text (declared by %s)" % (label, where)))
    return out


def input_availability_problems(model: Model, record: Instance, at: datetime, moment: str = "the attempt") -> List[Reason]:
    """Why a record that was available itself could not be relied on at `at`: it is derived from inputs that were not. One reason for each declared input, at any depth, that was not available, in the order
    of their identities, so that the order in which a record lists its parents decides nothing. None when every input it rests on was available.

    A derived record is built from its parents, so the record cannot be relied on before they could be. A record that names an input which arrived later does not stand in for that input.
    """
    out: List[Reason] = []
    for parent in sorted(declared_inputs(model, record), key=lambda r: (r.id, r.version)):
        problem = availability_problem(parent, at, moment)
        if problem is not None:
            out.append(Reason(problem.code, "%s %s is derived from an input that was not available: %s" % (record.id, record.version, problem.message)))
    return out


def lifecycle_problem(record: Instance, at: datetime) -> Optional[Reason]:
    """Why the record was not current in its lifecycle at `at`, or None if its lifecycle allowed use.

    A non-current state (superseded, withdrawn, revoked, expired) applies from its effective time. The record has
    one time per lifecycle state, so it cannot separate when a change took effect from when it became known:
    blocking from the effective time is the conservative reading.
    """
    label = "%s %s" % (record.id, record.version)
    lifecycle = _object(record.data.get("lifecycle"))
    state, effective = lifecycle.get("state"), parse_time(lifecycle.get("effective_time"))
    if effective is None:
        return Reason("EVIDENCE_TIME_UNKNOWN", "the time %s took lifecycle state %r is missing or unknown, so its state at the attempt cannot be established" % (label, state))
    if state == "current":
        if effective > at:
            return Reason("EVIDENCE_NOT_CURRENT", "%s became current at %s, after the attempt" % (label, lifecycle["effective_time"]))
        return None
    if effective > at:
        return None
    return Reason("EVIDENCE_NOT_CURRENT", "%s was %s at %s" % (label, state, lifecycle["effective_time"]))


def is_current_at(record: Instance, at: datetime) -> bool:
    """A record is current at `at` unless a non-current lifecycle state had already taken effect. Unknown times are not current."""
    return lifecycle_problem(record, at) is None


#: The instant at which a record is judged "as the records now stand" when none of its versions states a time that can be read. When some do, it is the latest of them (`effective_c02_version`): a time that a UTC date cannot
#: hold, such as 9999-12-31T23:59:59-23:59, lies after any date that could be named here.
HORIZON = datetime.max.replace(tzinfo=timezone.utc)


@dataclass(frozen=True)
class EffectiveVersion:
    """Which version of a C02 record stands at an instant (`effective_c02_version`).

    `status` is NONE (no version is in force), ONE, CONFLICT (two or more are in force together) or UNORDERED (the versions cannot be put in order). `versions` are the version in force (ONE), the versions in force
    together (CONFLICT) or the versions that exist, or may exist (UNORDERED), in the order of their numbers and then of their names. `unreadable` are the versions whose time cannot be compared exactly and whose
    standing could change the answer: the answer then stands only if they are shown not to be in force.
    """
    status: str
    versions: Tuple[str, ...]
    unreadable: Tuple[str, ...]


def _fact(problem: Optional[Reason], false_code: str) -> Optional[bool]:
    """What a problem says about a fact: True when there is none, False when it is `false_code`, and None when it is a time that cannot be read."""
    if problem is None:
        return True
    return False if problem.code == false_code else None


def effective_c02_version(model: Model, record_id: str, at: Optional[datetime] = None) -> EffectiveVersion:
    """Which version of the C02 record `record_id` is in force at `at` (None: as the records now stand, which is at the latest time that its versions state and that can be read, `c02_change_times`: nothing changes
    after it), as exactly one answer.

    A version is in force when it had been admitted and ingested by `at` (`availability_problem`) and its lifecycle allowed use then (`lifecycle_problem`): these two are the rules of every other check, and nothing here
    restates them. A fact that rests on a time that cannot be compared exactly is not established, and a version whose standing is not established is neither in force nor ruled out.

    The answer is CONFLICT when two or more versions are in force, whatever their names: nothing says which one stands, no supersession is invented, and nothing chooses the highest version, the last file or the last
    record read. Otherwise it is UNORDERED when the versions that exist, or may exist because a time that decides it cannot be read, cannot be put in order (`model.version_problems`: two names share a place, or one has
    none), and ONE or NONE as one version or none is in force. The answer reads only what had been admitted, ingested and what had taken effect by `at`, so a decision made before a conflict is judged as it was.

    `unreadable` names the versions that could change the answer: every version whose standing is not established and, for UNORDERED, where the versions that certainly exist can be put in order, each version of unknown
    existence that takes part in the ambiguity (a name with no number is a partner of every other name, and two names that share a place are ambiguous together, though neither is alone). Where the versions that
    certainly exist cannot be put in order already, a version that is known not to be in force changes nothing, and it is not named.
    """
    if at is None:
        stated = c02_change_times(model, record_id)
        at = stated[-1] if stated else HORIZON
    versions = model.versions("C02", record_id)
    names = [v.version for v in versions]
    exists = {v.version: _fact(availability_problem(v, at), "EVIDENCE_NOT_YET_ADMITTED") for v in versions}
    allowed = {v.version: _fact(lifecycle_problem(v, at), "EVIDENCE_NOT_CURRENT") for v in versions}

    def standing(name: str) -> Optional[bool]:
        if exists[name] is False or allowed[name] is False:
            return False
        return None if exists[name] is None or allowed[name] is None else True

    in_force = [n for n in names if standing(n) is True]
    unreadable = [n for n in names if standing(n) is None]
    possible = [n for n in names if exists[n] is not False]
    if len(in_force) >= 2:
        return EffectiveVersion("CONFLICT", tuple(in_force), tuple(unreadable))
    if version_problems(possible):
        if not version_problems([n for n in names if exists[n] is True]):
            partners = set(ambiguous_versions(possible))
            unreadable = [n for n in names if standing(n) is None or (exists[n] is None and n in partners)]
        return EffectiveVersion("UNORDERED", tuple(possible), tuple(unreadable))
    return EffectiveVersion("ONE" if in_force else "NONE", tuple(in_force), tuple(unreadable))


def c02_change_times(model: Model, record_id: str) -> List[datetime]:
    """Every instant at which the answer of `effective_c02_version` for this record can change, earliest first: the times, of those that can be read, at which a version of it was admitted, ingested or took its lifecycle state.

    These are the times that `availability_problem` and `lifecycle_problem` read, and each of them is a boundary at which a fact changes and equality counts, so the answer is the same from one of them up to the next. A check
    that asks whether a conflict ever held asks the canonical function at each of them, and decides nothing of its own.
    """
    times = set()
    for version in model.versions("C02", record_id):
        data = version.data
        for stamp in (_object(data.get("producer_admission")).get("admission_time"), _object(data.get("times")).get("ingestion"), _object(data.get("lifecycle")).get("effective_time")):
            moment = parse_time(stamp)
            if moment is not None:
                times.add(moment)
    return sorted(times)


def _version_problems(model: Model, record: Instance, at: datetime) -> List[Reason]:
    """Why a version that was available, and whose own lifecycle allowed use, cannot be relied on at `at` because of the other versions of its record (`effective_c02_version`).

    EVIDENCE_NOT_CURRENT when the versions of the record are in conflict, or cannot be put in order, and this version is among those listed: nothing says which version stands. EVIDENCE_TIME_UNKNOWN when another version
    has a time that cannot be compared exactly and cannot be ruled out. A version that is the only one in force, with no version that could be, has no problem.
    """
    answer = effective_c02_version(model, record.id, at)
    label = "%s %s" % (record.id, record.version)
    out: List[Reason] = []
    if answer.status == "CONFLICT" and record.version in answer.versions:
        others = ", ".join(v for v in answer.versions if v != record.version)
        out.append(Reason("EVIDENCE_NOT_CURRENT", "%s is in force at the attempt together with %s of %s: two versions that are current at the same time are a lifecycle conflict, and nothing says which one stands" % (label, others, record.id)))
    elif answer.status == "UNORDERED" and record.version in answer.versions:
        why = "; ".join("%s %s" % problem for problem in version_problems(answer.versions))
        out.append(Reason("EVIDENCE_NOT_CURRENT", "the versions of %s that exist at the attempt (%s) cannot be put in order, so it cannot be said which one stands: %s" % (record.id, ", ".join(answer.versions), why)))
    if answer.unreadable:
        which = "version %s of %s" % (answer.unreadable[0], record.id) if len(answer.unreadable) == 1 else "each of the versions %s of %s" % (", ".join(answer.unreadable), record.id)
        out.append(Reason("EVIDENCE_TIME_UNKNOWN", "a time of %s (its admission, its ingestion or its lifecycle) is missing or cannot be compared exactly, so it cannot be ruled out that it is in force beside %s at the attempt" % (which, label)))
    return out


def input_lifecycle_problems(model: Model, record: Instance, at: datetime, judged: Collection[tuple] = ()) -> List[Reason]:
    """Why a record that was available and current itself could not be relied on at `at`: it is derived from inputs that were not current. One reason for each declared input, at any depth, whose
    lifecycle did not allow use at `at`, or whose versions cannot be relied on together (`_version_problems`), in the order of their identities, so that the order in which a record lists its parents decides nothing.
    None when every input it rests on was current.

    A derived record is built from its parents, so it cannot be relied on while a parent it declares is not current: the record and its parents each have a lifecycle of their own, and an input that has been
    replaced leaves the record that rests on it current until the record itself is replaced. Only declared inputs are followed, and only as they stand at `at`: a record that names no parent (an original,
    or a finding of a producer that computes outside the records) has none to lose, and a replacement of an input after `at` does not reach back into an attempt made before it.
    An input whose key is in `judged` is cited itself and is judged at its own citation, so it is not named a second time.
    """
    out: List[Reason] = []
    for parent in sorted(declared_inputs(model, record), key=lambda r: (r.id, r.version)):
        if parent.key in judged:
            continue
        own = lifecycle_problem(parent, at)
        for problem in [own] if own is not None else _version_problems(model, parent, at):
            out.append(Reason(problem.code, "%s %s is derived from an input that was not current: %s" % (record.id, record.version, problem.message)))
    return out


def availability_standing(model: Model, record: Instance, at: datetime, moment: str = "the attempt") -> List[Reason]:
    """Why a record cannot be relied on at `at` because it, or an input it declares, was not there to rely on: the first step that finds a problem, and only that step.

    (1a) The record itself had been admitted and ingested by then. (1b) Every input it declares, at any depth, is a record of the set (`unresolved_input_problems`) and had been admitted and ingested by then
    (`input_availability_problems`). A record that was not available is refused for that alone, and not again for what is wrong with its inputs. The lifecycle is `lifecycle_standing`.
    """
    own = availability_problem(record, at, moment)
    if own is not None:
        return [own]
    return unresolved_input_problems(model, record) + input_availability_problems(model, record, at, moment)


def lifecycle_standing(model: Model, record: Instance, at: datetime, judged: Collection[tuple] = ()) -> List[Reason]:
    """Why a record that was available cannot be relied on at `at` because of its lifecycle, or that of an input it declares: the first step that finds a problem, and only that step.

    (2) The record's own lifecycle and, where that allows use, the versions of its record taken together (`_version_problems`). (3) The same for each input it declares, at any depth (`input_lifecycle_problems`).
    """
    own = lifecycle_problem(record, at)
    if own is not None:
        return [own]
    return _version_problems(model, record, at) or input_lifecycle_problems(model, record, at, judged)


def usable_at(record: Instance, at: datetime, model: Optional[Model] = None) -> bool:
    """A record can support a precondition at `at` only if it had been admitted and was still current. Given the `model`, it also needs every input it declares to exist and to have been available and current, and the
    versions of the record, and of each input, to be relied on together: the same judgement that the commit check makes of the evidence it cites (`availability_standing`, `lifecycle_standing`)."""
    if model is None:
        return availability_problem(record, at) is None and lifecycle_problem(record, at) is None
    return not (availability_standing(model, record, at) or lifecycle_standing(model, record, at))


def hours_limit(value) -> Optional[Fraction]:
    """A limit in hours, exactly as it was written, or None when it is not a limit that an age can be compared with: a real number (not true or false), finite and not negative.

    This is the one place that reads a limit on an age: the freshness policy of a record (`freshness_max_age`), the rule of a precondition on fresh evidence and the registry, which is held to the same test when it is
    read (`model._hours`). The limit is made exact here, and an age is a whole number of microseconds (`age_hours`), so a double never stands between the two: a limit that is a hair under an age is under it.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        readable = math.isfinite(value) and value >= 0
    except OverflowError:   # a whole number that no double holds
        return None
    return exact_quantity(value) if readable else None


def freshness_max_age(model: Model, record: dict) -> Optional[Fraction]:
    """The longest age, in hours, that the record's freshness policy allows, exactly as the policy states it (`hours_limit`); None when the policy that applies to the record is not one of freshness.

    Raises ValueError when the record cannot be shown to be fresh: it names no freshness policy (C02 requires one), the policy it
    names is not in the registry, or the policy states no limit that can be read. None of that is the same as no limit.
    """
    ref = _object(_object(_object(record.get("times")).get("freshness")).get("policy_reference"))
    policy_id, version = ref.get("policy_id"), ref.get("version")
    if not isinstance(policy_id, str) or not isinstance(version, str):
        raise ValueError("the record names no freshness policy (a policy id and a version)")
    policy = _object(_object(model.registry.policies.get(policy_id)).get(version))
    if not policy:
        raise ValueError("the freshness policy %s %s that the record names is not in the registry" % (policy_id, version))
    kind = policy.get("type")
    if not isinstance(kind, str) or not kind.strip():
        raise ValueError("the policy %s %s states no kind (its 'type' is missing or is not text), so it cannot be told whether it limits the age of a record" % (policy_id, version))
    if kind != "freshness":
        return None
    limit = hours_limit(policy.get("max_age_hours"))
    if limit is None:
        raise ValueError("freshness policy %s %s states no limit in hours that can be read" % (policy_id, version))
    return limit


def event_time(record: dict) -> Optional[datetime]:
    """The business event time a record states, or None when it is not known, or not a time that can be compared exactly."""
    event = _object(_object(record.get("times")).get("event"))
    return parse_time(event.get("value")) if event.get("state") == "known" else None


def age_hours(record: dict, at: datetime) -> Optional[Fraction]:
    """Hours between the record's business event time and `at`, exactly, or None if the event time is not known or lies after `at`.

    The age is a whole number of microseconds over the microseconds of an hour, so it is compared with a limit (`hours_limit`) without a double in between. An event that has not happened by `at` gives no age:
    a negative age would read as fresher than fresh.
    """
    occurred = event_time(record)
    if occurred is None or occurred > at:
        return None
    elapsed = at - occurred
    return Fraction((elapsed.days * 86400 + elapsed.seconds) * 10 ** 6 + elapsed.microseconds, 3600 * 10 ** 6)


def evidence_refs(proposal: dict, grant: dict) -> List[dict]:
    refs = _list(_object(proposal.get("action")).get("evidence_references")) + _list(_object(grant.get("scope_binding")).get("evidence_constraints"))
    seen, out = set(), []
    for r in refs:
        r = _object(r)
        key = (repr(r.get("record_id")), repr(r.get("version")))   # repr: a reference that is not text must still be told apart, and cannot be hashed as it is
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out


@dataclass
class TargetState:
    """What is recorded of a target at the latest instant at or before an attempt."""
    values: dict                                               # the keys on which every record of that instant agrees, with their values
    conflicts: Dict[str, list] = field(default_factory=dict)   # the keys on which the records of that instant disagree, with the different values they give
    at: str = ""                                               # that instant, as its earliest-written record states it (so that it does not depend on the order of the records)


def _target_state(model: Model, entity: str, at: datetime) -> TargetState:
    """The state of the target at the latest instant at or before `at`, read from every record of that instant and not from the one that came last.

    Records are read as instants, so one instant written two ways is one instant, and a record made after `at` is not yet a record. The records of the latest instant are read together:
    where they agree about a key, that is its value, and where they disagree it is unresolved (named in `conflicts` and left out of `values`), so that a rule that asks for the key is not
    met by whichever record happened to be listed last. A later record that is unambiguous replaces an earlier disagreement, because only the latest instant is read.

    An entry for the target whose time cannot be read cannot be placed before the attempt or after it: it could be the state that
    holds at the attempt, so the state at the attempt cannot be established, and nothing is returned. The older state is not used instead.
    """
    latest_at: Optional[datetime] = None
    here: List[dict] = []
    for item in map(_object, model.registry.target_states):
        if item.get("entity_id") != entity:
            continue
        seen = parse_time(item.get("at"))
        if seen is None:
            return TargetState({})
        if seen > at:
            continue
        if latest_at is None or seen > latest_at:
            latest_at, here = seen, [item]
        elif seen == latest_at:
            here.append(item)
    given: Dict[str, list] = {}
    for item in here:
        for key, value in _object(item.get("state")).items():
            distinct = given.setdefault(key, [])
            if not any(_equal(value, other) for other in distinct):
                distinct.append(value)
    return TargetState({key: found[0] for key, found in given.items() if len(found) == 1},
                       {key: sorted(found, key=repr) for key, found in given.items() if len(found) > 1},
                       min((str(item.get("at")) for item in here), default=""))


def _target_permitted(target: dict, permitted: List[dict]) -> bool:
    """Exact match, or the explicit wildcard entity_id '*' for the same entity type (a convention of this reference check)."""
    return any(isinstance(p, dict) and (p == target or (p.get("entity_id") == "*" and p.get("entity_type") == target.get("entity_type"))) for p in permitted)


def _issued(grant: Instance) -> Optional[datetime]:
    return parse_time(_object(grant.data.get("identity_principals")).get("issuance_time"))


def grant_in_force(model: Model, grant_id: str, at: datetime, current: Optional[Instance] = None) -> Optional[Instance]:
    """The latest version of a grant that had been issued by `at`. A version with no known issuance time is not in force.

    `current` is the grant that is being evaluated: where a what-if has changed it (an override of its issuance time), its own version
    is read as it stands, and not as it is stored.

    The latest is the one the numbers in the version names put last (see `model.ordered`), and it is never guessed: the versions issued by `at` may not share a place in the
    order or have none, because then it cannot be told which of them replaced which. Raises VersionOrderError for such versions. A version issued after `at` is not in force, so it is not asked for.
    """
    versions = [current if current is not None and g.version == current.version else g for g in model.versions("C06", grant_id)]
    issued = [g for g in versions if _issued(g) is not None and _issued(g) <= at]
    return ordered(issued)[-1] if issued else None


def _window(limit: dict) -> Optional[Tuple[datetime, datetime]]:
    """The accounting window of a limit as (start, end), or None when it has no start or no end that can be read, or ends at or before its start."""
    window = _object(limit.get("accounting_window"))
    start, end = parse_time(window.get("start")), parse_time(window.get("end"))
    return None if start is None or end is None or end <= start else (start, end)


def _equal(held, wanted) -> bool:
    """Whether a value read from the target or from a record is the value a rule wants. true and false are not the numbers 1 and 0, at any depth
    (a value that is an object or a list is compared member by member). Numbers are compared as they were written (`exact_quantity`): 18400 and 18400.0 are one number, and 1e23 is the number 10**23, which a double
    only comes near."""
    if isinstance(held, bool) or isinstance(wanted, bool):
        return held is wanted
    if isinstance(held, dict) and isinstance(wanted, dict):
        return held.keys() == wanted.keys() and all(_equal(held[key], wanted[key]) for key in held)
    if isinstance(held, list) and isinstance(wanted, list):
        return len(held) == len(wanted) and all(_equal(a, b) for a, b in zip(held, wanted))
    if _is_quantity(held) and _is_quantity(wanted) and not any(isinstance(x, float) and not math.isfinite(x) for x in (held, wanted)):
        return exact_quantity(held) == exact_quantity(wanted)
    return held == wanted


def same_value(first, second) -> bool:
    """Whether two values read from the records are the same. Numbers are compared exactly as written (18400 and 18400.0 are one number), true and false are not the numbers 1 and 0, and objects and lists are compared member by member."""
    return _equal(first, second)


def _evidence_precondition(model: Model, refs: List[dict], at: datetime, rule: dict) -> Tuple[bool, str]:
    """Whether a precondition that reads evidence holds at `at`, and, where the cited records disagree, the words to add to the reason.

    The rule selects the cited records whose id starts with its prefix and that were usable at `at`. It holds only if at least one such record exists and every one of them satisfies it. The evidence is
    read as a set: the proposal's references and the grant's constraints are not ranked by where they stand, a record that fails the rule is not outweighed by one that meets it, and records that
    disagree are not resolved in favour of the first or the last: the rule is not satisfied. A record that does not hold what the rule reads (no such value, no event time) does not satisfy it.
    A record that was not usable is not read at all, for or against: the evidence checks refuse it for their own reason.
    """
    prefix = rule["record_prefix"]
    selected = sorted((rec for rec in (_record(model, ref) for ref in refs) if rec is not None and rec.id.startswith(prefix) and usable_at(rec, at, model)), key=lambda rec: (rec.id, rec.version))
    if rule.get("type") == "evidence_payload_equals":
        def satisfies(rec: Instance) -> bool:
            try:
                return _equal(resolve_pointer(payload_of(rec.data), rule["pointer"]), rule["equals"])
            except (KeyError, IndexError, TypeError, ValueError):
                return False
    else:
        limit = hours_limit(rule["max_age_hours"])
        if limit is None:
            raise ValueError("the rule states no limit in hours that can be read")

        def satisfies(rec: Instance) -> bool:
            age = age_hours(rec.data, at)
            return age is not None and age <= limit
    verdicts = [(rec, satisfies(rec)) for rec in selected]
    failing = ", ".join("%s %s" % (rec.id, rec.version) for rec, met in verdicts if not met)
    passing = ", ".join("%s %s" % (rec.id, rec.version) for rec, met in verdicts if met)
    if failing and passing:
        return False, " (the cited records disagree: satisfied by %s, not by %s)" % (passing, failing)
    return bool(verdicts) and not failing, ""


def evaluate_commit(model: Model, proposal: Instance, grant: Instance, at: datetime, ledger: List[LedgerEntry]) -> Decision:
    """Recheck, at commit, everything an earlier approval cannot vouch for. Returns ALLOW only if every check holds.

    `at` is the attempt time. Only what was available and valid at `at` counts, and a required time that is missing or unknown blocks.
    """
    if at is None or at.tzinfo is None:
        raise ValueError("the attempt time must be a timezone-aware datetime")
    reasons: List[Reason] = []
    p, g = proposal.data, grant.data
    life, scope, action = _object(g.get("limits_lifecycle")), _object(g.get("scope_binding")), _object(p.get("action"))

    # 1. The grant itself is valid at the attempt, and a revocation observation made by then shows it unrevoked.
    # A missing part of the grant that holds a time is a time that is missing: it blocks, it does not raise.
    rev = _object(life.get("revocation"))
    observed_at = parse_time(rev.get("checked_at"))
    if observed_at is None:
        reasons.append(Reason("REVOCATION_TIME_UNKNOWN", "the time of the revocation check (state %r) is missing or unknown, so it cannot be shown to precede the attempt" % rev.get("state")))
    elif observed_at > at:
        reasons.append(Reason("REVOCATION_NOT_YET_OBSERVED", "the only revocation check on record (%r at %s) came after the attempt, so it cannot show that grant %s %s was unrevoked then" % (rev.get("state"), rev["checked_at"], grant.id, grant.version)))
    elif rev.get("state") == "revoked":
        reasons.append(Reason("GRANT_REVOKED", "grant %s %s was revoked at %s" % (grant.id, grant.version, rev["checked_at"])))
    elif rev.get("state") != "not_revoked":
        reasons.append(Reason("REVOCATION_UNVERIFIED", "revocation state is %r, so the grant cannot be shown to be unrevoked" % rev.get("state")))
    expiry, issued = parse_time(life.get("expiry")), _issued(grant)
    if expiry is None:
        reasons.append(Reason("GRANT_TIME_UNKNOWN", "the grant's expiry is missing or unknown, so it cannot be shown to be unexpired at the attempt"))
    elif expiry <= at:
        reasons.append(Reason("GRANT_EXPIRED", "grant expired at %s" % life["expiry"]))
    if issued is None:
        reasons.append(Reason("GRANT_TIME_UNKNOWN", "the grant's issuance time is missing or unknown, so it cannot be shown to have been issued by the attempt"))
    elif issued > at:
        reasons.append(Reason("GRANT_NOT_YET_VALID", "grant issued after the attempt"))
    # Superseded means that a NEWER version is in force. When the version evaluated is itself not yet issued (GRANT_NOT_YET_VALID above), an older one is in force, and that is not a supersession.
    # Where the versions issued by the attempt cannot be put in order, it cannot be ruled out that one of them replaced this one: the attempt is blocked, and no guess says which is in force.
    try:
        newest = grant_in_force(model, grant.id, at, current=grant)
    except VersionOrderError as unordered:
        newest = None
        reasons.append(Reason("GRANT_SUPERSEDED", "it cannot be ruled out that a version of the grant issued by the attempt replaced %s, because %s" % (grant.version, unordered)))
    if newest is not None and is_later(newest.version, grant.version):
        reasons.append(Reason("GRANT_SUPERSEDED", "grant version %s is in force; %s is no longer usable" % (newest.version, grant.version)))
    for other in model.versions("C06", grant.id):
        if other.version != grant.version and _issued(other) is None:
            reasons.append(Reason("GRANT_TIME_UNKNOWN", "grant version %s has no known issuance time, so it cannot be ruled out that it replaced %s before the attempt" % (other.version, grant.version)))

    # 2. The grant covers exactly this action. A part of the grant that is missing covers nothing.
    binding = _object(scope.get("binding"))
    if binding.get("binding_type") == "exact_proposal":
        ref = _object(binding.get("proposal_reference"))
        if (ref.get("id"), ref.get("version")) != (proposal.id, proposal.version):
            reasons.append(Reason("GRANT_NOT_BOUND", "approval is bound to %s %s, not to %s %s" % (ref.get("id"), ref.get("version"), proposal.id, proposal.version)))
    elif binding.get("binding_type") != "bounded_class":
        reasons.append(Reason("GRANT_NOT_BOUND", "the grant states no binding that this check knows (%r), so it cannot be shown to cover this action" % binding.get("binding_type")))
    action_kind, target = action.get("action_kind"), _object(action.get("exact_target"))
    if not isinstance(action_kind, str) or action_kind not in _list(scope.get("permitted_actions")):
        reasons.append(Reason("ACTION_NOT_PERMITTED", "action %s is outside the grant" % (action_kind,)))
    if not (isinstance(target.get("entity_type"), str) and isinstance(target.get("entity_id"), str)) or not _target_permitted(target, _list(scope.get("permitted_targets"))):
        reasons.append(Reason("TARGET_NOT_PERMITTED", "target %s is outside the grant" % (target.get("entity_id"),)))
    allowed_params = {x["name"]: x.get("data_type") for x in _list(scope.get("permitted_parameters")) if isinstance(x, dict) and isinstance(x.get("name"), str)}
    if not isinstance(action.get("typed_parameters"), list):
        reasons.append(Reason("PARAMETER_NOT_PERMITTED", "the proposal states no list of typed parameters (the field is missing or is not a list), so it cannot be shown that every parameter is permitted"))
    for param in map(_object, _list(action.get("typed_parameters"))):
        name, data_type = param.get("name"), param.get("data_type")
        if not isinstance(name, str) or not isinstance(data_type, str) or allowed_params.get(name) != data_type:
            reasons.append(Reason("PARAMETER_NOT_PERMITTED", "parameter %s (%s) is not permitted by the grant" % (name, data_type)))

    # 3. The evidence had been admitted by the attempt, was still current, and was fresh. A derived record also rests on inputs that were available and are current.
    # A proposal cites at least one record (C05), and a missing list is not an empty one: no evidence at all cannot support an action.
    if not _list(action.get("evidence_references")):
        reasons.append(Reason("EVIDENCE_UNRESOLVED", "the proposal cites no evidence (its list of evidence references is missing or empty), so nothing shows that it rests on a record"))
    if not isinstance(scope.get("evidence_constraints"), list):
        reasons.append(Reason("EVIDENCE_UNRESOLVED", "the grant states no list of evidence constraints (the field is missing or is not a list), so it cannot be shown which records it was given for"))
    refs = evidence_refs(p, g)
    cited = {rec.key for rec in (_record(model, ref) for ref in refs) if rec is not None}
    for ref in refs:
        rec = _record(model, ref)
        if rec is None:
            reasons.append(Reason("EVIDENCE_UNRESOLVED", "evidence %s %s does not exist" % (ref.get("record_id"), ref.get("version"))))
            continue
        unavailable = availability_standing(model, rec, at)
        if unavailable:
            reasons.extend(unavailable)
            continue
        reasons.extend(lifecycle_standing(model, rec, at, cited))
        try:
            limit = freshness_max_age(model, rec.data)
        except ValueError as exc:
            reasons.append(Reason("EVIDENCE_STALE", "%s %s cannot be shown to be fresh: %s" % (rec.id, rec.version, exc)))
            continue
        if limit is not None:
            occurred, age = event_time(rec.data), age_hours(rec.data, at)
            if occurred is None:
                reasons.append(Reason("EVIDENCE_TIME_UNKNOWN", "the event time of %s %s is unknown, so its age under its freshness policy cannot be established" % (rec.id, rec.version)))
            elif age is None:
                reasons.append(Reason("EVIDENCE_TIME_UNKNOWN", "%s %s describes an event dated %s, which is after the attempt, so its age under its freshness policy cannot be established" % (
                    rec.id, rec.version, _object(_object(rec.data.get("times")).get("event")).get("value"))))
            elif age > limit:
                reasons.append(Reason("EVIDENCE_STALE", "%s %s is %.1f h old; policy allows %.0f h" % (rec.id, rec.version, age, limit)))

    # 4. Preconditions hold, judged only on evidence that was usable at the attempt. A rule that cannot be read is not satisfied.
    # A rule that reads evidence needs at least one usable record that it selects, and every one it selects must satisfy it (`_evidence_precondition`).
    # A missing list is not an empty one. An empty list is allowed only with the approved justification that C05 requires for it.
    preconditions = action.get("preconditions")
    if not isinstance(preconditions, list):
        reasons.append(Reason("PRECONDITION_UNDEFINED", "the proposal states no list of preconditions (the field is missing or is not a list), so it cannot be shown that nothing needed checking"))
    elif not preconditions:
        why = _object(action.get("approved_empty_preconditions_justification"))
        approved_at = parse_time(why.get("approved_at"))
        if not all(isinstance(why.get(key), str) and why.get(key).strip() for key in ("reason", "approved_by")):
            reasons.append(Reason("PRECONDITION_UNDEFINED", "the proposal lists no preconditions and states no approved justification for that (a reason and who approved it), so it cannot be shown that nothing needed checking"))
        elif approved_at is None:
            reasons.append(Reason("PRECONDITION_UNDEFINED", "the justification for listing no preconditions has an approval time (approved_at) that is missing or unknown, so it cannot be shown to have been approved by the attempt"))
        elif approved_at > at:
            reasons.append(Reason("PRECONDITION_UNDEFINED", "the justification for listing no preconditions was approved at %s, after the attempt, so it could not vouch for it" % why["approved_at"]))
    for pre in map(_object, _list(preconditions)):
        condition_id = pre.get("condition_id")
        rule = _object(model.registry.preconditions.get(condition_id)) if isinstance(condition_id, str) else {}
        if not rule:
            reasons.append(Reason("PRECONDITION_UNDEFINED", "no rule is defined for %s" % condition_id))
            continue
        ok = False
        unresolved = ""
        try:
            if rule.get("type") in ("evidence_payload_equals", "evidence_fresh"):
                ok, unresolved = _evidence_precondition(model, refs, at, rule)
            elif rule.get("type") == "target_state_equals":
                # A state that does not hold the key says nothing about it: a missing key is not a value (null) that a rule could ask for.
                # Records of the latest instant that disagree about the key leave it unresolved: none of their values is the state, so none is the value that the rule asks for.
                state = _target_state(model, rule["entity_id"], at)
                ok = rule["key"] in state.values and _equal(state.values[rule["key"]], rule["equals"])
                if rule["key"] in state.conflicts:
                    unresolved = " (the records of %s at %s disagree about %r: %s, so its state cannot be established)" % (rule["entity_id"], state.at, rule["key"], " and ".join(repr(value) for value in state.conflicts[rule["key"]]))
        except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
            ok = False
        if not ok:
            reasons.append(Reason("PRECONDITION_FAILED", "%s is not satisfied: %s%s" % (condition_id, pre.get("condition"), unresolved)))

    # 5. Per-action and cumulative limits, counting consumed and reserved capacity. A limit that cannot be read cannot be shown to hold.
    per_action, cumulative = life.get("per_action_limits"), life.get("cumulative_limits")
    if not isinstance(per_action, list):
        reasons.append(Reason("PER_ACTION_LIMIT", "the grant lists no per-action limits, so none can be checked"))
        per_action = []
    for limit in map(_object, per_action):
        units, cap = limit.get("units"), limit.get("quantity")
        if _window(limit) is None:
            reasons.append(Reason("GRANT_TIME_UNKNOWN", "the accounting window of the %s per-action limit has a start or an end that is missing, unknown or out of order, so the limit cannot be shown to apply as it was granted" % units))
        qty = action_quantity(p, units) if isinstance(units, str) else None
        if qty is None or not _is_quantity(cap):
            reasons.append(Reason("PER_ACTION_LIMIT", "the per-action limit in %s cannot be checked: the proposal states no readable amount in that unit (one number that is finite and not negative), or the limit states no readable unit or quantity" % units))
        elif _over(Fraction(0), qty, cap):
            reasons.append(Reason("PER_ACTION_LIMIT", "%s %s exceeds the per-action limit of %s %s" % (_fmt(qty), units, _fmt(cap), units)))
    reserve = None
    if not isinstance(ledger, list):
        reasons.append(Reason("CUMULATIVE_LIMIT", "the capacity already used is not given as a list of ledger entries, so it cannot be established"))
        ledger = []
    if not isinstance(cumulative, list):
        reasons.append(Reason("GRANT_TIME_UNKNOWN", "the grant lists no cumulative limits, so no accounting window can be read and the capacity already used cannot be established"))
        cumulative = []
    for limit in map(_object, cumulative):
        units, cap, scope_name = limit.get("units"), limit.get("quantity"), limit.get("accounting_scope")
        qty = action_quantity(p, units) if isinstance(units, str) else None
        window = _window(limit)
        if window is None:
            reasons.append(Reason("GRANT_TIME_UNKNOWN", "the accounting window of the %s limit has a start or an end that is missing, unknown or out of order, so the capacity already used in it cannot be established" % units))
            continue
        window_start, window_end = window
        if qty is None or not _is_quantity(cap) or not isinstance(scope_name, str):
            reasons.append(Reason("CUMULATIVE_LIMIT", "the cumulative limit in %s cannot be checked: the proposal states no readable amount in that unit (one number that is finite and not negative), or the limit states no readable unit, quantity or scope" % units))
            continue
        # Only what the ledger held by the attempt counts: an entry that starts after it is information from the future, whatever else it says.
        # An entry whose start cannot be read cannot be shown to be early, and an entry that counts and whose quantity cannot be read cannot be
        # shown to be small, so each blocks instead of being guessed.
        applicable = [e for e in ledger if not isinstance(e, LedgerEntry) or (e.grant_id == grant.id and e.accounting_scope == scope_name and e.units == units)]
        if not all(isinstance(e, LedgerEntry) and _start_readable(e) for e in applicable):
            reasons.append(Reason("CUMULATIVE_LIMIT", "a ledger entry for the %s limit has a start that cannot be read, so it cannot be shown to come before the attempt and the capacity already used in the window cannot be established" % units))
            continue
        counting = [e for e in applicable if e.start is None or (window_start <= e.start < window_end and e.start <= at)]
        if not all(_is_quantity(e.quantity) and e.quantity >= 0 for e in counting):
            reasons.append(Reason("CUMULATIVE_LIMIT", "a ledger entry that counts for the %s limit has a quantity that cannot be read, so the capacity already used in the window cannot be established" % units))
            continue
        used = _used(counting)
        if _over(used, qty, cap):
            reasons.append(Reason("CUMULATIVE_LIMIT", "%s already counted plus %s would exceed %s %s in the window" % (_fmt(float("inf") if used is None else used), _fmt(qty), _fmt(cap), units)))
        else:
            reserve = {"units": units, "quantity": qty, "counted_before": _plain(used)}
    allow = not reasons
    return Decision(allow, reasons, reserve if allow else None)


def _is_quantity(value) -> bool:
    """A quantity a limit can state or a ledger can hold: a number (an exact fraction included) that is not true or false and not NaN."""
    return isinstance(value, (int, float, Fraction)) and not isinstance(value, bool) and value == value


def _start_readable(entry: "LedgerEntry") -> bool:
    """A ledger entry can be placed in time only if its start is a time with a zone, or is None (unknown: it counts in every window)."""
    return entry.start is None or (isinstance(entry.start, datetime) and entry.start.tzinfo is not None)


def _fmt(x) -> str:
    """A number as the check compared it (as written, see `exact_quantity`): an integer in full, any other with two decimals, worked out on the exact value and not on the
    nearest double of it (a double cannot hold the second decimal of 100000000000000.1). A sum that is a `Fraction` is shown the same way."""
    try:
        if isinstance(x, float) and not math.isfinite(x):
            return str(x)
        exact = exact_quantity(x)
        if exact.denominator == 1:
            return str(int(exact))
        cents = round(exact * 100)
        return "%s%d.%02d" % ("-" if cents < 0 else "", abs(cents) // 100, abs(cents) % 100)
    except (OverflowError, ValueError):
        return "a number too large to show"


#: The outcomes that close an attempt. A later ordinary version of the same receipt may repeat one of them and may not leave it.
TERMINAL_OUTCOMES = ("completed_verified", "not_executed_verified")


def _outcome_state(receipt: Instance):
    return _object(receipt.data.get("outcome")).get("state")


def receipt_chains(model: Model) -> Dict[str, List[Instance]]:
    """The versions of each receipt by receipt id, in the order the records of the set are kept in. That is a listing, not the order of the versions: see `in_order`."""
    chains: Dict[str, List[Instance]] = {}
    for rec in model.of("C07"):
        chains.setdefault(rec.id, []).append(rec)
    return chains


def in_order(versions: List[Instance]) -> Optional[List[Instance]]:
    """The versions of one receipt, earliest first, or None when their names cannot be put in order (they share a place, or one has none): then no version can be said to come first, or last."""
    try:
        return ordered(versions)
    except VersionOrderError:
        return None


def attempt_of(receipt: Instance):
    """The execution attempt that a version of a receipt records: its `execution_attempt_id`, or the receipt itself when it states none that can be read.

    The identity of an attempt is the execution attempt id, and not the id of the receipt that describes it: the versions of one receipt describe one attempt, and so do two receipts that claim the same id.
    """
    attempt = _object(receipt.data.get("identity_binding")).get("execution_attempt_id")
    return attempt if isinstance(attempt, str) and attempt else ("receipt", receipt.id)


def regressive_receipt_versions(model: Model) -> List[Tuple[Instance, Instance]]:
    """(the version, the earlier version whose verified outcome it leaves) for each version of a receipt that goes back from a verified outcome.

    The versions of one receipt are read in the order of their numbers. The first version that is `completed_verified` or `not_executed_verified`
    closes the attempt: a later version may say the same, and one that says anything else (submitted, unknown, partial, or the other verified outcome) leaves it.
    What the unresolved states do among themselves is not judged here. No correction of a verified outcome is defined for these ordinary versions.
    Versions that cannot be put in order are not judged: no state can be said to go back while it is not known which comes after which (the lifecycle check reports the names, `LIFE006`).
    """
    found: List[Tuple[Instance, Instance]] = []
    for versions in receipt_chains(model).values():
        chain = in_order(versions)
        if chain is None:
            continue
        closed: Optional[Instance] = None
        for rec in chain:
            if closed is None:
                closed = rec if _outcome_state(rec) in TERMINAL_OUTCOMES else None
            elif _outcome_state(rec) != _outcome_state(closed):
                found.append((rec, closed))
    return found


def receipt_known_at(receipt: dict, first_version: bool = False) -> Optional[datetime]:
    """When this version of a receipt became known.

    The first version of a receipt records the attempt itself, and an attempt holds its reservation from the moment it is submitted,
    so it is known from its submission time, even when the version that is stored also carries a later verification. A later
    version is known from its authoritative verification time, otherwise from its submission time.

    None when that time is missing or cannot be compared exactly: such a receipt is counted as already known (see the ledger).
    """
    ver = _object(_object(receipt.get("verification_recovery")).get("verification"))
    if ver.get("state") == "authoritatively_verified" and not first_version:
        return parse_time(ver.get("time"))
    return parse_time(_object(_object(receipt.get("outcome")).get("timestamps")).get("submitted"))


def attempt_receipt_ids(model: Model, proposal: Instance, grant: Instance, at: datetime) -> List[str]:
    """The receipts that record this very attempt: they cite this proposal and this grant, and the attempt was submitted at `at`, together with every other receipt that records the same attempt.

    Replaying an attempt must not charge it against itself, so a replay leaves these out of the ledger and nothing else. The attempt is its execution attempt id: a receipt that claims the same id
    records the same attempt, whenever it says it was submitted, and leaving one of them in would charge the attempt against itself. Two receipts that record attempts of the same proposal under
    the same grant at the same instant, and different attempts, leave the replay unable to tell which of them is its own, and the other one must count: it raises ValueError (a replay that
    guessed would free capacity another attempt holds). The receipts that match come first, in the order of the records, and the others follow by receipt id.
    """
    found: List[str] = []
    attempts = set()
    for rec in model.of("C07"):
        binding = _object(rec.data.get("identity_binding"))
        p_ref, g_ref = _object(binding.get("proposal_reference")), _object(binding.get("grant_reference"))
        submitted = parse_time(_object(_object(rec.data.get("outcome")).get("timestamps")).get("submitted"))
        if (p_ref.get("id"), p_ref.get("version")) == (proposal.id, proposal.version) and (g_ref.get("id"), g_ref.get("version")) == (grant.id, grant.version) \
                and submitted is not None and submitted == at:
            attempts.add(attempt_of(rec))
            if rec.id not in found:
                found.append(rec.id)
    if len(attempts) > 1:
        raise ValueError("%s receipts (%s) record an attempt of %s %s under %s %s at the same moment, so a replay cannot tell which one is its own and which one must count "
                         "against the limit. Give each attempt its own time, or correct the receipts" % (len(found), ", ".join(found), proposal.id, proposal.version, grant.id, grant.version))
    return found + sorted({rec.id for rec in model.of("C07") if attempt_of(rec) in attempts and rec.id not in found})


def _capacity_held(receipt: dict, before: datetime) -> Optional[str]:
    """How this version of a receipt holds capacity at `before`: "consumed", "reserved", or None when it holds none.

    Capacity comes back only through an authoritative verification that is already available at `before`, in whichever version of
    the receipt it is stated: a verification whose time cannot be read, or lies after `before`, gives nothing back. A rejection by
    the gateway never reserved any. A cancellation, or a failure before any effect, keeps its reservation until the verification
    that shows no effect, so a version that already carries a later verification still holds it until then. An outcome that is
    not yet known to be complete or to have had no effect holds capacity as reserved.
    """
    outcome = _object(receipt.get("outcome"))
    state = outcome.get("state")
    verification = _object(_object(receipt.get("verification_recovery")).get("verification"))
    verified_at = parse_time(verification.get("time")) if verification.get("state") == "authoritatively_verified" else None
    pending = verified_at is None or verified_at > before
    if state == "not_executed_verified":
        if outcome.get("no_effect_basis") == "rejection":
            return None
        return "reserved" if pending else None
    if state == "completed_verified":
        return "reserved" if pending else "consumed"
    return "reserved"


def _same_reference(first, second) -> bool:
    """Whether two references are the same object, member by member. A reference that is missing on either side is not the same as one that is missing on both."""
    return isinstance(first, dict) and isinstance(second, dict) and _equal(first, second)


def effect_is_bound(effect, binding) -> bool:
    """Whether a structured effect of a receipt is for the action and the target of that receipt: its action reference is the proposal the receipt cites, and its target is the receipt's target."""
    effect, binding = _object(effect), _object(binding)
    return _same_reference(effect.get("action_reference"), binding.get("proposal_reference")) and _same_reference(effect.get("target"), binding.get("target"))


def _known_effects(versions: List[Instance], before: datetime, units: str) -> Optional[Fraction]:
    """What the structured effects that these versions of one receipt state add up to in `units`, as far as they had been observed by `before`.

    Only an effect that is bound to the action and the target of its receipt counts (`effect_is_bound`), in the unit of the limit: an effect in another unit is another measure, and nothing is converted
    or added across units. An effect counts once, however many versions state it, at the largest quantity any of them gives: a later version that states less does not give capacity back. An effect
    whose observation time cannot be read cannot be shown to be later than `before`, so it counts. None when an effect that counts states a unit or a quantity that cannot be read: it cannot be shown to be small.
    """
    largest: Dict[object, Fraction] = {}
    for rec in versions:
        binding = _object(rec.data.get("identity_binding"))
        for index, effect in enumerate(_list(_object(rec.data.get("outcome")).get("observed_effects"))):
            effect = _object(effect)
            if not effect_is_bound(effect, binding):
                continue
            effect_units, quantity = effect.get("units"), effect.get("quantity")
            if not isinstance(effect_units, str) or not effect_units:
                return None
            if effect_units != units:
                continue
            observed = parse_time(effect.get("observed_at"))
            if observed is not None and observed > before:
                continue
            if not _is_quantity(quantity) or quantity < 0 or (isinstance(quantity, float) and not math.isfinite(quantity)):
                return None
            name = effect.get("effect_id")
            key = name if isinstance(name, str) and name else (rec.version, index)
            exact = exact_quantity(quantity)
            largest[key] = max(largest.get(key, exact), exact)
    return sum(largest.values(), Fraction(0))


def _one_attempt(first: LedgerEntry, second: LedgerEntry) -> LedgerEntry:
    """One entry for two descriptions of one attempt: the larger quantity (compared exactly, `larger_quantity`), reserved if either holds it so, from the earlier start (unknown if either is), under the smaller receipt id."""
    return LedgerEntry(first.grant_id, first.accounting_scope, first.units, larger_quantity(first.quantity, second.quantity),
                       "reserved" if "reserved" in (first.state, second.state) else first.state,
                       None if first.start is None or second.start is None else min(first.start, second.start),
                       min(first.receipt, second.receipt))


def ledger_from_receipts(model: Model, before: datetime, exclude_receipt_id: str = "", exclude_receipt_ids: Iterable[str] = ()) -> List[LedgerEntry]:
    """Capacity already used or held at `before`: for each attempt, what its latest receipt version already known then holds.

    An attempt is its execution attempt id (`attempt_of`), and holds one entry for each grant, scope and unit: the versions of one receipt are one attempt, and so are receipts that claim the same
    id, whatever their ids or submission times (the validator reports those, `ACC007`). Where such descriptions differ, the attempt is held once, at the larger quantity and as reserved if any of
    them says so: it is never counted twice, and never at less than any of them says.

    A receipt known at exactly `before` counts, like any time equal to the attempt: it was available. The only attempt that
    does not count is the attempt's own, which a replay names (`exclude_receipt_id`, or `attempt_receipt_ids` for several): an
    attempt must not be charged against itself, and every receipt that records it is left out, not only the one that was named. An attempt is known from its submission, so a receipt that already carries its
    verification still holds its reservation until that verification is available (see `_capacity_held`). A receipt whose time
    is unknown cannot be shown to come after `before`, so it is counted: capacity is never freed by a time that cannot be read.

    The quantity of an attempt is what its proposal states, which it reserves from its submission, and never less than what its structured effects say once they have been observed (see
    `_known_effects`): a payment that was booked for more than was approved holds the amount that was booked. It is not made smaller by an effect that is smaller: capacity comes back only through the
    verification that `_capacity_held` describes, and nothing is converted between units.

    A version that goes back from a verified outcome of an earlier version (see `regressive_receipt_versions`) is not the latest state of the attempt:
    the replay keeps the verified outcome, so that a completed attempt is never read as unresolved again. The validator reports the history (`ACC005`).
    The versions of a receipt that cannot be put in order (see `in_order`) have no latest: each version already known holds the attempt, and the attempt is held once at the most that any of them says.
    """
    named = set(exclude_receipt_ids) | ({exclude_receipt_id} if exclude_receipt_id else set())
    chains = receipt_chains(model)
    own = {attempt_of(rec) for name in named for rec in chains.get(name, [])}
    regressive = {later.key for later, _ in regressive_receipt_versions(model)}
    merged: Dict[tuple, LedgerEntry] = {}
    for receipt_id in sorted(chains):
        chain = in_order(chains[receipt_id])
        available: List[Instance] = []
        for position, rec in enumerate(chain if chain is not None else chains[receipt_id]):
            if rec.id in named or attempt_of(rec) in own or rec.key in regressive:
                continue
            known = receipt_known_at(rec.data, first_version=chain is None or position == 0)
            if known is None or known <= before:
                available.append(rec)
        for rec in (available if chain is None else available[-1:]):
            d = rec.data
            submitted = parse_time(_object(_object(d.get("outcome")).get("timestamps")).get("submitted"))
            binding = _object(d.get("identity_binding"))
            grant_ref, proposal_ref = _object(binding.get("grant_reference")), _object(binding.get("proposal_reference"))
            grant = model.get("C06", grant_ref.get("id"), grant_ref.get("version")) if isinstance(grant_ref.get("id"), str) and isinstance(grant_ref.get("version"), str) else None
            proposal = model.get("C05", proposal_ref.get("id"), proposal_ref.get("version")) if isinstance(proposal_ref.get("id"), str) and isinstance(proposal_ref.get("version"), str) else None
            if grant is None or proposal is None:
                continue
            held = _capacity_held(d, before=before)
            if held is None:
                continue
            counted = set()
            for limit in map(_object, _list(_object(grant.data.get("limits_lifecycle")).get("cumulative_limits"))):
                scope = limit.get("accounting_scope")
                if not isinstance(scope, str) or not isinstance(limit.get("units"), str):
                    continue
                # One entry for each attempt, scope and unit, however many windows the grant states for them: every window is applied to the entry
                # when its limit is evaluated, and a second entry would count the same attempt twice in each of them.
                if (scope, limit["units"]) in counted:
                    continue
                counted.add((scope, limit["units"]))
                # An attempt whose amount cannot be read cannot be shown to have used less than everything: it is counted without limit.
                nominal, effects = action_quantity(proposal.data, limit["units"]), _known_effects(available, before, limit["units"])
                if nominal is None or effects is None:
                    quantity = float("inf")
                elif effects > exact_quantity(nominal):
                    quantity = ledger_number(effects)
                else:
                    quantity = nominal
                entry = LedgerEntry(grant.id, scope, limit["units"], quantity, held, submitted, rec.id)
                key = (attempt_of(rec), grant.id, scope, limit["units"])
                merged[key] = _one_attempt(merged[key], entry) if key in merged else entry
    return list(merged.values())
