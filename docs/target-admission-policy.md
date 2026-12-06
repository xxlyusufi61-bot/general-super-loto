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
4. Previously used dates are not relabelled as fresh independent HOLDOUT dates.
   Only genuinely unseen canonical edge dates may become new forward/reverse
   HOLDOUTs.
5. A fresh pair of disjoint directional HOLDOUT windows is optional for admission.
   When both directions have the existing two-draw minimum and their exact
   canonical context neighbours are available, the current formula may receive
   the normal sealed evaluation. Otherwise V4 sets `evaluation_available=false`,
   keeps every pre-target row in discovery, and research still proceeds.
6. The 40-draw discovery minimum and 44-draw V3 package admission condition are
   not active research gates. V3 package construction and exact historical
   replay remain available for existing V3 records.

An active FIFO snapshot remains pinned while it has recoverable research work.
A missing fresh HOLDOUT pair is not a reason to discard the active target, wait
for a 44-draw package, or skip to a newer target.

## Discovery-only completion

When no fresh directional HOLDOUT pair exists, GENERAL may complete discovery
without claiming a sealed score. The distinct scheduler outcome is
`RESEARCH_CAPTURED_UNEVALUATED`, with reason `NO_FRESH_SEALED_HOLDOUTS`.
This is neither `NO_ELIGIBLE_CANDIDATE` nor `EVALUATED`. No historical score
is fabricated, and no method is automatically promoted.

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
