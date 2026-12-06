# GENERAL Autonomous Research Scheduler v0.2

## Purpose

The scheduler reuses the existing blank-slate research runner, safe JSON DSL,
sealed evaluation ledger, and Telegram reporting. It does not replace or loosen
their validation rules. A target work package remains at the FIFO head until it is either
successfully evaluated or explicitly retired after its retry budget is fully
exhausted. Empty or incomplete research results do not consume the target.
Retryable failures do not consume the target or create a new target claim.

A scheduled check refreshes and validates the canonical 6-of-60 archive
independently of AI authorization and NVIDIA lock state. The research job checks
explicit authorization and the global lock before any hosted call. It activates
one target in chronological order; a newer archive target is held while the
previous target has unfinished work or a retryable failed cycle. The
scheduler does not expose target values to discovery.

## Authorization and NVIDIA safety

- Automation remains disabled by default in general_autonomous_research_state.json.
- Activation requires the exact authorization phrase, a fresh manual free-only/no-billing
  attestation, and an authorization period of 1, 7, or 30 days.
- Activation is rejected while the existing global NVIDIA safety lock is active.
  The separate manual unlock workflow remains the only way to clear that lock.
- The former target-wide two-request cap is removed. All requests from all GENERAL
  agents now share the same provider reservation ledger.
- Shared rolling budget: at most 1,500 reservations in any 24-hour window.
- Normal operating ceiling: 30 reservations in any 60-second window. Immutable
  hard ceiling: 40 reservations in any 60-second window.
- There is no per-workflow or per-job request ceiling. Every request still reserves
  one slot in the shared rolling budget and exactly one daily category.
- Daily category allocations are forward discovery 750, forward critique 225,
  reverse retrospective diagnostics 150, between-draw research 225, and controlled
  retry reserve 150. The allocations total exactly 1,500 and are enforced separately.
- The internal budget is shared across all agents and workflows; it is not a
  provider free-tier quota or a promise that the provider will accept that volume.
- Each call's requested completion limit is at most 8,192 tokens. This is a
  response-token ceiling, not a promise that the model will use that many tokens.
- The rolling daily budget is an internal safety ceiling, not a provider free-tier
  entitlement. The provider's account quota is not queried by this controller.
  Free-use and no-billing verification remains an explicit operator attestation.
- A provider request is reserved before network access. Failed and uncertain
  submissions consume the reservation. SDK-managed automatic retries remain
  disabled; any GENERAL retry is explicit, separately reserved, and audited.
- The NVIDIA-compatible Chat Completions call uses the official OpenAI SDK's
  managed SSE streaming mode. GENERAL accumulates only `delta.content`, ignores
  reasoning-only fields, and accepts a response only after the stream terminates
  with `finish_reason=stop`. An interrupted stream or a stream without that
  terminal marker is incomplete and cannot be used as a research report.
  Incomplete streams, response-validation failures, and ambiguous transport
  outcomes are never retried automatically.
- An explicit HTTP 500-599 response is distinguishable from an unknown delivery
  outcome. For each ordinary directional request, GENERAL may make at most one
  additional attempt after an explicit provider HTTP 5xx response was received.
  The retry has to reserve a slot from the dedicated 150-per-day retry reserve
  before network access. The second 5xx ends that request; no third call is made.
  The retry is not used in one-request diagnostic or token-test modes. If the
  retry reservation cannot be committed, no retry request is sent.
- A known HTTP 5xx response does not, by itself, activate the global uncertainty
  lock. If the single retry also returns an explicit 5xx, the target is recorded
  as PROVIDER_HTTP_5XX_RETRYABLE and may be retried by a later scheduled cycle,
  subject to the normal ten-attempt target budget. These are provider-error
  retries, not permission to unlock or bypass a lock.
- A failed target remains at the FIFO head. NO_PROVIDER_REQUEST_SENT and
  PROVIDER_HTTP_5XX_RETRYABLE permit same-target retries within that existing
  budget. A valid directional hypothesis set that is still missing its matching
  second-direction candidate/specification is recorded as
  DIRECTIONAL_CANDIDATE_SET_INCOMPLETE and also retains the same FIFO target.
  Each later cycle first checks the persisted candidate memory before asking
  the provider for a direction again.
- SEALED_EVALUATION_INCOMPLETE is retryable only after the original claim was
  persisted and its directional candidates were safely appended to GENERAL
  memory. Recovery reuses the same claim ID, frozen candidate IDs/spec hashes,
  immutable archive snapshot, original discovery partition, and exact forward
  and reverse holdout dates. It does not open a new holdout or issue discovery
  requests. While a claim is pending, the scheduled workflow skips offline
  development so its pinned offline-memory digest remains unchanged.
- A CLAIMED holdout remains reserved to that exact claim; other candidates may
  never reuse it. It becomes permanently consumed only after the claim reaches
  EVALUATED. A failed or incomplete evaluation must be resumed, not discarded.
- WORKFLOW_FAILED means a provider request was sent and returned, but a later
  workflow stage failed outside the explicit incomplete-evaluation case; it is
  not automatically retried.
- PROVIDER_DELIVERY_UNCERTAIN remains blocked until a manual unlock is recorded
  strictly after that failure. Only a later scheduled cycle may then retry the
  same target. The workflow never unlocks itself.
- HTTP 402/429 responses are recorded as PROVIDER_HTTP_REJECTION_NO_RETRY
  and retain the existing global safety-pause behavior. Manual unlock does not
  override this non-retryable classification and cannot authorize a replay.
- No automatic unlocking, paid conversion, card-required service, or billing
  transition is permitted.

The manual activation action does not itself call NVIDIA. It only records the
expiring authorization. The next scheduled check may run only after the global
lock is separately clear.

## Global NVIDIA request-rate protection

Every live NVIDIA call from GENERAL Core, individual agents, coordinator execution,
blank-slate research, and the two direct API diagnostic workflows reserves a slot
through the same shared ledger before the HTTP request is sent. The ledger is stored
on the separate `general-nvidia-rate-limit-state` branch so rate accounting does not
change the canonical archive, evaluation ledger, or `main` branch.

The guard enforces a rolling limit of at most 1,500 reservations in any 24-hour
window, a 30-per-minute normal operating ceiling, and the immutable 40-per-minute
hard limit across the repository's shared NVIDIA key. There is no per-job/package
request cap; the rolling total and the five independent category ceilings are the
daily controls. It reads the current safety lock
and initializes a dedicated Git worktree for the ledger, then records each request
reservation by a normal fast-forward Git push before the provider call. This avoids
a per-request GitHub REST Contents API read/write pair and its hourly/content-write
quotas. The existing `general-nvidia-api` concurrency group serializes all provider
workflows; a non-fast-forward push or other Git failure blocks the
provider request instead of overwriting a reservation. The schema-v3 ledger
accepts only the two known schema-v2 predecessors (72/day with its original
category split, or 200/day with its original category split and four-per-package
field). Migration preserves every reservation and package identifier, updates
the daily/category policy in memory, and is persisted only with the next
separately authorized reservation. Unknown legacy configurations fail closed.
A 30-second reservation timestamp safety margin accounts for the bounded state-operation time. When 30 minute slots are occupied, GENERAL waits for an expired slot; the hard
40-per-minute validation remains a separate guardrail. When the rolling daily or
category budget is exhausted, the request is blocked until an eligible reservation
expires. A missing, malformed, unreadable, or unwriteable ledger blocks the
provider call. Failed and uncertain provider attempts still consume their
reserved slot; no automatic provider retry is performed.

The global lock has one narrowly scoped exception: the dedicated
`.github/workflows/nvidia-diagnostic.yml` may reserve exactly one forward-only
diagnostic request while the lock remains active. Its preflight and provider
reservation both query the GitHub Actions run API and require the canonical
repository, the fixed diagnostic workflow ID and path, `workflow_dispatch`,
the `main` branch, the exact one-request approval phrase, matching run/commit
identity, an in-progress run, `run_attempt=1`, and the GitHub API `actor` must
match the fixed authorized account login and immutable numeric user ID. The
runner-supplied actor environment values are not trusted. The authorized account
is the repository-connected administrator verified during PR review. The diagnostic job grants
`actions: read` for this metadata check and retains `contents: write` only for
the existing shared rate-limit and failure-lock state operations. A runner
environment flag alone never authorizes the exception.

The diagnostic run ID is permanently recorded in
`diagnostic_run_ids` in the same shared rate-limit ledger commit that reserves
its 40-per-60-second hard-limit slot. That one-shot history survives expiry of the rolling
rate window, so a second reservation or workflow rerun using the same run ID is
rejected. Normal GENERAL and agent requests continue to use the ordinary
`check` path and remain blocked by an active global lock. The diagnostic
exception does not edit or clear `general_nvidia_lock.json`; every reservation
still requires the lock to be active and the shared rate-limit push to succeed.

The state branch is operational safety data and must not be deleted or merged into
`main`. Its legacy v1 history is reconstructed from append-only reservation commits
before the first v2 request; if the full rolling 24-hour history cannot be proved,
NVIDIA requests remain blocked rather than assuming a zero daily count. The 40-per-60-second accounting covers requests routed through this
repository's shared GENERAL NVIDIA key; it cannot observe manual calls or other
projects that use the same NVIDIA account/key outside this repository. Any such
external consumer must use the same central limiter to be included in this count.
Git transport remains subject to GitHub's normal repository/abuse controls; any
fetch or push failure blocks the corresponding NVIDIA request.

## Target, archive, and holdout rules

- Only validated 6-of-60 archive rows dated 2020-08-02 or later are accepted.
- The latest draw remains isolated. The target numbers are never passed to either
  discovery request or to the evaluator.
- Forward and reverse model requests remain independent and direction-labelled.
- V1/V2/V3 sealed claims preserve their original disjoint forward/reverse
  HOLDOUT dates in the append-only ledger; exact historical claims are never
  silently re-split or rewritten. New V4 targets do not carve current-target
  HOLDOUTs out of discovery: all suitable pre-target rows enter discovery.
- A target date is reserved in the scheduler's append-only attempt list before
  the first hosted request. NO_PROVIDER_REQUEST_SENT, an explicitly received
  HTTP 5xx after its one bounded request-level retry, and
  DIRECTIONAL_CANDIDATE_SET_INCOMPLETE are retryable target outcomes.
  WORKFLOW_FAILED and PROVIDER_DELIVERY_UNCERTAIN are retryable only after a
  manual global NVIDIA unlock is recorded strictly after the failed event. The
  next scheduled cycle may retry the same FIFO target with its remaining budget;
  no automatic unlock or same-run replay occurs. Without that fresh unlock both
  failure classes remain blocked.
- A previously claimed target with an incomplete persisted evaluation is
  resumed only through its exact pending claim. That recovery reuses the original
  claim ID, archive snapshot, frozen forward/reverse definitions, and unchanged
  directional holdout dates. Those dates stay reserved from every other
  candidate. A new claim and new disjoint holdouts are allowed only after the
  prior claim is completed or the FIFO target is otherwise formally resolved.
- A directional proposal/specification captured in the append-only GENERAL
  research memory is not consumed merely because its workflow ended in failure.
  The next attempt may reuse it only when direction, target date, and exact
  archive SHA-256 all match, the stored proposal and DSL definition validate
  again, and the DSL synthetic contract tests pass. A candidate with completed
  sealed-evaluation feedback is not reused as pending work.
- If one direction has a valid executable candidate but the other direction is
  empty or failed, the pair remains incomplete rather than becoming a terminal
  no-candidate scientific outcome. The scheduler retains the FIFO head and
  the next attempt reuses the saved candidate while investigating only the
  missing direction. Reuse makes no new NVIDIA request and does not expose
  target values or holdout rows.

## Reporting and limits

On a completed evaluation, Telegram receives separate forward and reverse
messages containing candidate IDs/hashes, test dates, hit counts, and matched
top-six column positions. Target number sets, predicted number values, and full
candidate rankings are omitted. Reverse results are labelled retrospective only.

The scheduled workflow uses GitHub Actions schedule events; GitHub does not guarantee
that scheduled jobs start at an exact minute or that a hosted runner is always
available. This is recurring remote automation, not a permanently running
server process.

A successful scheduler run does not prove lottery predictability. The canonical
method registry remains unchanged; unsupported hypotheses remain untested
rather than being approximated.


## FIFO target snapshots and between-draw work

The between-draw allocation is a 30-request rolling-budget category shared by
GENERAL and its agents. It is a ceiling, not a requirement to spend the allocation.
The bounded offline symbolic task runner is now wired to the scheduled FIFO cycle.
It runs before the hosted-research authorization/global-lock gate, makes no provider
request, and consumes no NVIDIA reservation. See
docs/general-offline-hypothesis-discovery.md for its candidate grammar, data split,
evaluation contract, and separate append-only memory.

The scheduler state schema v2 contains a bounded durable FIFO. On each scheduled
archive refresh, the capture step appends every newly observed canonical draw
after the persisted observation cursor, in archive chronology. Each queue item
contains a compressed, content-addressed archive prefix ending exactly at that
target. The snapshot records its target date, row count, SHA-256, source-archive
SHA-256, and enqueue timestamp. Snapshot payloads are decompressed with strict
size limits, checked for duplicate JSON keys, validated as sorted 6-of-60 rows,
and hash-verified before use.

The queue is stored inside the existing `autonomous_research_state` object on
the dedicated state-store branch. It does not add a new state object or merge
runtime state into `main`. The scheduler materializes only the oldest snapshot
into the job workspace, then the existing archive validator, target isolation,
sealed preflight, and research workflow run against that exact snapshot. Target
numbers are not written to queue summaries or GitHub outputs. Newer targets
remain queued and cannot replace the current FIFO head.

The queue is bounded to 128 pending targets, 1.5 MB per uncompressed snapshot,
and 5 MB of total compressed pending snapshots. If a limit is reached, the
capture step fails closed without advancing the observation cursor or dropping
any target. A changed or missing historical archive prefix, corrupt snapshot,
hash mismatch, missing cursor, or unprovable legacy active-target snapshot also
blocks processing rather than silently repairing or skipping a draw.

A target leaves the FIFO only after one exact sealed-evaluation ledger
entry for the matching target date, archive SHA-256, and record count has
persisted with state EVALUATED. The scheduler records SUCCEEDED only after
the evaluation step and its state-store persistence both succeed; the finish
command independently verifies that ledger evidence before releasing the FIFO
head. NO_ELIGIBLE_CANDIDATE is not target completion: it remains in the FIFO
and may be researched again on a later scheduled cycle.

The normal retry budget is ten attempts per target. A TARGET_RETRY_LIMIT_REACHED
response only means that no additional automatic attempt is eligible. It does
not retire or consume the target.

An exhausted target may leave the FIFO only through an explicit
EXHAUSTED_RETRY_BUDGET record created by the separate manually dispatched
retirement workflow. The operation requires every recorded attempt for the
exact FIFO head to have a terminal FAILED event, the exact attempt count, and
the exact immutable archive SHA-256 and record count. It also pins the
successor's date, archive SHA-256, and record count. The attempt and event
histories are preserved unchanged. No target is silently skipped.

NO_ELIGIBLE_CANDIDATE is not target completion: it remains in the FIFO and
may be retried within the established budget. If a direction is missing, the
target is not marked EVALUATED. A SUCCEEDED attempt is accepted only after
exactly one matching sealed-evaluation ledger entry is persisted as EVALUATED.
WORKFLOW_FAILED after provider delivery remains blocked until a manual global
NVIDIA unlock is recorded strictly after its failure timestamp. The same
post-failure unlock gate applies to PROVIDER_DELIVERY_UNCERTAIN. Once the gate is
satisfied, the next scheduled cycle may retry the same FIFO target within its
remaining ten-attempt budget. There is no automatic unlock or same-run replay.
HTTP 402/429 remain non-retryable, and existing bounded HTTP 5xx retry
semantics are unchanged. A target already being processed is never replaced by
the latest archive head.

When the queue is first introduced to a scheduler state with no prior attempts,
the bootstrap cursor starts immediately before the latest canonical draw, so
the current draw is queued rather than replaying the entire historical archive.
When an older state has a terminal attempt, capture starts after its last
terminal target. An unfinished legacy target is queued only when the current
canonical archive is still exactly the raw archive recorded by that attempt:
the source archive SHA-256, final target date, and record count must all match.
This intentionally distinguishes the legacy attempt's raw-file digest (which
includes metadata and JSON formatting) from the FIFO snapshot's newly computed
canonical digest. If the original source archive cannot be proven byte-for-byte,
the scheduler stops for manual recovery rather than guessing at an old snapshot.

Every target uses a leakage-free pre-target partition with canonical archive
chronology and the isolated target completely hidden. The preflight runs before
the scheduler reserves a target attempt and before the standalone research
workflow makes hosted inference. New research uses partition version 4:
every suitable draw strictly before the target is assigned to discovery and
development. This includes prior TRAIN/DISCOVERY dates, consumed sealed HOLDOUT
dates, and consumed offline-development dates. They are reusable historical
input for the later target, never relabelled as fresh independent tests. V4
does not carve current-target HOLDOUT windows and does not require 40 discovery
draws or a 44-draw V3 package to admit a target.

Historical formula performance is examined through chronological full-history
Walk-Forward/time-ordered cross-validation. Newly discovered executable
forward formulas are registered without backfilling and scored prospectively
only on canonical draws strictly later than their discovery target. Reverse
research remains retrospective only. The scheduler records successful research
without a current sealed score as `RESEARCH_CAPTURED_UNEVALUATED` /
`NO_FRESH_SEALED_HOLDOUTS`; no score is fabricated and no method is promoted.
Historical V1/V2/V3 claims still retain their exact frozen partition for
recovery. V3 package reservation and exact claim recovery remain supported, but
V3 is no longer the active target-admission gate. The scheduler does not rewrite
historical claims, alter recorded HOLDOUT dates, use post-target data, or skip
ahead to a newer FIFO target.

V1/V2/V3 claims retain their original immutable partition and replay rules.
V3 package reservation and exact claim recovery remain supported, but V3 is no
longer the active target-admission gate. The scheduler does not lower or rewrite
historical claims, alter consumed validation dates, use post-target data, or
skip ahead to a newer FIFO target.

The implemented target lifecycle remains: RESERVED, directional discovery,
proposal/DSL validation, applicable frozen evaluation, Telegram/reporting, and
a terminal SUCCEEDED, NO_ELIGIBLE_CANDIDATE, or FAILED outcome. A valid empty
hypothesis response is a terminal scientific NO_ELIGIBLE_CANDIDATE. A sent or
uncertain provider request remains blocked for manual recovery.

## Atomic terminal finalization

A claimed target is not marked SUCCEEDED or NO_ELIGIBLE_CANDIDATE until its
sanitized directional research-memory append has passed validation. The
successful terminal event is then staged locally and published in the same
generation-guarded state-store commit as the research-memory object. This keeps
memory persistence and FIFO completion atomic: the queue head is released only
when both records are accepted by the authoritative state store.

If research-memory validation fails after a provider request was sent and
returned, the claimed attempt is recorded as FAILED with WORKFLOW_FAILED. The
FIFO head remains pending. It becomes eligible for a later scheduled retry only
after a manual global NVIDIA unlock is recorded strictly after the failure
timestamp; this never triggers a same-run retry. That retry is bound to an
append-only workflow_retry_history record linking the original failure,
post-failure unlock timestamp, and immediate retry attempt. A failed or
ambiguous final state-store publication leaves the authoritative attempt in
progress, which also blocks the FIFO; it is not treated as a successful
completion and is never retried automatically.
Telegram success
messages are sent only after the final state-store publication succeeds.
Failure notifications cover memory-append, terminal-outcome, and final
state-store publication errors.

Before checking hosted-research authorization, the scheduled cycle
materializes only the current FIFO head in the job workspace and runs the
bounded offline symbolic discovery/evaluation task (up to sixteen safe-DSL candidates screened using only the earlier training prefix). A successful exploratory
cycle appends only to the offline_research namespace in the existing general_research_memory.json object via the generation-guarded state writer, validates its number-safe report, attempts Telegram delivery, and uploads a short-lived report artifact. Report parsing and safety validation remain fail-closed: missing safety metadata, target exposure, or invalid candidate structure stops the cycle before the hosted-research gate. Once the report passes validation, a Telegram delivery problem (missing credentials, network error, or API rejection) is recorded as a warning and does not block the later authorization-, lock-, and target-gated NVIDIA stage. Delivery is not automatically retried, avoiding duplicate messages after uncertain submission. The existing sealed directional entries and evaluation ledger remain unchanged by this runner; the offline namespace is isolated inside the same research_memory object. A waiting or failed offline cycle does not consume the FIFO target, modify protected state, clear a lock, or create a provider request. No NVIDIA calls are made merely to fill the between-draw allocation.


## CLI delivery-mode guard

The command-line `--non-blocking-delivery` option is accepted only when
`--kind offline` and `--status success` are supplied together. Every other
combination is rejected during argument validation, before the report is loaded
or a Telegram request is attempted. Other report kinds and non-success
notifications therefore retain their fail-closed delivery behavior.


## Scheduler state schema v5 and retry recovery provenance

Scheduler state schema v3 introduced the bounded, append-only `recovery_history`
journal. Schema v4 retains the bounded `manual_retry_history` journal for
historical Cycle #55 provenance. Schema v5 adds `workflow_retry_history`, an
append-only record binding a post-provider `WORKFLOW_FAILED` retry to its exact
prior attempt, later manual global unlock timestamp, matching FIFO/archive
identity, and immediately following retry attempt. The journal is validated
against the attempt/event ledgers and a canonical metadata digest; it cannot
authorize a different target or be replayed.

The uniform ten-attempt budget remains. `WORKFLOW_FAILED` remains blocked until
the global NVIDIA lock has been manually unlocked after the failure timestamp.
The existing unlock command is a no-op when the lock is already clear, so merely
invoking it does not create fresh confirmation. The recorded unlock timestamp
must come from a real manual locked-to-clear transition after the failure.
There is no automatic lock change or same-run replay. HTTP 402/429 and security,
archive, chronology, target-isolation, or sealed-partition integrity failures
remain fail-closed. Legacy v1 through v4 state documents are upgraded in memory;
the generation-guarded state writer remains the only way to publish state.
All journals store metadata and cryptographic digests only, never draw rows,
target numbers, per-draw hits, or rankings.

Cycle #55 exposed a finalization-order defect: a false
`NO_ELIGIBLE_CANDIDATE` event was staged without FIFO completion before the
research-memory append had succeeded. The recovery utility retains the exact
historical generation, source snapshot, attempt, event, completed entry, FIFO
cursor, and compressed-snapshot provenance. The restored attempt remains
`FAILED / WORKFLOW_FAILED`. The old incident and its recorded retry history are
preserved for audit; they are not a live retry exception.
