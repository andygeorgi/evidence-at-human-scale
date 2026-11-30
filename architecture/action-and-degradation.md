# Action and degradation

[Architecture reference](README.md) · Paper: [9. Authority](../docs/paper/09-authority.md) · [10. Degraded operation](../docs/paper/10-degraded-operation.md)

Approval, commit and execution are separate steps with separate checks. An approval authorizes one exact proposal, or a bounded grant covers a predefined class of actions. At commit, the executor rechecks the current state and the shared limits, and an authoritative verification confirms the outcome. This page also gives the receipt states, the weaker guarantees of external targets, and a table of failures with the owner who recovers from each.

## Approval, commit and shared capacity

An approval authorizes one exact, versioned proposal within stated limits. A valid bounded grant may authorize a predefined class of actions without a fresh approval for each action, but only within its current scope and lifecycle. A missing response is not an approval, and a deadline cannot enlarge a grant. Permission to read and to synthesize is not permission to execute. No path lets synthesis trigger execution directly.

The authority figure (Figure F05, [chapter 9](../docs/paper/09-authority.md)) separates the requestor and the approver, the read-authorized context service, the workload or orchestration service, the executor (the action gateway) and the authoritative target. One person may hold more than one role only where the domain's policy explicitly allows it. A revocation also reaches the checks that run before commit. At commit, the executor rechecks the following against the current state:

- the current permission, and whether it has been revoked;
- the evidence;
- the policy;
- the state of the target;
- the per-action limits;
- the cumulative limits, including consumed and reserved capacity.

The recheck is **as of the attempt**. A decision may use only evidence and authority observations that were available and valid at the time of the attempt (`attempted_at`). The five times involved stay separate:

| Time | What it says | How the commit check uses it |
| --- | --- | --- |
| Business event or effective time | When the thing happened or took effect in the source | Freshness only: the age at the attempt, judged against the record's own freshness policy. It does not make a record available. |
| Admission (and ingestion) time | When the system could first rely on a record of the event | The record counts only if it was admitted at or before the attempt. An event that precedes the attempt is not available until it is admitted. |
| Lifecycle effective time | When a state such as superseded, withdrawn, revoked or expired took effect | The state applies from that time. The record carries one time per state, so blocking from the effective time is the conservative reading. A derived record is also judged on the inputs it declares, at any depth: it is not usable while one of them is not current at the attempt. |
| Revocation-observation time | When the grant was last checked for revocation | A check counts only if it was made at or before the attempt. A "not revoked" result recorded after the attempt cannot authorize it. |
| Grant issuance and expiry | When the grant became valid and stopped being valid | The grant must have been issued at or before the attempt and must not have expired. |

A time equal to the attempt time has been reached, except that a grant is expired from its expiry time on. A required time that is missing, tagged unknown or malformed blocks the attempt: the check assumes nothing and names the time to supply. So does a time that cannot be compared to the attempt exactly, such as one with a zone offset that is not a real offset or one finer than a microsecond: it is never rounded into the attempt. An event dated after the attempt gives no freshness either: a negative age would read as fresher than fresh, so the record blocks with the same reason. A limit, per-action or cumulative, whose accounting window has no readable start and end, or ends at or before its start, blocks too, because the capacity already used in it cannot be established, and a receipt whose own time cannot be read still counts against the limit.

The capacity a check counts is only what the ledger held by the attempt. A reservation made at exactly the attempt time counts, like any time equal to it; the one attempt that does not count is the attempt's own, which a replay names and leaves out so that an attempt is never charged against itself. An attempt is its `execution_attempt_id`, not the receipt that describes it: the versions of one receipt are one attempt, and so are two receipts that claim one id, which the validator reports (`ACC007`). The ledger holds an attempt once, and the replay leaves out every receipt of it. A reservation that starts after the attempt is information from the future and cannot change the decision. An attempt holds its reservation from the moment it is submitted, not from the later time its outcome was verified, so a second attempt between the two sees it. It holds the amount its proposal states, and no less than the structured effects that have been observed say, for the same action and target and in the unit of the limit: a payment booked for more than was approved holds what was booked, while a smaller effect gives nothing back and an effect in another unit is neither added nor converted. Capacity comes back only through a verification that is already available: a cancellation, or a failure before any effect, keeps its reservation until the verification that shows no effect, even when the stored receipt already carries that verification at a later time, and a rejection by the gateway never reserved anything (a receipt may call an attempt a rejection only if the gateway would have rejected it, `AUTH007`).

The reference check sets no universal freshness limit; each record's own policy does, and a record that names no freshness policy, one the registry does not hold, or one whose limit cannot be read blocks (the record cannot be shown to be fresh) rather than lifting the limit. A part of the grant or the proposal that is missing covers nothing and blocks with a reason code; it never ends the check with an error, and a missing list is never read as an empty one. A proposal that lists no preconditions needs the approved justification that [C05](../contracts/c05-action-proposal.md) requires for that, approved by the attempt, and without it the check blocks (`PRECONDITION_UNDEFINED`); one that cites no evidence blocks (`EVIDENCE_UNRESOLVED`), and so does a cited record that declares an input that does not exist, at any depth: the input is named with the place that declares it, and the record is not usable evidence for a rule. Where the versions of a cited record, or of an input it declares, are in force together at the attempt, the attempt is blocked (`EVIDENCE_NOT_CURRENT`): evidence whose identity is in conflict cannot be relied on. A state of the target that is recorded with a time that cannot be read leaves the state at the attempt unknown, so it satisfies no rule and an older state is not used in its place. The state at the attempt is read from every record of the latest instant at or before it, with times compared as instants: where those records disagree about a value, it is unresolved and no rule that asks for it is satisfied, whatever the order of the records, and a later unambiguous record replaces the disagreement. A rule that reads evidence selects the cited records that were usable at the attempt, those that the proposal names and those that the grant names, read together: it holds only if at least one exists and every one satisfies it, so that records which disagree fail it whichever is listed first, and a record that was not usable counts neither for nor against (the evidence checks refuse it for their own reason). An amount that is negative, not a number or stated twice cannot be a quantity and blocks, and quantities are compared as they are written, so that nothing is rounded to a double or lost to an overflow first: the ledger holds the exact sum of an attempt's effects, and a rule that compares two numbers compares them as they were written (`1e23` is the number `10**23`). The age of a record and its limit in hours are compared the same way: the age is a whole number of microseconds, the limit is read as written, and a record exactly as old as its limit allows is fresh, in the commit check, in a rule on fresh evidence and in the validator's check of a stale label. [Example 07](../examples/07-authority-and-delegation/README.md) and [example 10](../examples/10-degraded-modes/README.md) replay these cases.

A proposal and a grant each state their units, their accounting scope and window, and what happens when the limit is exhausted. An upstream check or an earlier approval does not excuse this check at the current boundary.

Where supported, the executor checks the conditions, reserves or consumes shared capacity, and commits as one atomic operation. Reservation and accounting must stay atomic across concurrent executions. An atomic check of the target's version does not, by itself, stop a grant limit from being overspent. An unknown outcome keeps its reservation, or an equivalent conservative accounting, until authoritative reconciliation. A timeout or a lease expiry cannot restore the allowance, because that would allow duplicate or over-limit actions. Known partial effects are charged against the cumulative limits, and they are reconciled or compensated under policy.

## Receipt interpretation and weaker external guarantees

| Receipt state | Interpretation and required treatment |
| --- | --- |
| `submitted` | An attempt was submitted. Business completion is not established. Obtain an authoritative verification of the outcome. |
| `unknown` | The effects are unresolved. Keep the reservation or a conservative accounting, and reconcile with the authoritative target. Do not retry blindly. |
| `partial` | Some effects are known, and others are unresolved. Charge the known effects against the cumulative limits. Assign responsibility for notification, reconciliation and compensation. |
| `completed_verified` | Authoritative outcome references establish the verified effects, within the declared method, actor, time and scope. Submission alone is not enough. |
| `not_executed_verified` | A verified no-effect, for one attempt, one target and one scope. Terminal only after an authoritative rejection, a failure before any effect, or a cancellation with no business effect has been confirmed by a verification made after the attempt, of the receipt's own target and action. It requires a reason, the verifier, the method and the time, and a reference to the target and the action. A gateway rejection alone is not that verification, and it is not proof about every external effect. A timeout is not evidence of no effect. |

Three outcomes stay apart. *Rejected before submission* is what the gateway did at commit: it submitted nothing and named its reasons. *Verified no effect* (`not_executed_verified`) is what an authoritative check of the target found for this attempt, target and scope. *Outcome unknown* (`unknown`) is what nobody has found out yet, and it keeps its reservation. A rejection becomes a verified no-effect only through a verification of the target; a verification of another target or action, one made before the attempt, or one that rests on a record about another target, observed before the attempt, not yet admitted or derived rather than observed, shows nothing about this attempt (the reference validator reports it as `AUTH008`). A receipt is also for the target its proposal names: a receipt, its verification and the record it cites that all name another invoice are consistent with one another and still say nothing about the action (`AUTH009`). The validator does not read what the cited record says: that needs a structured assertion of the observed effect, which the v1 schema does not have.

The two verified outcomes are final for the ordinary versions of a receipt. A later version may repeat `completed_verified` or `not_executed_verified`, and may not go back to `submitted`, `unknown` or `partial`, or become the other one; the reference validator reports it (`ACC005`), and the replay of the ledger keeps the verified outcome, so that a completed attempt is not read as reserved again. A version that repeats a verified outcome also keeps each structured effect that a verified version recorded as it was recorded, whichever version recorded it first: its action, target, quantity, unit, time and accounting record (`ACC006`), while it may add other effects, and each effect is for the action and the target of its receipt (`AUTH010`). Unknown and then completed is the reconciliation, and it stays valid. A correction or reversal of a verified outcome is not defined here and would need a protocol of its own.

Allowance is reconciled or restored only under a documented confirmed-effect policy that rests on authoritative reconciliation. That includes the terminal outcome `not_executed_verified` (a verified no-effect). Define when a reservation expires and how it is reconciled, but never treat expiry as evidence that nothing happened. Unresolved effects stay unknown. Known partial effects stay accounted for separately.

An external target may not take part in the atomic checks and the business commit. For such a target, document the weaker guarantees, the race windows, how reservation and reconciliation behave, and the residual risk. Do not imply that the business effect is atomic. Local idempotency is not exactly-once execution. If shared atomic enforcement of grant limits is not supported, declare that limitation and disable any unattended operation that the domain has not accepted. Software rollback cannot undo an irreversible business effect.

## Full failure response and recovery ownership

Whether information is available and whether authority is valid are separate questions. Figure F07 ([chapter 10](../docs/paper/10-degraded-operation.md)) shows how they combine:

- Current, sufficient evidence and valid authority: normal review, and an action that is checked separately.
- Partial or stale evidence: only an explicitly limited view, and no action that depends on freshness.
- Unavailable evidence: no action that depends on that evidence. A permitted native or manual fallback remains possible.
- Invalid or unavailable authority, in any information state: no execution and no bypass.

| Failure | Visible response and authority treatment | Recovery owner |
| --- | --- | --- |
| Source failure | Mark unavailable or partial; block unsupported evidence-dependent action | Source/registry owner |
| Model failure | Use a qualified deterministic template or a permitted native or manual route | Synthesis owner |
| Malformed record | Quarantine; do not silently admit it or repair its authority | Admission owner |
| Authorization or policy failure | No new protected disclosure or execution; no bypass | Access/policy owner |
| Gateway failure | No authority bypass; a submitted attempt may need reconciliation | Gateway/target owner |
| Stale historical view | Show version and limitation only under current viewing permission | Lifecycle/access owner |
| Deadline or budget exhausted | Explicit partial completion and scope; mandatory routes stay in place | Orchestration/obligation owner |
| Action timeout | Unknown effects; keep capacity reserved conservatively; no blind retry | Executor/reconciliation owner |
| Late correction or challenge | Reassess lineage; invalidate derivatives, caches and pending approvals | Lifecycle owner |
| Mandatory-channel failure | Escalate through the designated, authorized native or manual routes | Escalation owner |

**Worked examples:** [blocked action](../examples/08-blocked-action/README.md) · [unknown outcome](../examples/09-unknown-outcome/README.md) · [degraded modes](../examples/10-degraded-modes/README.md) · [late correction](../examples/11-late-correction/README.md).

[← Lineage, selection and disclosure](lineage-selection-disclosure.md) · [Architecture reference](README.md) · [Next: ownership and tradeoffs →](ownership-and-tradeoffs.md)
