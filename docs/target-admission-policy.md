# GENERAL target admission and full-history research policy

This policy defines when a canonical Super Loto archive snapshot may become the
active FIFO target. New targets use V4 full-history research. V3 packages remain
supported only for exact historical claim recovery and compatibility.

## Admission

1. The newest canonical archive is staged as the queue's latest snapshot.
2. The staged snapshot is independently materialized and checked against the
   immutable archive identity, Data Guard result, chronology, and isolated target.
3. Every suitable canonical draw strictly before the target date is assigned to
   the current research partition. Previously consumed HOLDOUT dates, prior
   TRAIN/DISCOVERY dates, and offline-development dates are reusable as historical
   discovery/training data for this later target.
4. V4 does not carve current-target edge HOLDOUTs out of the discovery set.
   Every suitable pre-target row, including historical HOLDOUT and
   offline-development rows, is included in current discovery/development.
5. Earlier HOLDOUTs remain historical feedback only. They are never presented
   again as fresh independent validation, and the current active target does
   not wait for a new sealed HOLDOUT pair.
6. The 40-draw discovery minimum and 44-draw V3 package admission condition are
   not active research gates. V3 package construction and exact historical
   replay remain available for existing V3 records.

An active FIFO snapshot remains pinned while it has recoverable research work.
Neither a 40-draw discovery minimum nor a 44-draw package is required to start
the new target's research.

## Discovery and prospective evaluation

New V4 research always uses the complete pre-target archive as discovery and
development input. There is no current-target sealed-score claim for that same
history. Historical performance is measured with chronological full-history
Walk-Forward/time-ordered cross-validation; a newly discovered executable
forward formula is registered for prospective scoring only on later canonical
draws. Its discovery target and all earlier rows are never backfilled as
independent future tests. Reverse research remains retrospective only.

Successful research without a current sealed HOLDOUT score is recorded as
`RESEARCH_CAPTURED_UNEVALUATED` / `NO_FRESH_SEALED_HOLDOUTS`. This is neither
`NO_ELIGIBLE_CANDIDATE` nor `EVALUATED`. No historical score is fabricated,
and no method is automatically promoted.

## Research boundaries

- The isolated target and all later archive rows remain excluded from discovery,
  training, feature construction, and model selection.
- Every suitable pre-target archive record is accounted for exactly once in the
  current discovery or current fresh-HOLDOUT role.
- Historical HOLDOUT and offline-development records may enter later discovery,
  but cannot be promoted into fresh independent validation.
- Forward Walk-Forward and time-ordered cross-validation remain chronological.
- Reverse chronology remains separately labelled retrospective stress testing,
  never forward predictive evidence.
- Cross-validation, deterministic synthetic testing, archive integrity, exact
  chronology, and target-isolation checks remain active.
- No automatic method promotion or method-registry update is introduced.
- Old user/manual/Pydroid formula reports are not imported into GENERAL agent
  memory. GENERAL's own validated learning remains append-only.
- The admission maintenance command is offline-only and makes zero NVIDIA
  requests. State changes are published only through the scoped state writer.

## Operational entry points

- Scheduled autonomous research performs target admission before offline
  discovery or provider work.
- The manual GENERAL Sealed Target Admission Maintenance workflow performs the
  same offline operation and requires the exact dispatch confirmation
  `I_APPROVE_SEALED_TARGET_ADMISSION_MAINTENANCE_NO_NVIDIA`.
