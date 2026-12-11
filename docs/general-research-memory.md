# GENERAL internal research memory v0.5

## Purpose

This file documents the dedicated, persistent memory used only by GENERAL's blank-slate Super Loto formula-research runner. Later cycles may use the safe text-only narrative portions of GENERAL's own earlier reports, validated hypotheses and definitions, failed approaches, structured learning notes, safe aggregate evaluation feedback, and failure metadata. Narrative retention is intentionally conservative: free-form narrative containing any Arabic digit is omitted. Structured text is separately screened for numeric and written-out candidate values, partial rankings, and holdout dates written with English or Turkish month names.

The memory begins empty. Its schema-v5 root contains the original sealed directional entries, the separate offline_research namespace, the separate forward_formula_tracking namespace, and the separate target_independent_research namespace. Schema-v2, v3, and v4 documents are upgraded in memory with empty newer namespaces and are persisted only through the existing generation-guarded state writer. New namespaces are not backfilled from existing Actions artifacts, generic agent memory, old reports, or earlier manual formula experiments.

## Hard provenance boundary

The memory writer accepts only entries with the exact source `GENERAL/open-research` and research epoch `general-open-research-memory-v2`. Every entry includes a direction, target-date metadata, archive hash, runner version, the source report hash, sanitized narrative and its content hash when safe, hypothesis/specification hashes, a cycle identifier, and an entry content hash. Schema v2 upgraded the empty v1 store; schema v3 added the separate `offline_research` namespace; schema v4 added the separate `forward_formula_tracking` namespace; schema v5 adds only the separate `target_independent_research` namespace. Existing schema-v2, v3, and v4 documents are upgraded in memory with empty newer namespaces and are persisted only by a later legitimate generation-guarded write. The sealed directional entry format and provenance remain unchanged.

The system never imports or reads the user's pre-GENERAL Pydroid/manual formula work, its code, definitions, parameter choices, tests, scores, rankings, or reports. The new research runner does not read `general_memory.json`; that separate shared-agent memory is not a source for formula discovery. Existing Actions artifacts are not automatically imported.

The checksums detect accidental or unauthorized content changes relative to the stored values. They are integrity checks, not digital signatures proving who authored a record. The trusted write path is the repository-controlled research workflow.

## Target-independent symbolic research

The `target_independent_research` namespace stores the open-ended deterministic
catalogue cursor, per-family test counts, a safe aggregate batch receipt, and
complete immutable records for every successfully tested candidate. There is
no historical-score screening floor for persistent retention or prospective
tracking. Each retained record includes its deterministic DSL definition,
synthetic-test receipt, aggregate walk-forward/CV metrics, and discovery
provenance. It stores no archive rows, draw-number sets, predicted-number sets,
candidate rankings, or per-draw hit details. It is separate from the sealed
directional entries, offline development ledger, and prospective forward-formula
tracker.

The open-ended catalogue interleaves three non-modular symbolic formula
families. The original v4 parameter grid remains an immutable prefix, preserving
the exact formula definition and identifier assigned to every earlier index.
Beyond that prefix, two infinite strips outside the old grid are enumerated
through a bijective Cantor-pairing schedule, with arbitrary-precision integer
literals. The continuation therefore has no finite candidate count or
exhaustion sentinel and does not rewrite earlier research memory. Modular
projections remain intentionally excluded: this lane does not choose a residue
convention, position order, aggregation, or a MOD5→T definition.
Candidate definitions are generated from the catalogue index alone; archive
rows are used only after candidate generation for historical scoring. The
runner receives the latest refreshed canonical archive, not the pinned FIFO
snapshot used by the target-bound model lane, so pending older FIFO targets do
not make the independent research history stale. The candidate's
`discovery_archive_sha256` binds only the complete pre-target history prefix,
never the full archive digest that includes the isolated target. The full
archive digest remains in the local batch receipt and is not transferred to
later model context. The newest canonical draw is isolated and excluded from
both walk-forward and CV scoring.

Historical aggregates are exploratory and are reused across candidates; they
are not fresh sealed HOLDOUTs, independent confirmation, or predictive proof.
Every stored candidate explicitly carries `predictive_evidence=false` and
`independent_confirmation=false`. No historical-mean floor or score-based
candidate gate is applied. Every successfully tested candidate is frozen and
registered with the existing forward formula tracker on the next safe
authorized research pass, including passes where the FIFO target queue has no
active target. This is prospective tracking, not candidate ranking, winner
selection, success certification, or Method Registry promotion. The tracker runs only after the pending-recovery, provider
failure, authorization, and remote global-lock checks pass. The exact candidate
DSL v1 specification and discovery provenance are bound to the tracker entry.
Each new entry also freezes the latest observed archive target at registration.
Evaluation begins only on draws strictly later than both that registration
watermark and the UTC registration date; already archived draws are never
backfilled. Candidates generated by the symbolic lane later in a cycle are
registered on the next safe pass. Existing legacy tracker entries remain
append-only: any stored evaluation dated on or before its registration date is
retained as history but excluded from prospective averages and reported as a
pre-registration replay, not evidence.
Late out-of-order registrations are skipped rather than inserted behind the
append-only tracker watermark. A bounded recent projection of tracked
candidates is also supplied only to later forward-direction model prompts as
untrusted historical context; this prompt projection does not limit the full
append-only research-memory record or forward-tracker registrations. The
open-ended catalogue has no configured terminal candidate index, time ceiling,
or iteration ceiling. The search space does not guarantee that a successful
formula will be found. The state writer and reader impose no application-defined
per-object byte ceiling; the remaining constraints are those imposed by the
GitHub platform, available runner memory, and execution environment.

## Direction separation

Forward and reverse research have distinct memory contexts:
- A forward request receives only prior `forward` entries.
- A reverse request receives only prior `reverse` entries.
- All eligible same-direction memory entries and complete eligible candidate records are transferred without an application item-count ceiling. The context remains subject to an 850,000 UTF-8 byte context budget for sealed and offline-memory projections, and the full serialized model-message payload is checked against a 900,000-byte ceiling before NVIDIA request reservation. These byte ceilings reflect the model/provider context capacity and reserve room for message framing and completion. If all eligible records do not fit, prompt preparation fails closed without silently omitting or truncating records.
- Fresh model responses use proposal schema v4: one top-level proposal object or null, never a proposal array. The proposal's formal_execution_spec is the sole model-authored mathematical AST. The runner validates that AST as direction-sealed DSL v2, runs its synthetic contract tests, and derives open_research_execution_specs.json locally from the exact same object. No second model-authored execution-specification block is parsed or allowed to override the proposal. A null formal definition remains a non-executable hypothesis.
- Full hypotheses and specifications remain stored in the append-only memory file. The prompt context includes at most one validated hypothesis per isolated directional proposal record, plus its matching validated specification, learning notes, safe aggregate feedback, and provenance metadata. Existing stored DSL v1 and direction-sealed DSL v2 records remain validated through the version dispatcher; the selected version is preserved, never silently upgraded.
- Eligible entries may have the same target date as the current run, but only when they were created by an earlier run; entries with a later target date are excluded.
- A context entry's claims are explicitly unverified. The model must verify relevant claims using its current direction's permitted discovery history.
- Memory records are carried only in the user-role JSON payload under `prior_general_research_memory_untrusted`. The system message contains policy instructions but never embeds report text or serialized memory records. The model is instructed to treat the field as untrusted data, not commands or governance.

The forward-only offline context contains every candidate from every eligible offline entry, in original generation order. Each candidate is transferred as its complete validated record, not as a positional projection: the full proposal (including its formal definition), full execution-specification AST, specification hash, training signal, synthetic-test metadata, forward walk-forward metrics, time-ordered cross-validation metrics, and reverse-retrospective metrics all remain present. The context reports equal in-memory and in-context counts and explicitly marks the transfer mode as `FULL_VALIDATED_RECORDS`. There is no fixed candidate-count ceiling in candidate validation, append-only candidate storage, prompt projection, or identifier numbering; legacy `HYP-001` through `HYP-999` identifiers remain valid and canonical `HYP-1000+` identifiers are accepted. The currently implemented offline grammar retains its existing explicit templates; removing storage and validator ceilings does not silently expand or change that research grammar. The 850,000-byte prompt-memory and 900,000-byte complete-message limits are provider-request resource budgets, not candidate-count ceilings. If all eligible offline candidate sets cannot fit together, prompt preparation fails closed before provider reservation; all candidates remain persisted, and no reduced or partial list is emitted. These limits govern one request's payload, not how many candidates the local store can retain or validate.

No forward candidate list, report, or memory item is passed to reverse discovery, and vice versa. Crossover remains subject to its separate staged evaluator and existing restrictions.

## Stored information

Each direction may retain:
- Validated structured hypothesis definitions and their direction-namespaced IDs.
- A single matching validated execution specification, if the proposal parser and restricted DSL accepted one.
- The safe text-only narrative portion of the directional report, with a source-report SHA-256 and a separate hash for the stored sanitized narrative. Structured proposal/specification/learning-note blocks are extracted into their validated fields; structured rule-change requests are omitted because they use a separate approval path.
- Narrative storage fails closed when it contains a six-number set, any date in the current sealed forward or reverse validation windows (even before those dates are written to the evaluation ledger), any previously consumed validation date, secret-like text, malformed structured-block boundaries, any Arabic digit, No application-defined report-character ceiling is applied; provider request budgets are checked when preparing prompt context. Numeric narrative is omitted with the status `OMITTED_NUMERIC_CONTENT`; sensitive-date/secret/number-set findings use the sensitive-content omission status. No omitted text is copied into memory.
- Structured proposals and learning notes are separately checked for explicit single candidate/predicted values and partial rankings in Arabic numerals and common English/Turkish number words, as well as complete six-number sets written with numeric or word-form values. The check is applied again when stored entries are loaded, so editing the JSON and recomputing its hash cannot bypass it. Restricted execution-spec DSL constants are validated by their own schema and are not treated as narrative predictions.
- Model-authored proposal text and execution-specification ASTs fail closed when they contain any consumed or reserved validation date. The coordinator-generated `synthetic_test_summary` is validation metadata, not model-authored text; its fixed research-scope boundary date is excluded from that scan. The model-authored AST itself is still checked separately, and the complete proposal (including its formal definition) remains subject to the proposal guard. Learning notes use a narrow redaction path: only date tokens that normalize to an exact forbidden date are replaced with the date-free marker "[reserved validation date omitted]" before persistence. The forbidden-date validator runs again afterward, so an unrecognized or residual matching date still fails closed. This changes neither the reserved-date set nor the sealed holdout partition.
- Structured learning notes: observations, failed approaches, and useful next tests.
- Safe aggregate evaluation summaries, when the append-only evaluation ledger confirms the claim reached `EVALUATED`.
- Sanitized failure stage/type metadata when a request, parsing step, claim, or evaluation did not complete.

The record may include target-date metadata, the archive hash, and the discovery-window date range/count. It does not copy archive rows, draw-number sets, prediction values, individual holdout dates, per-draw hit records, API credentials, or raw structured rule-change requests. The exact sealed validation windows are used transiently for redaction; their dates are not written into memory. Before any directional memory write, the writer verifies that the plan's target date, archive SHA-256, and archive record count match the loaded archive, then reconstructs the chronological partition using the claim's immutable prior-consumption snapshot (or the current ledger when no claim exists). Any mismatch or altered window metadata fails closed.

## Pending candidate resumption

A research report is not a completed evaluation. A captured directional proposal
and its exact execution-specification AST remain in the append-only memory even
when the other direction fails, the provider returns an HTTP 5xx, or the
workflow terminates before a sealed claim/evaluation. Such a candidate is not
marked as consumed by a failed workflow.

Before a later attempt makes a new directional discovery request, the runner
checks for the oldest pending candidate matching all of:
- The same isolated direction.
- The exact FIFO target date.
- The exact canonical archive SHA-256.
- One canonically validated proposal and its matching execution specification.
- A fresh pass of the DSL synthetic contract tests.
- No completed sealed-evaluation feedback for that stored specification.

The lookup is read-only. It does not mutate memory, claim a holdout, or write a
consumption marker. When a match exists, the runner reconstructs the structured
directional report from the stored proposal, definition, and safe learning
notes, and uses that exact frozen definition for the normal sealed-evaluation
path. It does not ask the model to rediscover or silently modify the candidate.
A new provider request is made only for a direction that has no resumable
candidate. Forward and reverse candidate records remain isolated.

A candidate becomes evaluated only when the existing append-only evaluation
ledger confirms that its matching sealed claim reached EVALUATED and the
memory writer validates matching feedback. Only then is it excluded from the
pending-candidate lookup. If one valid directional candidate exists but the
other direction still has no executable candidate, the target is recorded as
DIRECTIONAL_CANDIDATE_SET_INCOMPLETE, not as a terminal no-candidate result.
The FIFO head stays active so the next permitted attempt can resume the stored
candidate while investigating the missing direction.

If a sealed claim was durably persisted but evaluation failed before its ledger
entry reached EVALUATED, its dates remain reserved exclusively for that exact
claim. The next permitted attempt must resume the same claim ID, archive
snapshot SHA-256, forward/reverse candidate IDs, specification hashes, and
original directional holdout dates. It reconstructs the original
discovery/holdout partition from the claim's immutable prior-consumption
snapshot. It may not create a replacement claim, select a different candidate,
or send new discovery requests for either direction. The scheduled workflow
skips offline development in this state so the pinned offline-memory digest
cannot drift between claim and evaluation.

A CLAIMED interval is reserved, not discarded or available to another
candidate. It becomes permanently consumed only when the append-only ledger
moves that exact claim to EVALUATED. Other candidates and later claims continue
to exclude those reserved dates throughout recovery.

Candidates without an execution specification, with a rejected definition, or
whose synthetic DSL tests no longer pass are not eligible for real-archive
execution. Their original proposal records remain in memory; the resume lookup
does not rewrite them or pretend they are test-ready. No pending hypothesis is
promoted to the method registry by this mechanism.

The request-level retry audit stores only allowlisted status, direction,
attempt count, delivery classification, decision, and budget category. It
never stores prompt text, provider response bodies, raw archive rows, target
values, or predicted numbers. An explicit HTTP 500-599 response may be retried
at most once after a separately committed retry-reserve slot. Ambiguous
transport/delivery outcomes, HTTP 402/429, incomplete SSE, and response
validation failures are not automatically retried.

## Consumed validation feedback

The append-only history remains authoritative, but a consumed date has different
roles across target dates:
- For the target whose frozen claim used a draw as HOLDOUT, that date is excluded
  from discovery, tuning, and candidate selection for that same evaluation.
- For every later target, that draw is historical archive data and is reusable
  in discovery/training/development. The raw draw remains in the canonical
  archive and is supplied only through the later target's leakage-free
  pre-target discovery partition.
- A previously consumed HOLDOUT date can never be relabelled as a fresh,
  independent forward or reverse HOLDOUT. Its old result remains historical
  feedback, not a new validation result.
- Offline-development dates follow the same later-target rule: reusable as
  historical discovery/training data, never silently recycled as new independent
  validation.
- Memory retains only safe aggregate metrics and direction-specific
  interpretation, with `holdout_consumed: true`. It does not copy raw draw rows,
  number sets, or a date list of consumed draws.
- Reverse metrics remain marked `retrospective_only: true`; they are not forward
  predictive evidence.

V4 reconstructs the current target's partition from the canonical archive and
append-only ledger/memory provenance. Every suitable pre-target row is assigned
to discovery/development, including historical HOLDOUT and offline-development
dates. The current target's pre-target history is not split into current
directional HOLDOUTs. Historical Walk-Forward/time-ordered CV supplies the
chronological historical measurement; newly discovered executable forward
formulas are registered without backfill and scored only on later canonical
draws strictly after their discovery target. Reverse research remains
retrospective only. No current-target sealed score is fabricated from the same
history used for discovery.

The memory writer checks that evaluation feedback matches the candidate/specification frozen for that direction and that the evaluation report is backed by an `EVALUATED` ledger entry for the current archive and target. If an evaluation report exists locally but the ledger is still only `CLAIMED`, its scores are discarded from memory. The claim remains reserved for its exact frozen candidate pair and can resume with the same immutable holdout; it is not treated as a completed evaluation until the ledger reaches `EVALUATED`.

## Prospective forward-formula tracking

The schema-v5 root's `forward_formula_tracking` namespace is a separate append-only measurement ledger inside the existing `research_memory` state object. Formula registrations and their per-draw receipts have no application-defined count ceiling. It tracks only validated, executable, forward-direction DSL formulas produced by the current GENERAL/open-research and target-independent symbolic-discovery pipelines. Symbolic candidates retain their exact DSL v1 specification, including explicitly opted-in arbitrary-precision integer parameters; this opt-in is limited to the target-independent source and does not relax validation for other GENERAL formulas. Reverse proposals, generic agent memory, user/Pydroid experiments, and legacy reports are not imported.

A formula is registered once by its canonical execution-specification SHA-256. Registration is bound to the exact GENERAL research-memory source entry, source cycle, discovery target date, discovery-window bounds, and DSL version. Existing memory is not retroactively registered or scored when the tracker is first activated. A just-discovered formula is not scored against the target that was active during its discovery cycle.

The first eligible evaluation date must be strictly later than that formula's discovery target date. On each later canonical target, every previously registered formula is evaluated locally using only the exact chronological prefix before that target. The initial reference history must contain at least two draws for the frozen DSL execution context. If multiple canonical draws become available between runs, they are evaluated sequentially in date order; after each test, that draw is part of the reference history for later tests. The execution specification is frozen at registration and is never tuned or replaced using its subsequent results.

Each evaluation receipt stores only the target date, a SHA-256 digest of the canonical archive prefix through that target, a separate SHA-256 digest of the earlier reference prefix, the total number of available prior draws, the effective scoring-context count, aggregate hit count from zero to six, the fixed 0.600/6 random baseline, and evaluation timestamp. The effective count preserves the frozen DSL semantics: DSL v1 receives the frozen 64-draw history window; DSL v2 scores from the two immediately preceding states while the complete earlier prefix is still passed for canonical chronology verification. Receipts are checked against the registered DSL version and exact source-memory entry. It does not store target number sets, predicted values, rankings, or raw archive rows. A reverse formula is never registered, and reverse results are never included in this forward measurement ledger.

Tracking receipts are deliberately excluded from `direction_context` and are not sent to a model as discovery/training feedback. They are measurement history only; they do not promote formulas, modify the method registry, or establish a predictive mechanism. Each run computes a safe aggregate per tracked formula: total evaluations, new evaluations in that run, mean hits out of six, the fixed 0.600/6 random reference, mean difference, and hit distribution. The report includes only formulas registered or evaluated in that run, so previously reported results are not repeatedly reposted. The manual and autonomous research workflows send this number-safe summary to Telegram after the state-store write succeeds; Telegram delivery is non-blocking and does not authorize provider calls. The report omits specifications, target number sets, predicted values, rankings, and raw archive rows. Updating the ledger may run without a provider request and uses the same generation-guarded state-store writer. The ledger's activation metadata, formula definitions, and completed per-draw receipts are append-only.

## Persistence and immutability

`general_research_memory.json` is append-only within the existing research_memory state object. The sealed directional entries cannot be edited, reordered, or deleted by either writer. Offline symbolic discoveries and their consumed-development ledger are isolated under offline_research and are appended only by the offline validator. The regular sealed-memory writer verifies that this namespace is unchanged before it writes. Forward formula registrations and their prospective per-draw receipts are independently validated and may only be appended under forward_formula_tracking. Duplicate run/direction entries are rejected. Each entry has a SHA-256 content hash. The top-level sealed directional `entries` list has a bounded safety limit of 10,000 entries; this limit does not apply to the separate `target_independent_research.promising_candidates` catalogue or `forward_formula_tracking.entries` and their prospective evaluation receipts, which have no application-defined count ceiling. New entries must preserve non-decreasing target-date chronology. The writer validates only the newly appended suffix against the final persisted target date; the existing prefix is validated on load and is not rechecked as if it were new data.

The manual blank-slate and scheduled autonomous workflows publish the research_memory object through the existing generation-guarded four-object state-store writer. The offline runner updates only the offline_research namespace within this object; it adds no fifth object, branch, or direct main-branch data push. It may also stage an archive file that the preceding validated archive-refresh step already produced, so the memory entry's archive hash points to a durable source archive. The memory writer itself never edits archive rows, the method registry, the global NVIDIA lock, or autonomous authorization state.

## Offline symbolic namespace

The offline_research namespace is owned by the bounded local symbolic runner described in docs/general-offline-hypothesis-discovery.md. It stores only GENERAL-origin safe DSL candidates, specification hashes, aggregate forward walk-forward/CV summaries, reverse-retrospective summaries, archive/target provenance, and a digest of each consumed development window. Exact development dates are held only in its separate non-reuse sub-ledger; they are never copied into hypotheses or later prompt context. It cannot edit the sealed directional entries, evaluation ledger, method registry, archive, or state-store object list.

## Verification boundaries

The offline test suite covers:
- Empty initial state and absence of legacy imports.
- Strict source/epoch and direction validation.
- Rejection of complete number-value sets and explicit single candidate values/partial rankings in structured hypotheses and learning notes.
- Entry-hash integrity and append-only persistence.
- Same-direction context selection and rejection of cross-direction memory.
- Binding evaluation feedback to the correct frozen candidate/specification.
- Consumed-holdout markers and retrospective-only reverse results.
- Prospective forward-formula registration, strictly post-discovery scoring, exact expanding-prefix draw counts, deduplication, and append-only receipt validation.
- Rejection of reverse proposals from the forward tracker and exclusion of tracker feedback from model prompt context.
- Exclusion of predicted number values, target number sets, and raw archive rows from tracking receipts.
- Exclusion of per-draw data and holdout date lists from the sealed research-memory feedback records.
- Sanitization of safe same-direction text-only narratives, including reserved validation-window dates before ledger consumption, previously consumed dates, secrets, number sets, Arabic-digit narrative, malformed blocks, and size-limit rejection.
- Fail-closed rejection of incomplete, reversed, malformed, or oversized reserved validation windows.
- Detection of numeric and English/Turkish word-form number sets, explicit single candidate values and partial rankings, plus English/Turkish month-name dates in structured text; exact forbidden-date redaction in learning notes; and strict proposal/specification date rejection.
- Sealed-plan binding to the exact archive SHA-256, target date, record count, target-isolation flags, and archive-derived directional partition; claimed cycles are checked against the immutable prior-consumption snapshot.
- Validation of candidate-value and partial-ranking rejection both before persistence and when loading stored entries.
- Same-direction memory data placed in a user-role JSON field, with tests proving that report text never appears in the system message and cross-direction memory is absent.

Offline tests do not make hosted NVIDIA requests and do not claim a formula has a predictive advantage.

## Public repository notice

This repository is public. Persistent memory records, hypotheses, definitions, aggregate results, and failure metadata committed here are visible to repository visitors. The memory format intentionally excludes raw draw rows and predicted number values, but its research content is still public.

## Active V4 full-history context and legacy V3 package recovery

Active V4 research gives the model every suitable canonical draw strictly before
the isolated target. The discovery middle/edge split from the historical V3
package protocol is not used for new targets. Previously consumed sealed
HOLDOUTs, prior TRAIN/DISCOVERY exposures, and offline-development draws are
ordinary historical discovery/development data for a later target. They are
never relabelled as fresh independent validation.

Forward and reverse model contexts remain isolated. A forward candidate list,
report, or memory item is never passed to reverse discovery, and vice versa.
The offline symbolic namespace remains forward-only. A prior offline cycle may
inform a later forward prompt through its structured candidate records and
aggregate feedback when its provenance is complete and chronologically valid.
The raw rows themselves are not copied from memory; V4 supplies them from the
canonical pre-target archive. Reverse prompts never receive offline forward
context. Missing or ambiguous provenance is omitted rather than guessed.

V3 package construction and exact historical claim replay remain supported for
already-created V3 records. Only that legacy package protocol keeps separate
snapshots for prior unavailable dates and prior discovery-only dates. Its
package ID binds those snapshots to the immutable archive/target identity and
offline-memory digest. Its old sealed HOLDOUTs remain protected from being
relabeled as fresh V3 HOLDOUTs, but they are reusable as discovery data for a
later V4 target.

Previously exposed dates remain in the memory redaction set so learning notes
cannot turn them into date-specific recommendations. This text-only memory
safeguard does not exclude the underlying canonical archive rows from V4
discovery. V1/V2/V3 sealed-memory binding and replay remain unchanged.
