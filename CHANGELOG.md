# Changelog

Releases are labeled `vMAJOR.MINOR.PATCH` and tagged in Git. Each entry lists what the release contains.

## 1.0.12, 1 December 2026

A corrective release for five defects in 1.0.11. The schema, the data of the examples, the figures, the commit check, the ledger and the evaluation statuses are unchanged. The reference validator (its semantic checks and its loader), the tests, one sentence of the implementation guide and one field of the citation file changed.

### What changed

- **A stale label does not rest on an evaluation made after its snapshot (`MISS003`).** A selection, and the copy of its gap in the packet, can call a record stale as evaluated at some time. When that time was later than the as-of time of the selection, the evaluation said what was true after the snapshot, and the label still passed. The validator now reports it at the evaluation time, in the selection and in the packet. An evaluation at the as-of time, written in any way, is still valid, and the age rule is the same: a record exactly as old as its limit is fresh.
- **A time scope starts no later than it ends (`PKT002`).** A selection whose time scope started after it ended passed the check against the interval of its context when each bound lay inside that interval. The validator now reports it. Equal bounds are one instant and are valid.
- **A file in a raw folder stays a source export.** A file under a folder named `raw` was read as a contract instance when its `contract_id` named a contract, although the documentation says such a file is read as non-contract input. It now is, whatever it holds. A name like a contract instance (`c02-….json`) is still read as one wherever it lies, and outside a raw folder a `contract_id` still makes a file an instance.
- **The implementation guide says what a supported claim rests on.** It named the exact record version and the claim identifier. It now says the exact record version and either the claim identifier or an exact payload reference, as the contracts do.
- **The citation month.** `preferred-citation` in `CITATION.cff` said November while the release is dated December. It now says December, and a test keeps its year and month equal to `date-released`.
- **Tests.** Each correction has focused tests, one group of them through the public command. One existing test evaluated a stale label 123 milliseconds after the as-of time of its selection; it now evaluates it one second before, and its assertions are unchanged.

### Known limitations

The standing claims and limits are on the [claims and limits](docs/claims-and-limits.md) page.

## 1.0.11, 1 December 2026

A corrective release for four rules that the reference validator, the reference commit check and the ledger each decided in a place of their own, so that a fix in one place left a neighboring path open, and for six smaller defects. Each rule now has one written contract and one function that decides it, and tests show that every check asks that function. The schema, the data of the examples, the figures and the evaluation statuses are unchanged. The semantic checks, the commit check, the response check, the strict reader and the tests changed, and so did the codes that two of the 37 evaluation cases declare.

### What changed

- **A declared parent that does not exist blocks the commit check (`EVIDENCE_UNRESOLVED`).** A derived record names its parents. At commit, a parent that was not a record of the set was dropped from what the record rests on, so a record with a missing parent could support an action although the reference check reported the parent (`REF001`). Every parent that a cited record declares, at any depth, must now exist, have been available and be current at the attempt. A missing parent is a reason of its own, naming the input as it is declared and the place that declares it, and the record is not usable evidence for a precondition. A list of parents that is missing, is not a list or holds an item that cannot be read is held the same way.
- **Quantities stay exact from the file to the decision (`CUMULATIVE_LIMIT`).** The ledger held the sum of an attempt's structured effects as a double. That could drop a small increment, so a total above the limit read as a total at it and the attempt was allowed. The ledger now holds the exact sum, an integer or an exact fraction. Two descriptions of one attempt are compared exactly, and a rule that compares two numbers compares them as they are written, so `1e23` is the number 10^23, and the records of the state of the target that such a rule reads are merged by the same comparison. The age of a record and the limit on it are compared the same way, so a record exactly as old as its limit allows is fresh, and one a microsecond older is stale, in the commit check (`EVIDENCE_STALE`), in a rule on fresh evidence (`PRECONDITION_FAILED`) and in the check of a stale label (`MISS003`). A response counts as stating a claim only if it keeps the claim's number, not merely the double nearest to it. A double is made only to show a number.
- **A review qualifies only between the packet's as-of time and the approval (`ROLE004`).** v1.0.10 read the upper bound only, so a review made before the packet's snapshot could qualify for an approval. A review now qualifies if `packet.as_of <= review <= approval issuance`, compared as instants, with equality valid at both ends. It does not qualify when any of the three times cannot be compared exactly. One function decides it, and the finding says why a review did not qualify.
- **One version of a record is in force at a time (`LIFE008`).** Each version was judged on its own, so two versions of one record could both be current without a finding. Until a later version is in force, the earlier current version stays usable. Once a later version is in force, two current versions are a lifecycle conflict. The validator reports each version that is in force together with another (`LIFE008`) and what rests on such a record (`LIFE002`, `LIFE003`). The commit check blocks (`EVIDENCE_NOT_CURRENT`, or `EVIDENCE_TIME_UNKNOWN` where the time of another version cannot be read). Nothing chooses by file order or by the highest name, no supersession is invented, and a decision made before the conflict is judged as it was.
- **Six smaller corrections.** A time in a gap that a packet copies is compared as an instant, so one instant written two ways is one gap (`MISS005`). Every completed retrieval of a selection, and not only the one behind a `not_retrieved` entry, must have been attempted no later than it completed and must have completed by the as-of time (`MISS001`, reported at the unit). A completed retrieval that gives no completion time, or no start time, that can be compared exactly cannot show that, and is reported the same way. So is each completed retrieval of a selection whose as-of time cannot be compared exactly. A pointer with a `~` that is not `~0` or `~1` does not resolve, and what reads it treats it as it treats any pointer that does not resolve. A wrapper that two derivations share is named once in `COR001` and `COR002`. A registry time finer than a microsecond is reported as one that cannot be compared exactly, and no longer as a time without a zone. The strict reader refuses a whole number that a double does not hold, such as `9007199254740993`. It already refused such a fraction, and the documentation said it refused both.
- **Two evaluation cases declare more codes.** `CASE-LIN-03` and `CASE-LIFE-01` make an older version current beside its newer one, which is a version conflict. `CASE-LIN-03` now declares `AUTH004`, `LIFE002`, `LIFE003`, `LIFE008` and `LIN003`, and `CASE-LIFE-01` declares `AUTH004`, `LIFE002`, `LIFE003` and `LIFE008`. Their data and their mutations are unchanged. The text of the `ROLE004` finding in `CASE-ROLE-03` and of the `COR002` finding in `CASE-COR-01` changed, and those two cases declare the codes they always did.
- **Tests.** Four machine-readable matrices state the contracts in 212 rows, and independent oracles judge them. Generated and rearranged states, with recorded seeds, check that an answer does not change when only the order, the spelling of a time or the serialization changes. Architecture tests show that the validator, the commit check and the ledger each ask the one function for each rule, that a stand-in for that function changes what they answer, and that nothing in the validator, the commit check or the response check turns a number into a double except to show it. Two tests that pinned the earlier behavior, for an unresolved parent and for an unrelated retrieval, were rewritten.

### Known limitations

The standing claims and limits are on the [claims and limits](docs/claims-and-limits.md) page.

## 1.0.10, 30 November 2026

A reader-page revision. The banner returns to the top of the README, under the opening paragraph, and its four drawings no longer repeat the title and the subtitle. The architecture, the contracts, the schema, the validators, the gateway, the examples, the other figures and the evaluation statuses are unchanged.

### What changed

- **The banner follows the opening.** It sits under the title, the subtitle and the opening paragraph, and the ten-minute path starts directly after it. In 1.0.8 and 1.0.9 it came after the path and the Quickstart, under "Go deeper", where it read as a second beginning and the navigation started only below it. "Go deeper" now opens with a short transition that says the path is complete.
- **The drawings do not repeat the title and the subtitle.** The README gives both directly above the banner, so the four drawings (narrow and wide, light and dark) now begin with their first panel. The alt text and the description of each drawing no longer open with the subtitle, which the picture does not show any more.
- **The space above and below the banner is equal.** Each drawing keeps 20 units of extra space above its first panel. Measured in GitHub's rendering of the README, ink to ink, the space above the banner and the space below it differ by at most 1 px in the five cases measured: desktop in light and dark (45.5 px each in light), tablet in light, and phone in light and dark.
- **The panels are unchanged.** The panels, the arrows and the colors are as in 1.0.9.
- **Tests.** The reader-experience tests check the order of the opening, one title and no picture after the path, the transition, that each drawing begins with its first panel and says neither line, that the alt text does not repeat the subtitle, and the space above the first panel.

### Known limitations

The standing claims and limits are on the [claims and limits](docs/claims-and-limits.md) page.

## 1.0.9, 27 November 2026

A corrective release for two gaps in the validator's lifecycle and role checks, and one in how it reads a time. The schema, the data of the examples, the figures, the reference commit check and the evaluation statuses are unchanged, and the contract pages now state the rules these checks enforce. A set of records that passed before still passes, unless it falls into one of the gaps below.

### What changed

- **A packet version is judged by the versions that exist.** When a later version of a packet exists, the older version must be invalidated or superseded, whether or not the later version lists it as a prior version (`LIFE004`). "Later" is read from the numbers in the version names (`v2` before `v10`), never from the order of the files. Names that cannot be put in order are neither before nor after each other, and `LIFE006` reports them.
- **A prior version is an earlier version of the same packet.** Each entry of `prior_version_references` must be a C04 packet that exists, a version of this packet that comes before this one, and listed once. An entry that names the packet itself, a later version, another packet, or a name that cannot be put in order with this one, and a version listed twice, are reported and not treated as links (`LIFE007`; `REF004` reports a packet that does not exist). Before, such an entry could make `LIFE004` blame the wrong packet, or pass unnoticed.
- **An active packet rests only on current records, wherever it cites them.** The records behind its claims, inferences, conflicts and gaps (the observation of a negative, the dependency failure of an unavailable gap, the record behind a stale one) are one set, the same set the availability check reads. A challenge link is not part of it (`LIFE003`). Before, only claims and inferences were read.
- **Each pair of roles is a permission of its own.** One person may be both requestor and Decision Owner of a decision, or both Decision Owner and approver, only where the registry lists that pair in `accountability.may_hold_together`, as it already had to for requestor and approver. The roles are the ones the decision uses: the requestor of the packet's context, the registered Decision Owner who reviewed that exact packet version (as the packet states it or the review log records it), and the issuer of the exact approval. A person who is registered for two roles but performs one is not found, and the order in which a pair is written does not matter (`ROLE009`; `ROLE002` remains the requestor and approver pair).
- **Two times finer than a microsecond are reported where they stand.** The issuance time of an exact approval and the time a stale gap's freshness was evaluated were read with a call that raised, so one such time stopped the whole check and produced a single folder-level message (`INP002`). Each is now a finding of its own that names the file, the record and the field, says that at most six fractional digits are read, and does not round (`ROLE004`, `MISS003`). A seven-digit fraction whose last digit is a zero is the same instant as the six-digit one and is read exactly. Review-log times were already refused when the registry is read. Other times that the checks read, such as the as-of time of a selection or a packet, are unchanged.
- **Tests.** A new module covers the packet chain, the prior versions and the packet basis, with the records read in several orders. The role tests cover each choice of reviewer and approver among three people against every set of listed pairs, with each pair written in both orders. The time tests cover each affected field. They show how the reference validator behaves on synthetic records, not how it would perform on real data.

### Known limitations

The standing claims and limits are on the [claims and limits](docs/claims-and-limits.md) page.

## 1.0.8, 27 November 2026

A reader-path revision. The ten-minute path is rebuilt as five numbered steps on the README page, and it ends with a conclusion and one practical first step. The architecture, the contracts, the schema, the validators, the gateway, the examples, the figures and the evaluation statuses are unchanged.

### What changed

- **The ten-minute path can be finished.** It starts with one invoice and runs in five numbered steps: the problem, the decision packet, what the controller reviews, who decides and what stays separate, and what to do on Monday. In 1.0.7 it sent the reader through five pages and ended at two contents tables.
- **The path has an ending.** It says what the reader can now explain, what is reusable, what can be run, what remains a reference pattern and where the limits are, and it names one first step for another architect: pick one recurring decision and replay one recent case on paper with its Decision Owner.
- **Numbering and navigation agree.** The paper's "Next" links carry the chapter number, as the "previous" links do, and the guided reading paths no longer number some stops and leave others unnumbered.
- **Less repetition.** The Quickstart and the contents tables are no longer part of the path, and the README no longer repeats the long list of what a pass does not establish; claims and limits keeps it. The banner, which repeated the introduction, now follows the path. The drawing is unchanged.
- **Plainer prose.** The path is written in ordinary sentences about what a record, a check or a contract does.
- **Tests.** The reader-experience tests check the numbering of the path, its ending, the order of the correction, the four reasons for the refused release and the limits that stay beside them, and the chapter links.

### Known limitations

The standing claims and limits are on the [claims and limits](docs/claims-and-limits.md) page.

## 1.0.7, 26 November 2026

A corrective release for five gaps in the reference commit check and the reference validator, and a related one in the role check. The schema, the figures, the evaluation statuses and the data of the examples are unchanged, and the contract pages now state the rules that the checks enforce. A set of records that passed the checks before passes now, unless it falls into one of the gaps below.

### What changed

- **An evidence precondition does not depend on the order of the evidence.** A rule that reads evidence selects the usable records that the proposal and the grant name, read together, and is satisfied only if at least one exists and every one of them satisfies it. Records that disagree fail it, whichever is listed first, and a record that was not usable counts neither for nor against (`PRECONDITION_FAILED`).
- **A derived record is used only while the inputs it declares are current.** At commit, a record derived from other records is refused when an input it declares, at any depth, was not current at the attempt, and a precondition does not rest on it. An earlier attempt is judged as it was: a later supersession does not reach back into it (`EVIDENCE_NOT_CURRENT`).
- **A verified effect stays as it was first verified.** An effect is fixed by the first verified version of a receipt that states it, whichever version that is, and a later version that repeats the verified outcome keeps it as it was (`ACC006`). A version that states one effect twice, differently, is found.
- **A claim_id names one claim of a version.** Two claims of one version of a record do not share an id, so a claim reference is never resolved by the position of a claim. The same id in another record or in another version is valid (`REF008`).
- **A completed retrieval is in order.** The retrieval that a `not_retrieved` entry rests on was attempted no later than it completed, and it completed by the as-of time of its selection. An attempt time that cannot be read cannot show it (`MISS001`).
- **A review is found in the log as an instant.** The time of the review that a packet states is compared with the registry's review log as an instant, and not as written (`ROLE003`).

### Known limitations

The standing claims and limits are on the [claims and limits](docs/claims-and-limits.md) page.

## 1.0.6, 26 November 2026

A corrective release for gaps in the reference validator and the reference commit check, which an independent review of 1.0.5 confirmed. The contracts, the schema, the figures, the evaluation statuses and the data of the examples are unchanged, apart from one generated evaluation case. A set of records that passed the checks before passes now, unless it falls into one of the gaps below.

### What changed

- **A gap rests on the retrieval of its own selection.** A `not_retrieved` entry names a retrieval unit of the selection it belongs to, at that selection's version, and the unit completed by the selection's as-of time at the instant the entry states. A unit of another selection with the same name no longer stands in for it (`REF006`, `MISS001`).
- **Provenance is explicit and ordered.** A source record assertion is an original and names no parent (`LIN007`). A declared parent was admitted and ingested by the time its child was admitted, and a packet or an action that cites a derived record does not rest on an input that came later (`LIN008`, `PKT007`, `EVIDENCE_NOT_YET_ADMITTED`). A supersession goes from the record that holds it and does not end there (`LIN009`).
- **Records that wrap one source record are one origin.** Source assertions that declare the same source system, record locator and immutable version are counted once when corroboration is judged (`COR001`, `COR002`).
- **The state of the target does not depend on the order of the records.** The records of the latest instant before the attempt are read together, and a disagreement about a value leaves it unresolved (`PRECONDITION_FAILED`).
- **Version names are exact.** The order of the versions of a record is read from the numbers in the names and is never guessed. `v1` and `v01`, or a name with no number, cannot be put in order: that is reported (`LIFE006`), and it blocks the grant (`GRANT_SUPERSEDED`) and the receipt replay's reading of a latest version. The schema is unchanged.
- **Effects and attempts of a receipt.** Each effect is for the action and the target of its receipt (`AUTH010`), and a later version that repeats a verified outcome keeps each effect as it was recorded (`ACC006`). The ledger counts an attempt at no less than its observed effects say, in the unit of the limit. Receipts that claim one execution attempt id are one attempt, found in each (`ACC007`) and counted once.
- **One evaluation case was rebuilt.** `CASE-LIN-01` built its cycle on a source record, which is now a finding of its own, so it builds the cycle between two derived records and still shows only `LIN001`.

### Known limitations

The standing claims and limits are on the [claims and limits](docs/claims-and-limits.md) page.

## 1.0.5, 25 November 2026

A corrective release for four gaps in the reference validator. The contracts, the schema, the figures, the examples and the evaluation statuses are unchanged. A set of records that passed the checks before passes now, unless it falls into one of the four gaps below.

### What changed

- **A decision snapshot is held together.** The context, the selection built under it and the packet built on both state one as-of time, compared as instants and not as written (`10:00:00Z` and `11:00:00+01:00` are one time, in a stored response as well). The selection reads no time outside the interval of its context. A packet cites only records that were available at its as-of time, a record admitted exactly then included, and a later correction does not make an earlier packet wrong. A proposal rests on the context of its packet. A packet time that cannot be compared exactly is an input error (`PKT002`, `PKT006`, `PKT007`, `RESP006`).
- **A mandatory obligation cannot disappear from a packet.** A packet carries every obligation of its own selection, once, and lists none that its selection does not hold, whatever a response made from the packet then says (`PKT008`, `PKT009`).
- **A deterministic finding names its inputs.** A finding that is the result of a rule applied to records names at least one parent. The registry of the example says which two producers compute over data outside the records, the duplicate check and the screening, with a new optional `inputs` key (`LIN006`).
- **A verified outcome is final.** A later version of a receipt may repeat `completed_verified` or `not_executed_verified` and may not go back to an unresolved state or become the other one, and the replay of the ledger keeps the verified outcome instead of reading a completed attempt as reserved again. Unknown and then completed stays valid. No correction of a verified outcome is defined (`ACC005`).
- **A pass is described more narrowly.** The pages say that a pass shows that the records agree wherever the checks compare them. They no longer call the examples internally coherent.

### Known limitations

The standing claims and limits are on the [claims and limits](docs/claims-and-limits.md) page.

## 1.0.4, 25 November 2026

A reader-facing cleanup. Nothing functional changed: the contracts, the schema, the examples, the figures, the checks and the evaluation statuses are exactly as in 1.0.3.

### What changed

- **No "AI assistance" section in the README.** The section is removed, together with the pointers to it.
- **Example 05 names no version.** The sentence about what its claim check leaves out is now version-neutral.

### Known limitations

The standing claims and limits are on the [claims and limits](docs/claims-and-limits.md) page.

## 1.0.3, 25 November 2026

A reader-experience patch. The contracts, the schema, the examples, the checks and the evaluation statuses are unchanged, so every check gives the same result as in 1.0.2.

### What changed

- **The reading path no longer explains how the repository is built.** The figures page lists each figure with its caption and description and no longer describes how the pictures are drawn and rebuilt. The pages that show a figure carry no generation note and no link to the wide drawing, the description of the architecture overview no longer says how its drawing adapts to the width of a screen, and the guides no longer repeat the platforms and Python versions the checks run on.
- **Maintainer notes are on one page.** The generated files, the checks, the hygiene scan and the steps of a release are in `docs/maintainers.md`, which no reading path links to. The [contributing guide](CONTRIBUTING.md) keeps what a contributor needs: setup, the required checks, how to change examples and figures safely, and the rules.
- **Shorter reference pages.** The scripts guide, the evaluation guide's table of repository checks and this changelog say what a reader needs and leave the implementation detail to the scripts and the tests.

### Known limitations

The standing claims and limits are on the [claims and limits](docs/claims-and-limits.md) page.

## 1.0.2, 25 November 2026

A corrective release. The contracts and the validation surface of the schema are unchanged, so everything that validated against 1.0.1 still validates.

### What changed

- **The commit check is time-consistent.** At commit, the reference gateway uses only what was available at the attempt. Evidence admitted after the attempt and a "not revoked" check made after it can no longer authorize it, and a time that is missing, unknown or cannot be compared exactly blocks. Only the capacity the ledger held by the attempt counts, a cancelled or failed attempt keeps its capacity until its verification, amounts are compared exactly as written, and anything the check cannot read blocks with a reason instead of passing or ending in an error. Business time, admission time, freshness, lifecycle state and the time of the revocation check are kept apart. Five reason codes were added (21 in all), each with a stored evaluation.
- **Every input is evaluated or rejected.** A contract id that is not a string or names no contract, a file named like a contract that is not one, and a stage file without its `evaluations`, `cases` or `statements` collection each end in a diagnostic that names the file, the stage, the problem and what to do. An explicit empty collection is reported as such, a schema-only run no longer indexes the folder, and unrelated raw exports stay usable. JSON is read strictly (`NaN`, `Infinity`, a repeated key, a number a double cannot hold and a document nested more than 40 levels are input errors). Nothing disappears silently.
- **A response cannot define its own lifecycle.** Whether a response is `current` or `withdrawn` comes from its packet and its as-of time, and a withdrawn response carries the packet's own reason. A response about an invalidated packet that says it is current, omits its status or words withdrawn advice as current now fails. A free-form response must state at least half of the packet's supported claims, and its status words, figures, currencies, record identifiers and labels are checked in every kind of statement. These are mechanical checks, not a judgment of meaning.
- **What a reader may not know cannot change what they see.** The viewer's output is built from the inputs the permission decision allows, after the decision is bound to the requesting principal, tenant and purpose. A reader who may know only that coverage is limited receives exactly the configured wording. This is snapshot validation and a reference projection, not an authorization service.
- **A claim is held to every reference.** A supported claim that cites a payload or several references is compared with all of them: it states the payload's status and its figures, each beside the right field name and none beside a field it does not cite, and nothing the payload does not hold. A model inference may not state a figure its ancestry does not hold.
- **The executor holds the authority.** The assistant proposes, and the payment executor is the grantee of every grant and the executor of every receipt. A receipt under another principal's grant fails.
- **Verified no effect is scoped.** A rejection before submission, a verified no effect for one attempt, target and scope, and an unknown outcome are three different things, in the example, the figures and the guidance. A gateway rejection alone is not proof about every external effect.
- **Teaching examples.** The two AI summaries no longer state a figure or a comparison that their ancestry does not hold, and a generated "retrieved retrieved" was fixed.
- **A calmer first read.** The README starts with the title, the problem, the architecture's response and one next step, with no version code or status block, and the banner follows the first paragraph so that a narrow screen meets the words first. The banner and the figures that led with codes now lead with the concept, and the paper and guides name a thing before its identifier. The receipt figure no longer calls four outcomes the only receipt states, the late-correction figure queues the release under the approval, and a missing gap says that nothing was found in the sources that were read and not that nothing exists. Identifiers stay in the JSON, the schema, the diagnostic codes and the reference tables, and links to the sections of 1.0.1 that were renamed still land.

### Known limitations

The standing claims and limits are on the [claims and limits](docs/claims-and-limits.md) page. The checks added in this release are mechanical: the permission-bound output is a reference projection and not an authorization service, and the response checks do not show that prose means what its packet means.

## 1.0.1, 24 November 2026

A corrective release. The contracts and the validation surface of the schema are unchanged, so everything that validated against 1.0.0 still validates.

### What changed

- **Validator correctness.** `validate_examples.py` reports five states: PASS, FAIL, SKIPPED, NOT ASSESSED and INPUT ERROR. A stage passes only if it evaluated something, so an empty examples folder, an empty example or a skipped stage is no longer a PASS. A malformed document produces a diagnostic with a fix instead of a traceback, and a stage that needs another stage says so. A run that leaves stages out ends with `PASS for the stages that ran` and says that its result says nothing about the skipped ones, and `check_all.py` does the same. A duplicated schema diagnostic was removed. The response validator now separates canonical validation, which compares a response with what its renderer produces and catches reversed meaning, from structural free-text validation, which checks named constraints and does not prove the prose is correct.
- **Corrected authorization and role semantics.** Permission is decided before anything about an input is disclosed, so a requestor who may not know that a restricted record exists cannot learn that it exists, is stale or was checked. Figure F09, example 04, the contract text and the guidance say so, and tests show that nothing leaks. The worked example keeps the requestor, the Decision Owner, the approver and the executor apart, and records that the controller holds two of the roles because the policy allows it. The packet is reviewed before the first approval, and the timeline says what was visible when.
- **Clearer onboarding.** The README starts from one invoice problem, puts the Quickstart before the architecture and offers a ten-minute path. The contract pages explain that the JSON examples are self-contained snapshots, why they repeat the metadata of the records they cite, and where the compact human view is.
- **Removal of internal and redundant material.** The evaluation catalogue no longer repeats constant, duplicated or process text. Its JSON files are the source; the CSV files and the test sections of the oracles page are generated from them, and each fixture lists the contracts it actually uses. Internal-process wording and obsolete repository attributes were removed.
- **Corrected evaluation claims.** The statement that no evaluation has been run was too broad. The contracts and synthetic examples are tested, and real-world effectiveness has not been evaluated. The evaluation tests, fixtures and baselines now use five defined states (RUN / PASS, RUN / FAIL, NOT RUN, NOT ASSESSED, UNSET). All twelve tests were reviewed: none can be run without an implementation, so all are NOT ASSESSED, where 1.0.0 listed them as NOT RUN. A row cannot claim a run without its command, input and output.
- **Prose and terminology.** Slogans, slash-heavy phrases and repeated qualifiers were rewritten, and several chapter titles now describe their subject instead of making a point. "Approver" replaces "accountable approver", the page that maps questions to chapters is now called the question index, and Figure F02 now shows that an approval and a grant are both recorded in C06 and what the gateway rechecks at commit.

### Known limitations

- **Real-world effectiveness has not been evaluated.** The 12 tests, 70 fixtures and 12 matched baseline records are NOT ASSESSED, and the 47 domain parameters are UNSET. No test was run in this release.
- **Accessibility has not been formally assessed.** The automated figure checks are not an accessibility assessment, and usability on a phone was not tested with people or devices. No screen-reader test, WCAG audit or PDF/UA check has been performed and no conformance is claimed: NOT ASSESSED.
- **The limitations listed for 1.0.0 otherwise still apply:** the paper is Markdown only, product statements are dated, and the example is one invented domain.

## 1.0.0, 24 November 2026

The first public release of this repository, under the [MIT License](LICENSE).

### What it contains

- **The paper**: 15 Markdown chapters, from the overview to "Start with one decision, not a platform", with the glossary, [claims and limits](docs/claims-and-limits.md) and an [implementation guide](docs/implementation-guide.md). The [glossary](docs/glossary.md) gives one name to each concept and keeps legitimate variants apart, such as the three senses of "context".
- **The technical reference**: the [architecture reference](architecture/README.md) and 7 [contract pages](contracts/README.md), C01–C07, preserving all 41 field groups.
- **A schema bundle**: [`schemas/contracts-v1.schema.json`](schemas/contracts-v1.schema.json), a documentation-only JSON Schema (Draft 2020-12) with 38 valid and 64 invalid embedded examples. The [contract change record](contracts/CHANGES.md) pins its validation surface and says how a change to it is recorded.
- **A synthetic worked example**: 13 folders and 37 contract instances telling one invented supplier-payment story, with raw exports, a registry, stored gateway evaluations and an assistant response, and a validation command.
- **Evaluation guidance**: the [evaluation guide](evaluation/README.md), the oracles, human-outcome guidance and a catalogue of 12 tests, 12 matched baseline records, 70 fixtures and 47 domain parameters. Every status is NOT RUN or UNSET.
- **A figure set**: 11 figures and a banner, each with a caption, alt text and a text description, in light and dark.
- **Tooling**: the validation command and the repository checks behind [`scripts/check_all.py`](scripts/check_all.py), with an optional external-URL check and a GitHub Actions workflow that runs them.
- **A license**: the [MIT License](LICENSE) covers the whole repository: the paper and other text, figures, schemas, contracts, examples, scripts and tests.

### Known limitations

- **No evaluation has been run.** EV01–EV12, the 70 fixtures and the 12 matched baseline records are NOT RUN; the 47 domain parameters are UNSET. The repository's own checks are deterministic checks on invented data and say nothing about a real system.
- **The paper is Markdown only.** No PDF or Word edition is included in this release.
- **Accessibility has not been formally assessed.** Practical structural and visual checks were performed: every figure has alt text and a text description, every page has one H1 and no skipped heading level, and colors are always paired with a text label. No screen-reader test, WCAG audit or PDF/UA check has been performed and no conformance is claimed: NOT ASSESSED.
- **Product statements are dated.** Statements about Azure options carry their verification date, 17 November 2026, and may be out of date. Links to public records can move.
- **The example is one domain.** The supplier-payment story is invented to need no specialist knowledge. It shows the contracts at work; it is not evidence that the architecture works.

[Claims and limits](docs/claims-and-limits.md) · [README](README.md)
