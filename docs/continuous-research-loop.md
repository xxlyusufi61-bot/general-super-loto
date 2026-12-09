# GENERAL bounded continuous research loop

## Purpose

The autonomous research workflow runs one complete, serial research cycle for
the latest eligible FIFO target. A six-hour scheduled trigger starts a session.
After a terminal outcome and its matching Telegram report, a read-only
controller decides whether another full workflow run is eligible.

Each successor repeats archive refresh, one-active-target queue admission,
offline discovery, authorization and global-lock checks, directional research,
applicable evaluation, state publication, and Telegram reporting. The system
does not loop only a model-prompt step or create parallel research attempts.

## Session behavior

- A scheduled trigger opens a continuous research chain. The chain has no
  fixed session-duration limit or maximum research-iteration count.
- Each iteration is a separate GitHub Actions workflow run. The original
  session ID and start timestamp are propagated for lineage and audit.
- The existing 60-minute timeout applies to one scheduled-cycle job, not to the
  overall session.
- A successor is accepted only on main, through workflow_dispatch, with action
  continue, and actor github-actions[bot]. The child verifies that its parent
  is this workflow and that the dedicated continuation job dispatched it.
- The dispatch job gets only contents: read and actions: write. Existing
  scoped writer Apps and permissions remain unchanged.

## Continuation gates

The controller proceeds only when all conditions pass:

1. The current attempt has a terminal outcome and its matching Telegram
   success, no-candidate, discovery-only, or failure report is confirmed.
2. The expiring free-only authorization remains active.
3. The remote global NVIDIA lock is verified clear.
4. The shared rate-limit ledger is readable and has capacity for the next
   directional request pair, using ordinary categories or the retry reserve
   selected by the existing scheduler.
5. The ordinary prepare_cycle preflight confirms the immutable active target,
   archive identity, retry provenance, any pending legacy sealed claim, and
   the applicable research partition.

The controller reads state through the verified state-store hydration path and
checks the NVIDIA lock and rate-limit ledger read-only. It runs prepare_cycle
against a temporary hydrated copy. It does not publish runtime state, migrate
the remote budget ledger, reserve NVIDIA requests, activate or pause
authorization, clear a lock, or update the target queue.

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
Telegram outcome step complete successfully. A confirmed discovery-only
Telegram message counts as the terminal research report. If delivery of an
actual research report is uncertain, the chain stops to avoid duplicate
reporting. The controller sends one workflow-dispatch request and never retries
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
