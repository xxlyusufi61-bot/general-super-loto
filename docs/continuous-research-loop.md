# GENERAL open-ended continuous research loop

## Purpose

The autonomous research workflow runs a target-bound V4 cycle when an eligible FIFO
target exists and a separate target-independent symbolic research batch on each
eligible session turn. A six-hour scheduled trigger starts a session. After the
applicable research outcomes and Telegram reports, a read-only controller
decides whether another full workflow run is eligible.

Each successor repeats archive refresh, queue admission, target-independent
exploration, any eligible target-bound directional research, state publication,
and Telegram reporting. The target-independent lane can continue when no new
draw has been admitted; it does not repeat target-specific V4 discovery for a
terminal immutable target.

## Target-independent symbolic research

Every scheduled or bot-dispatched research turn also runs a separate
target-independent symbolic search when the free-only authorization and global
NVIDIA safety lock are valid. This lane does not require an active FIFO target
or a newly admitted draw. It runs locally and makes no NVIDIA/provider request.
Before the target-bound lane materializes a pinned FIFO snapshot, the workflow
preserves the refreshed canonical archive separately. Symbolic history scoring
and forward-tracker evaluation use that latest canonical archive; target-bound
GENERAL source records are still validated against the exact pinned source
snapshot from the current run. This prevents a backlogged FIFO target from
silently freezing the independent research lane on an older archive prefix.

The candidate generator receives only a monotonically advancing integer
index. It does not receive archive rows, drawn values, target values, or
model-generated target context. The open-ended catalogue interleaves three
non-modular formula families. The original v4 parameter grid remains an
immutable prefix, preserving every already-defined candidate index and stored
record. Beyond that prefix, the runner enumerates both infinite strips outside
the old grid with a bijective Cantor-pairing schedule and arbitrary-precision
integer literals. This creates an open-ended continuation without changing
the definitions previously assigned to any existing index; there is no finite
candidate count or catalogue-exhaustion stop.
Modular projections remain excluded so that no residue convention or MOD5→T
 definition is silently selected by this research lane. Each turn tests a
 configurable batch of candidates (64 by default); there is no application
 maximum batch size. The safe declarative DSL and synthetic contract tests
 validate each definition before scoring. Candidate definitions are determined
 only by the index and parameter-pair mapping, never by archive values.

Historical evaluation first isolates the newest canonical archive draw and
 excludes its values from candidate generation, walk-forward scoring, and CV.
 Every strictly pre-target draw after the initial 40-draw training prefix is
 scored chronologically, using the complete earlier prefix available at that
 point. The walk-forward and five-fold blocked chronological CV therefore cover
 the full 02.08.2020-to-pre-target history. The same historical interval is
 reused to compare separate fixed candidates, so these aggregates are
 exploratory feedback, not fresh sealed HOLDOUTs, independent confirmation, or
 proof of predictive advantage. Previously persisted v0.4.0 receipts with the
 former 30-draw window remain readable as legacy records; all newly evaluated
 candidates use the expanded full-history window. There is no fixed historical-mean threshold:
every successfully tested candidate is retained in append-only research
memory and becomes eligible for prospective forward tracking on the next safe
authorized pass. This tracking does not rank candidates, select a winner, or
promote a method. Every eligible symbolic candidate is transferred in generation
order without a candidate-count cap; if the complete context exceeds the
provider's fixed input-byte budget, the cycle fails closed rather than silently
truncating candidate memory. The CV folds overlap the same underlying historical period
and are not a second independent dataset. A reported 6/6 historical hit is
not a future 6/6 validation.

Catalogue progress and selected aggregate receipts are appended to a separate
target_independent_research namespace within the existing generation-guarded
research_memory state object. Existing sealed-directional, V4 offline
development, and prospective forward-tracking namespaces remain separate and
append-only. This lane does not automatically promote a method to the
Method Registry or register a winner. The separate forward tracker registers
all newly tested candidates only after their frozen discovery record has been
persisted. It also runs on safe authorized passes with no active FIFO target,
so prospective tracking is not paused merely because target-bound discovery
has no work. It is gated by the pending sealed-recovery check, provider failure
markers, authorization, and the remote global safety lock. Candidates generated
later in the same run are registered on the next safe pass. Each new tracker
entry freezes the latest observed archive target and UTC registration date;
evaluation begins only on a draw strictly later than both. No already-archived
draw is backfilled. Any legacy evaluation at or before its registration date
remains append-only history but is excluded from prospective aggregates and
explicitly reported as a pre-registration replay. Only later canonical draws
can provide prospective evidence.

The continuous controller accepts another turn when either the ordinary
target-bound scheduler is eligible or the open-ended target-independent
research lane remains enabled. Free-only authorization and the remote global safety lock remain
hard gates for both lanes. Any NVIDIA request that fails or has uncertain
delivery pauses target-independent automation as well; it cannot be used to
bypass the existing manual-recovery requirements. The candidate index and
parameter coordinates have no application-defined terminal value. The search
can still pause or stop at the existing authorization, safety, provider,
recovery, workflow, or platform boundaries. An open-ended search is not a
mathematical guarantee of finding a winning formula.

## Session behavior

- A scheduled trigger opens a continuous research chain. The chain has no
  fixed session-duration limit or maximum research-iteration count.
- Each iteration is a separate GitHub Actions workflow run. The original
  session ID and start timestamp are propagated for lineage and audit.
- No custom timeout is set for the scheduled-cycle job. GitHub-hosted runner
  and platform execution limits remain external constraints.
- A successor is accepted only on main, through workflow_dispatch, with action
  continue, and actor github-actions[bot]. The child verifies that its parent
  is this workflow and that the dedicated continuation job dispatched it.
- The dispatch job gets only contents: read and actions: write. Existing
  scoped writer Apps and permissions remain unchanged.

## Continuation gates

The controller proceeds only when all conditions pass:

1. Any target-bound attempt and any target-independent batch that ran have
   their matching Telegram research reports confirmed.
2. The expiring free-only authorization remains active.
3. The remote global NVIDIA lock is verified clear.
4. For a target-bound successor, the shared rate-limit ledger is readable and
   has capacity for the next directional request pair, using ordinary
   categories or the retry reserve selected by the existing scheduler.
5. Either the ordinary prepare_cycle preflight confirms the immutable active
   target, archive identity, retry provenance, pending legacy claim, and
   applicable partition, or the target-independent catalogue has untested
   definitions remaining.

The controller reads state through verified state-store hydration and checks
the NVIDIA lock and any required rate-limit ledger read-only. It runs
prepare_cycle against a temporary hydrated copy. It does not publish runtime
state, migrate the remote budget ledger, reserve NVIDIA requests, activate or
pause authorization, clear a lock, or update the target queue.

## V4 full-history target lifecycle

New FIFO targets use sealed partition version 4:

- Every suitable canonical 6-of-60 draw strictly before the isolated target,
  from the existing 2020-08-02 scope onward, is supplied as discovery history.
  This includes dates previously used as TRAIN, DISCOVERY, sealed HOLDOUT, or
  offline development for earlier targets.
- These earlier rows are historical inputs for the later target. Their old
  evaluation results remain historical feedback; they are never relabelled as
  fresh independent validation for the current target.
- Forward and reverse discovery remain separate. Forward input is chronological;
  reverse input is reverse-ordered retrospective context only.
- The current target and all later rows remain outside discovery, fitting,
  selection, model context, and formula evaluation.
- V4 does not carve new same-target HOLDOUT windows out of the same complete
  history used for discovery. It does not manufacture a sealed score from that
  history. When no separate eligible sealed claim exists, a successful cycle
  is recorded as `RESEARCH_CAPTURED_UNEVALUATED` /
  `NO_FRESH_SEALED_HOLDOUTS`.
- That discovery-only event is terminal for the pinned target. The controller
  does not repeat model discovery against the same unchanged target. Once a
  later canonical draw is observed, FIFO admission may complete the prior
  target and promote the next chronological target.
- Historical performance is examined with chronological full-history
  walk-forward and time-ordered cross-validation. Newly discovered executable
  forward formulas are registered without backfilling and measured
  prospectively only on canonical draws strictly later than their discovery
  target. Reverse results remain retrospective stress tests, never predictive
  evidence.

The active target no longer requires a 40-draw V3 discovery middle, a 44-draw V3
package, or fresh 2+2 same-target HOLDOUTs for V4 discovery admission. The
separate first-training-window requirement used by historical walk-forward
evaluation is not a target-admission gate. The workflow still requires the
existing authorization, global-lock, request-budget, FIFO, and reporting gates
before any provider request.

## Legacy V1/V2/V3 compatibility

Historical V1/V2/V3 claims are not rewritten or silently repartitioned. Their
exact frozen archive identities, discovery partitions, candidate pairs, and
HOLDOUT dates remain bound to their original ledger records for replay and
recovery. Legacy V3 package minimums and fresh-HOLDOUT rules remain applicable
only when resuming or recovering an already-existing V3 claim. New FIFO targets
use V4 full-history discovery rather than creating another V3 package.

The continuous controller still permits a legacy V3 no-candidate attempt to
continue only when the ordinary scheduler proves another compatible package is
eligible under that legacy claim's existing rules. A V4
`RESEARCH_CAPTURED_UNEVALUATED` event is handled as a terminal outcome, not as
an unfinished V3 package.

## Target continuity and research integrity

Every workflow run refreshes the canonical archive and applies the existing
one-active-target FIFO rules. An unfinished target remains pinned to its exact
archive snapshot. A newer draw cannot replace an unfinished target; it is
staged until the queue lifecycle safely advances. No target is skipped.

The research rules remain unchanged:

- Archive scope remains 6-of-60 draws dated 2020-08-02 and later.
- Discovery, fitting, tuning, and selection use only rows strictly before the
  current target. The target and post-target values stay hidden.
- Forward walk-forward and time-ordered cross-validation remain chronological.
- Reverse research is a separately labelled retrospective stress test.
- A→B→C, A→T, and MOD5→T remain open research-family labels only. No formula
  definition is silently supplied and no method is automatically promoted.
- The user's earlier manual/Pydroid formulas and reports remain outside GENERAL
  research context. GENERAL may use only its own validated append-only
  learning.
- Candidates remain hypotheses. There is no automatic selection, promotion,
  or canonical approval.
- Forward formula tracking evaluates a frozen executable formula only on later
  canonical draws, using that target's strictly earlier prefix. Reverse
  formulas are excluded from this predictive tracker.
- Tracking receipts retain safe aggregate metrics and prefix hashes, not
  target/predicted number sets or rankings. They are not included in model
  prompt context and do not modify the method registry.

## Request limits and reporting

The ordinary request reservation remains the final authority immediately
before each provider call. The normal 30-request rate ceiling, immutable
40-request hard ceiling, 1,500-request rolling daily budget, category
allocations, and retry accounting remain enforced by
`general_nvidia_guard.py`. A continuation preflight requires capacity for both
initial directional requests so it does not begin a partial forward/reverse
pair.

A successor is dispatched only after the iteration's state/report stages and
every applicable Telegram outcome step complete successfully. If delivery of
any research report is uncertain, the chain stops to avoid duplicate reporting. The controller sends one workflow-dispatch request and never retries
an ambiguous dispatch.

A separate stop-status message reports budget exhaustion, authorization or
lock failure, missing eligible work, and other safe stop reasons when the
research report itself was successfully delivered.

## Validation boundary

Deterministic offline tests cover session identity, terminal outcome handling,
Telegram gating, dispatch authorization, and read-only budget-capacity checks.
Workflow syntax and the existing continuity, target-queue, sealed-evaluation,
research-memory, and coordinator regressions run in pull-request CI.

Passing these tests verifies only the paths they exercise. They do not
activate production writer validation, migrate the live budget ledger,
dispatch a live research run, make a live NVIDIA/provider request, or prove
production Telegram delivery.
