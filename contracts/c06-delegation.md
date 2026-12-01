# C06 Delegation

[Contracts](README.md) · Schema definition `#/$defs/delegation` · Groups C06-G01–G03

**Paper:** [9. Authority remains a separate boundary](../docs/paper/09-authority.md)
**Reference:** [action and degradation](../architecture/action-and-degradation.md)
**Figures:** F05 · **Evaluation tests:** EV07, EV11 (NOT ASSESSED)

A C06 Delegation records what has been authorized: either an **exact approval** of one proposal version, or a **bounded grant** for a class of actions. Neither is an instruction to act. Current rights, evidence, policy, target state and shared limits still govern commit, and a grant works only within its current scope and lifecycle.

| Group / exact type-cardinality | Emitted group and fields | Required semantics |
| --- | --- | --- |
| C06-G01 Identity/principals · Object, 1 | `identity_principals`: `grant_id`, `version`, `issuer`, `grantee`, `tenant`, `issuance_time`, `authority_basis` | Grant ID, version and schema, issuer, grantee, tenant, issuance time and authority basis. The `grantee` is the executor that receives the authority and performs the action, never the assistant workload that proposes it (checks `ROLE006`–`ROLE008`). |
| C06-G02 Scope/binding · Object, 1 | `scope_binding`: `permitted_actions`, `permitted_targets`, `permitted_parameters`, `purpose`, `binding`, `evidence_constraints`, `policy_constraints` | Permitted actions, targets and parameters, and the purpose; an exact proposal or a bounded class; evidence and policy constraints. |
| C06-G03 Limits/lifecycle · Object, 1 | `limits_lifecycle`: `expiry`, `revocation`, `per_action_limits`, `cumulative_limits`, `atomic_reservation_accounting`, `notifications`, `recovery` | Expiry, and the revocation state and the basis for checking it; typed per-action and cumulative limits with units. Shared atomic reservation and accounting across concurrent execution; conservative accounting for an unknown outcome until authoritative reconciliation; accounting for partial effects; notifications and recovery. |

## Two bindings

`scope_binding.binding` has one of two shapes, told apart by `binding_type`.

| `binding_type` | Fields | Use |
| --- | --- | --- |
| `exact_proposal` | `proposal_reference`: the C05 `id` and `version` | An approval. It covers that proposal version and nothing else, so a corrected proposal needs a new approval. |
| `bounded_class` | `class_id`, `class_version`, `bounds` | A bounded grant for actions that are low-risk, reversible and within stated bounds, and may repeat inside them. |

## Values the schema fixes

| Field | Values | What they mean |
| --- | --- | --- |
| `atomic_reservation_accounting.enforcement` | `shared_atomic`, `unsupported` | `unsupported` requires at least one entry in each of `weaker_guarantees`, `race_windows` and `residual_risk`. |
| `atomic_reservation_accounting.unknown_outcome_policy` | `retain_reservation`, `equivalent_conservative_accounting` | An unknown outcome keeps its allowance counted until authoritative reconciliation. |
| `revocation.state` | a string; the reference check reads `not_revoked` and `revoked` | Only `not_revoked` shows that the grant is unrevoked, and only if `checked_at` is at or before the attempt. From `checked_at` on, `revoked` blocks as `GRANT_REVOKED`. A check recorded after the attempt blocks as `REVOCATION_NOT_YET_OBSERVED`, a check with no known time as `REVOCATION_TIME_UNKNOWN`, and any other state as `REVOCATION_UNVERIFIED`. |

## What the commit check asks of a grant

At commit, the executor asks five questions, each as of the attempt: what was available and valid at that time counts, and nothing later does. The reference check in [`scripts/eahs/gateway.py`](../scripts/eahs/gateway.py) answers them and returns every reason that applies, not only the first. Each reason code is explained in [example 08](../examples/08-blocked-action/README.md#the-commit-time-reason-codes). A required time that is missing or unknown blocks the attempt.

1. **Is the grant usable?** A revocation check made at or before the attempt (`REVOCATION_NOT_YET_OBSERVED`, `REVOCATION_TIME_UNKNOWN`) shows it is not revoked (`GRANT_REVOKED`) and its revocation state can be verified (`REVOCATION_UNVERIFIED`). It has not expired (`GRANT_EXPIRED`), it had been issued (`GRANT_NOT_YET_VALID`), no newer version is in force (`GRANT_SUPERSEDED`), and its issuance and expiry times, and the accounting windows of its limits (each with a start and an end, in order), are known (`GRANT_TIME_UNKNOWN`). The version in force is the latest of those issued by the attempt, and "latest" is read from the numbers in the version names (`v2` before `v10`). Where two versions issued by the attempt cannot be put in order, because their names have the same numbers (`v1` and `v01`) or one has none, no version is shown to be the one in force and the attempt is blocked with `GRANT_SUPERSEDED`. No order is taken from the order of the files or of the records.
2. **Does it cover this action?** An exact approval is bound to this proposal version (`GRANT_NOT_BOUND`). The action (`ACTION_NOT_PERMITTED`), the target (`TARGET_NOT_PERMITTED`) and every parameter, by name and type (`PARAMETER_NOT_PERMITTED`), are permitted.
3. **Is the evidence still good?** The proposal cites at least one record, and every record it cites and every record in the grant's `evidence_constraints` must exist (`EVIDENCE_UNRESOLVED`, which also covers a derived record that declares an input that is not a record of the set, at any depth: one reason for each such declaration, naming the input as declared and the place that declares it), have been admitted at or before the attempt (`EVIDENCE_NOT_YET_ADMITTED`, which also covers a derived record whose declared parents, at any depth, were not available by then), have the times the check needs (`EVIDENCE_TIME_UNKNOWN`, which also covers an event dated after the attempt, because it gives no age, and a record that has another version whose time cannot be compared exactly and cannot be ruled out), be current at the time of the attempt (`EVIDENCE_NOT_CURRENT`, which also covers a derived record that rests on a declared input, at any depth, that was not current then, where an input that is cited itself is judged at its own citation, and a record, cited or an input, whose versions are in force together at the attempt or cannot be put in order) and be within its freshness policy (`EVIDENCE_STALE`: the age is a whole number of microseconds and the limit is read as it was written, so a record exactly as old as its policy allows is fresh and one a microsecond older is not; it also covers a record that names no freshness policy or one the registry does not hold, and a policy whose limit cannot be read: the record cannot then be shown to be fresh). For each record the check reports the first step that finds a problem and no later one: first that the record and its inputs exist and were available, then the lifecycle of the record and of its versions taken together, then the same for each input. Evidence constraints name exact record versions, so superseding one of those records blocks the action.
4. **Do the preconditions hold?** The proposal lists its preconditions, or approves in writing that it has none, as [C05](c05-action-proposal.md) requires, and the approval was given by the attempt (`PRECONDITION_UNDEFINED`). Each precondition has a rule (`PRECONDITION_UNDEFINED`) and the rule is satisfied by evidence that was usable at the attempt (`PRECONDITION_FAILED`): a record that was admitted and current, and, if it is derived, rests on declared inputs that exist and were available and current. Current is judged as in the previous question: a record, cited or an input, whose versions are in force together at the attempt or cannot be put in order is not current. A rule that reads evidence selects the usable records, among those that the proposal cites and those in the grant's `evidence_constraints` read together, whose id starts with the prefix of the rule. It needs at least one such record and every one of them must satisfy it: records that disagree do not satisfy it, whichever is listed first or last, and a record that was not usable counts neither for nor against. A state of the target that is recorded with a time that cannot be read leaves the state at the attempt unknown, so it does not satisfy a rule, and an older state is not used in its place. The state at the attempt is the one recorded at the latest instant at or before it, with times compared as instants and every record of that instant read together: where they disagree about the value a rule asks for, that value is unresolved and the rule is not satisfied, whichever record is listed first. A later record that is unambiguous replaces an earlier disagreement, and a record made after the attempt is ignored.
5. **Is there allowance left?** The action stays within each per-action limit (`PER_ACTION_LIMIT`) and each cumulative limit in its accounting window, counting capacity that was already consumed or reserved by the time of the attempt (`CUMULATIVE_LIMIT`). A reservation made at the attempt time counts, and one that starts after it does not; the attempt's own receipt, which a replay leaves out, is the only exception. An attempt is its `execution_attempt_id`: the versions of one receipt, and any other receipt that claims the same id, are one attempt and hold its capacity once (the validator reports the claim, `ACC007`), and the replay of an attempt leaves out every receipt of it. When two receipts record different attempts of the same proposal under the same grant at the same moment, a replay cannot tell which of them is its own, so the stored evaluation is reported as one that cannot be evaluated (`GW002`) and nothing is guessed. An attempt holds the amount of its proposal from its submission, and, once a structured effect of that attempt (for its action and target, in the unit of the limit) has been observed, no less than the effects say: a payment booked for more than was approved holds what was booked. Amounts, effects, ledger entries and limits are exact throughout: the ledger holds the exact sum of the effects, an integer or an exact fraction, and nothing is rounded to a double before the decision. A smaller effect releases nothing, an effect in another unit is not added or converted, and one whose quantity cannot be read blocks. A cancellation holds its reservation until the verification that shows no effect, and a limit, an amount in the proposal (missing, negative, not a number or stated twice) or a ledger entry that cannot be read blocks instead of passing. A missing part of the grant, such as an absent `limits_lifecycle` or `scope_binding`, covers nothing and blocks with the code of the question it would have answered, and a missing list is never read as an empty one.

## An instance, abridged

The exact approval in [example 07](../examples/07-authority-and-delegation/README.md), with most fields left out. `"…"` stands for content that is omitted here. The full file is [`c06-GRT-APPR-0417-A-v1.json`](../examples/07-authority-and-delegation/c06-GRT-APPR-0417-A-v1.json), and a test checks that this excerpt matches it. The revocation shown is the end-of-day state, after the 13:45 correction in [example 11](../examples/11-late-correction/README.md).

```json
{
  "contract_id": "C06",
  "identity_principals": {
    "grant_id": "GRT-APPR-0417-A",
    "version": "v1",
    "issuer": "person:ap-controller-01",
    "grantee": "workload:payment-executor",
    "issuance_time": "2026-11-23T10:40:00Z"
  },
  "scope_binding": {
    "permitted_actions": ["release_payment"],
    "permitted_targets": [{ "entity_type": "invoice", "entity_id": "INV-2026-0417" }],
    "binding": {
      "binding_type": "exact_proposal",
      "proposal_reference": { "contract_id": "C05", "id": "ACT-REL-0417", "version": "v1" }
    },
    "evidence_constraints": ["…"]
  },
  "limits_lifecycle": {
    "expiry": "2026-11-23T17:00:00Z",
    "revocation": { "state": "revoked", "checked_at": "2026-11-23T13:45:00Z" },
    "per_action_limits": [{ "limit_id": "LIM-A-EUR", "quantity": 18400, "units": "EUR" }],
    "atomic_reservation_accounting": {
      "enforcement": "unsupported",
      "unknown_outcome_policy": "retain_reservation"
    }
  }
}
```

## What a valid C06 does not establish

The `issuer` is the approver. It is a different field, and a different role, from the requestor that C01 names (`requesting_principal`): no contract treats the two as the same. Where a domain's policy explicitly permits one person to hold both, each field still records its own role. A person who reviews the decision packet, the Decision Owner, may also be the issuer where the policy says so; the record of the review stays in the packet's review history, and the issuer field names the person who approved. Where the policy does not say so, a person who reviewed the packet and also issues the approval is a finding (check `ROLE009`). An exact approval follows a review of its packet by a Decision Owner. The review lies between the packet's as-of time and the approval, and both ends count (check `ROLE004`). A review made before the packet's as-of time is not a review of what the packet says, and a later invalidation of the packet does not change whether a review qualifies.

A grant is not a standing permission to act: at commit the executor rechecks permission and revocation, evidence, policy, target state and per-action and cumulative limits, including consumed and reserved capacity. A deadline cannot enlarge a grant, and no response is not approval. Where shared atomic enforcement is unsupported, the grant must declare the weaker guarantees, race windows and residual risk, and unattended operations stay disabled until the domain owner accepts them.

## Examples

- [07 Authority and delegation](../examples/07-authority-and-delegation/README.md): a bounded grant and an exact approval (the second exact approval is in 11).
- [12 Controlled change](../examples/12-controlled-change/README.md): a new grant version with a lower limit, and its effect on a pending proposal.

[← C05 Action proposal](c05-action-proposal.md) · [Contracts](README.md) · [Next: C07 Execution receipt →](c07-execution-receipt.md)
