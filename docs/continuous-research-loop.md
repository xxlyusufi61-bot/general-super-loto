# GENERAL bounded continuous research loop

## Purpose

The autonomous research workflow now supports a serial chain of complete
research runs. A six-hour scheduled trigger starts a session. After one complete
research/evaluation attempt and its matching Telegram outcome report, a small
read-only controller determines whether another full run is eligible. If so,
a dedicated workflow job dispatches exactly one successor run.

Each successor repeats the existing archive refresh, one-active-target queue
capture, offline discovery, NVIDIA authorization and lock gates, directional
research, sealed evaluation, state publication, and Telegram reporting. The
system does not loop only the model-prompt step and does not create parallel
research attempts.

## Session behavior

- A scheduled trigger opens a continuous research chain. The chain has no
  fixed session-duration limit and no maximum research-iteration count.
- Each iteration is a separate GitHub Actions workflow run. The original
  session ID and start timestamp are propagated for lineage and audit; neither
  is used to expire the session or cap the number of turns.
- The existing 60-minute timeout on an individual scheduled-cycle job remains
  unchanged. It is a per-run infrastructure timeout, not a session-duration
  or research-turn ceiling. A successor is a separate workflow run.
- Each successor is accepted only on main, through workflow_dispatch, with
  action continue, and actor github-actions[bot]. The child verifies its parent
  run is this workflow and that the parent's dedicated continue-research job
  actually dispatched it. Manually selecting continue does not authorize a run.
- The dispatch job gets only contents: read and actions: write. Existing
  scoped writer Apps and their permissions are unchanged.

## Continuation gates

The controller proceeds only when all conditions pass:

1. The current iteration has reached a terminal state and its matching success,
   no-candidate, or failure Telegram report was confirmed.
2. The expiring free-only authorization remains active.
3. The remote global NVIDIA lock is verified clear.
4. The shared rate-limit ledger is readable and has capacity for both initial
   directional requests in the next turn, using either the ordinary forward and
   reverse categories or the retry reserve selected by the existing scheduler.
5. The ordinary prepare_cycle preflight confirms that the exact active target,
   archive snapshot, retry provenance, pending sealed claim, consumed holdout
   dates, and fresh directional validation windows make another attempt eligible.

A `NO_ELIGIBLE_CANDIDATE` result for one V3 package is not terminal by itself.
The session continues only when normal scheduler preflight can reserve another
package with at least 40 chronological discovery draws and two independent
holdouts in each direction. Earlier GENERAL TRAIN/DISCOVERY rows may be reused
in the discovery role. They may never be promoted into a new forward or reverse
holdout. Holdouts must be dates never exposed to discovery and never previously
scored or consumed. Unclaimed holdouts from an EXPOSED package may be reused
only when they were never shown to the model and were never scored. The session
stops when no such independent package remains or another existing gate fails.

The controller reads state through the existing verified state-store hydration
path and checks the NVIDIA lock and rate-limit ledger read-only. It runs
prepare_cycle against a temporary hydrated copy. It does not publish runtime
state, migrate the remote budget ledger, reserve NVIDIA requests, activate or
pause authorization, clear a lock, or update the target queue.

The ordinary request reservation remains the final authority immediately before
each provider call. The existing 30-request normal rate ceiling, immutable
40-request hard ceiling, 1,500-request rolling daily budget, category
allocations, and retry accounting remain enforced by general_nvidia_guard.py.
The continuation preflight requires two available request slots so it does not
start a partial forward/reverse pair.

## Target continuity and research integrity

Every successor begins by refreshing the canonical archive and applying the
existing one-active-target queue rules. An unfinished target remains pinned to
its exact archive snapshot. A newer draw is staged as the latest archive
snapshot and cannot replace unfinished work. Once the existing sealed
evaluation and queue lifecycle resolves the old target, a later iteration can
advance to the newer target.

The loop does not change discovery or evaluation methodology:

- Target and post-target draw values remain hidden from discovery, training,
  tuning, and selection.
- The archive scope remains 6-of-60 draws dated 2020-08-02 and later.
- Forward walk-forward and time-ordered cross-validation remain chronological.
- Reverse research remains a separate retrospective stress test, never
  predictive evidence.
- Consumed sealed holdout and offline development dates remain unavailable for
  later research. Prior TRAIN/DISCOVERY dates may be reused as future discovery,
  but cannot be reclassified as independent validation holdouts.
- A→B→C, A→T, and MOD5→T remain open research-family labels only.
- The user's earlier manual/Pydroid formulas and reports remain outside GENERAL
  research context. GENERAL may use only its own validated append-only learning.
- Candidates remain hypotheses. There is no automatic selection, promotion, or
  canonical approval.
- Validated forward DSL formulas from each GENERAL/open-research cycle are
  registered in the append-only forward_formula_tracking namespace. A formula
  is scored only on canonical draws strictly later than its discovery target,
  using each target's exact earlier chronological prefix and a frozen spec.
  Newly registered formulas are not backtested on already-observed draws.
- Every later draw is added to the reference prefix only after its own score is
  recorded. Reverse formulas are excluded from this predictive tracker; reverse
  evaluation remains retrospective stress testing only.
- Per-draw tracking receipts retain aggregate hit counts and prefix hashes,
  never target/predicted number sets or rankings. Tracking receipts are not
  included in model prompt context, are not tuned against, and do not promote
  formulas or modify the method registry. The tracking pass itself makes no
  provider request and may run even when no hosted research attempt is eligible.

A `NO_ELIGIBLE_CANDIDATE` outcome ends the current active-target session only
when the scheduler has no independent V3 package with fresh forward/reverse
holdouts and the fixed discovery minimum to reserve.
The controller never invents random attempts: it continues only through the
normal package-eligibility preflight and the existing authorization, lock,
rate-budget, and reporting gates. If the latest archive has advanced to a
different eligible target, the existing scheduler preflight decides whether
that newer target may begin. Retryable failures can continue only through
existing retry rules; manual-unlock requirements for `WORKFLOW_FAILED` and
`PROVIDER_DELIVERY_UNCERTAIN` are unchanged.

## Telegram and dispatch reliability

A successor is dispatched only after the iteration's state/report stages and
Telegram outcome step complete successfully. If an actual research attempt was
made, a confirmed Telegram success, no-candidate, or failure report is required.
If no research attempt was made because the queue has no new target, the session
can stop with WAITING_FOR_NEW_LATEST_DRAW without inventing a missing research
report. If Telegram delivery for an actual attempt is uncertain, the chain
stops to avoid duplicate reporting. The controller sends one workflow-dispatch
request and never retries an ambiguous dispatch; an uncertain dispatch is
reported as blocked rather than risking two children.

A separate stop-status message reports budget exhaustion,
authorization or lock failure, missing eligible work, and other safe stop
reasons when the research report itself was successfully delivered. It is not
used to replay or compensate for an uncertain Telegram research report.

## Validation boundary

The new controller has deterministic offline tests for session identity,
expiration, iteration ceilings, Telegram gating, dispatch authorization, and
read-only budget-capacity checks. Workflow syntax and existing continuity,
target-queue, sealed-evaluation, research-memory, and coordinator regressions
run in the existing pull-request CI workflows.

Passing these tests verifies the code paths they exercise only. It does not
activate the production writer-validation variable, migrate the live budget
ledger, dispatch a live research run, make a live NVIDIA request, or prove that
Telegram delivery occurred in production.

## V3 package chaining

For each eligible active target, the existing continuous controller evaluates one complete V3 package per iteration. After terminal state and Telegram reporting are confirmed, PR #129's existing continuation job starts the next full workflow run. A later package may reuse prior GENERAL TRAIN/DISCOVERY history in its discovery middle; it must reserve fresh, disjoint forward and reverse holdouts that were never exposed to discovery and were never scored. The package identity binds both the protected-holdout snapshot and the prior-discovery snapshot.

The continuous session remains open-ended subject to the existing authorization, global-lock, rolling NVIDIA budget, FIFO, reporting, and package-eligibility gates. When no package meeting the fixed chronology, 40-draw discovery minimum, and independent 2+2 holdout requirements remains, the session stops with `WAITING_FOR_FRESH_SEALED_WINDOWS`. No archive row is invented, no minimum is lowered, and no prior discovery date is silently reclassified as untouched validation data.
