# GENERAL bidirectional sealed evaluation orchestration v0.5

## Purpose and boundaries

The latest archive draw is the isolated current target. Its number set and any record on or after its date are excluded from discovery, training, candidate selection, validation, and scoring. The archive is validated by Data Guard before any split. The exact archive bytes are hashed and copied to a content-addressed snapshot before a claim is evaluated.

Forward and reverse discovery are separate hosted requests. The forward request receives only discovery rows ordered oldest-to-newest; the reverse request receives only the same discovery partition ordered newest-to-oldest. Neither request receives the other direction's payload or candidate list. Each response is parsed and direction-checked independently; IDs are then namespaced before the sanitized outputs are combined. Forward proposals must label themselves forward and reverse proposals must label themselves reverse; the model cannot use a both label to bypass directional isolation.

A successful one-shot claim requires one safe DSL specification matching the first eligible `forward` proposal and one matching the first eligible `reverse` proposal; `both` labels are rejected in isolated passes. If either directional candidate is missing, mismatched, unrepresentable, or fails synthetic preflight, evaluation is skipped. The evaluator may not select an alternative after validation outcomes are seen. A proposal/spec is not a method registry entry or proof of a mechanism.

The labels A→B→C, A→T and MOD5→T remain open method families unless their exact mathematical definitions have been formally approved. The generic safe catalog described below is a separate exploratory baseline and must not be treated as silently defining those methods or any proposal in open PR #59.

## Active research scope and disjoint windows

The only active scope is the 6-of-60 draw history dated 2020-08-02 onward. Records before that date are not part of the canonical archive, must be rejected, and are never supplied to GENERAL or any agent.

For R60, each new partition uses three chronological, non-overlapping roles without compacting rows across a consumed date:
- Reverse holdout: up to 30 earliest still-unconsumed rows from the oldest contiguous eligible block. The two immediately following canonical rows remain available as later-state context.
- Discovery: every other unconsumed row between the directional holdouts, including the exact context rows reserved at each boundary.
- Forward holdout: up to 30 latest still-unconsumed rows from the newest contiguous eligible block. The two immediately preceding canonical rows remain available as training context.

A consumed date is excluded from every later discovery/validation role. Its canonical neighbours do not become adjacent merely because the consumed row is omitted. The offline development ledger and append-only sealed ledger are both validated and their consumed date sets are combined; the offline-memory digest is pinned into every new claim. New windows advance from the oldest and newest still-unconsumed contiguous blocks. Every reverse target must retain its exact two immediately following canonical states in the available roles; every forward target must retain its exact two immediately preceding canonical states in discovery or earlier forward validation. The same geometry is preflighted for both directions before hosted inference, irrespective of whether the eventual model proposal uses DSL v2. A minimum of 40 unconsumed discovery rows and at least two independent validation targets per direction is mandatory; the minimum is never silently reduced. If either contiguous boundary cannot supply the exact neighbours, preflight stops before any provider request. With 80 initially unused pre-target R60 rows, the first split remains 20 reverse / 40 discovery / 20 forward. Dates/counts may be shown in the public plan; draw-number sets may not.

No pre-scope discovery, evaluation, diagnostic, or baseline path exists.

## Candidate freeze and safe DSL

Each independent research request can propose at most five textual hypotheses and at most one execution specification. The strict proposal parser requires the exact direction of that request. The coordinator accepts only forward-labelled proposals from the forward request and reverse-labelled proposals from the reverse request, remaps IDs into disjoint namespaces, and retains at most the first candidate/specification per direction for a claim. There is no post-validation substitution. Every retained spec is checked by the restricted JSON expression DSL and deterministic synthetic 6-of-60 tests before any claim.

The DSL executes no model-provided Python, code, imports, file/network access, or dynamic functions. A DSL-valid expression is still not canonical, does not change the registry, and is not evidence of predictive ability. If a hypothesis cannot be represented faithfully by the DSL, its spec must be omitted; meanings of A→B→C, A→T and MOD5→T are never approximated silently.

## Forward candidate evaluation and two-way chronological testing

The frozen forward candidate is tested on the newest sealed R60 forward holdout. Each row is ranked using only the discovery rows and prior validation rows that had already occurred before that row. The report includes one line per test date with training count, hit count, and matched top-six column positions 1 through 6; it never exposes either the target number set or the actual predicted number values.

The frozen reverse candidate is tested on the oldest, disjoint R60 reverse holdout. For each test date, ranking uses only strictly later historical draws. Rows are evaluated newest-to-oldest. The report again records date, hit count and matched top-six column positions without revealing target numbers or predicted number values. Because later draws are used for this direction, this result and its blocked reverse-time folds are retrospective stress tests only—not evidence of predicting future draws.

Time-ordered cross-validation is reported separately for the forward interval and the reverse interval. The folds reuse their respective sealed interval, so fold results are correlated summaries and are not independent confirmation. No shuffling is performed. Mean overlap must be compared with the uniform-random expectation of 36/N hits per six-number set (0.6 for R60); scores alone cannot establish a mechanism.

A separate, pre-registered GENERAL-SAFE-DSL-CATALOG-v1 baseline replays each eligible historical target independently in both directions across the full available history. For each forward target, selection/scoring uses only earlier draws; for each reverse target, selection/scoring uses only later draws and is marked retrospective-only. The catalog is fixed in source before viewing archive outcomes, is independent of the AI-selected candidates, and contains six explicitly named generic scoring baselines. This full-history baseline is not an implementation/approval of A→B→C, A→T or MOD5→T. Replaying the same historical window on future runs is a reproducibility audit, not a newly untouched independent holdout.

For DSL variables such as `draw_age` and generic candidates such as the recent-five-draw baselines, ranking age is direction-relative: forward evaluation starts age zero at the latest prior draw, while reverse retrospective evaluation starts age zero at the nearest strictly later draw. The safe DSL engine and fixed-catalog baseline are tested against this distinction.

## Per-draw reports and interpretation

The per-draw details record:
- direction, date and frozen/canonical candidate identifier and SHA-256;
- the number of rows in the direction-appropriate reference history;
- hit count from zero to six;
- the one-based position(s) among the six selected columns that matched.

Reports omit target number sets, predicted number values and full candidate rankings. They include separate forward/reverse summaries and the active-scope summary, tested date ranges, hit distributions, uniform-random expectations, hashes, protocol limits, and explicit caveats. Historical dates that cannot be scored because the direction-appropriate minimum reference history is unavailable are listed with a skip reason and available-versus-required history count; they are never silently dropped or counted as zero-hit tests. No candidate is automatically promoted, no method registry status changes, and no formula is called proven.

The append-only ledger stores both directional holdout dates, the exact set of dates consumed before each claim, candidate/specification hashes, archive snapshot hash, and evaluation status. Later preflights reconstruct the remaining unconsumed chronology from that ledger and fail closed if a consumed date is missing from the current archive. A date consumed by either holdout in either direction cannot re-enter later discovery or be reused as a fresh validation date. The claim and snapshot must be committed before scores are calculated. If evaluation later fails, the claimed dates remain consumed; the system fails closed. A regression test adds new draws after a prior claim, checks that one new draw is insufficient, then verifies that fresh non-overlapping windows become available once the original history minimums are met.

## Billing and operational safeguards

Unit tests and offline preflight do not send hosted inference requests or score the real archive. The manual workflow currently performs exactly two hosted discovery requests—one isolated forward request and one isolated reverse request—only if its existing exact free-only/no-billing confirmation, independent verification that both requests are within free use, and global NVIDIA safety lock all pass. The manual confirmation phrase authorizes up to three requests, but this workflow uses two and performs no automatic retry. Each response's safe usage/limit metadata is recorded separately. No paid service, credit-card-required setup or automatic billing transition is authorized. A provider rate limit is not proof of free allowance. CI and offline tests make no hosted requests.

## Known limits

- The only supported AI research and evaluation pool is 6-of-60 using records dated 2020-08-02 onward.
- The generic full-history baseline is a fixed, bounded catalog, not an exhaustive search across every possible formula.
- The restricted DSL cannot faithfully express every conceivable state transition/crossover rule. Unsupported semantics remain untested rather than approximated.
- The reverse direction is inherently retrospective because it uses later data. It must never be combined with forward results as evidence of future prediction.
- Lottery draws are uncertain; no prediction guarantee or advantage claim is made.


## V3: reusable training history with independent holdouts

Partition V1 and V2 remain supported exactly for their recorded historical claims. New autonomous research continues to use partition V3, with a corrected separation between reusable TRAIN/DISCOVERY history and protected VALIDATION/HOLDOUT dates.

The admission planner maintains two distinct date sets:

- **Discovery-only history:** dates previously supplied to GENERAL in a TRAIN or DISCOVERY role, including legacy GENERAL memory intervals, V1/V2 discovery intervals, and prior V3 discovery exposures. These dates may be supplied again as training/discovery in later research. They are never eligible to become a new forward or reverse holdout.
- **Unavailable dates:** dates already used or reserved as forward/reverse validation holdouts, consumed offline development dates, and every date in a still-RESERVED V3 package. These dates remain excluded from all new package roles. Claimed/evaluated V3 holdouts remain protected; discovery rows from those packages remain reusable.

Missing or unreconstructable historical provenance still fails closed. Discovery history is reconstructed for audit and role separation, but it is no longer treated as permanently consumed training data.

Every V3 package remains one exact contiguous chronological interval, with a reverse holdout, a discovery middle, and a forward holdout. The existing minimums and bounds remain unchanged:
- at least 40 discovery draws;
- at least two independent validation draws in each direction;
- at most 30 draws per directional holdout;
- no package larger than 100 rows;
- no compaction across protected holdout dates;
- target and all post-target rows excluded.

The discovery middle may reuse previously exposed TRAIN/DISCOVERY dates. Both holdout windows must consist only of dates that were not previously exposed as discovery and were not already consumed as validation/development feedback. The two holdouts must be disjoint and chronologically ordered. This prevents an old discovery row from being silently promoted into a supposedly independent test.

The canonical package ID binds the archive, target, role dates, prior unavailable-date snapshot, prior discovery-only snapshot, and offline-development-memory digest. The reservation is appended to the same evaluation ledger before either provider request can run.

Package lifecycle:
- `RESERVED`: all package dates are temporarily locked before provider access.
- `EXPOSED`: discovery was submitted to the provider. Discovery dates remain reusable only in future discovery roles; unclaimed holdout rows may be considered for a new package because they were not shown to the model or scored.
- `CLAIMED`: an exact frozen directional pair owns the two holdouts. The same claim and dates must be resumed after interruption.
- `EVALUATED`: the sealed evaluation completed. Both holdouts remain permanently protected; discovery rows remain reusable as training/discovery.
- `RELEASED`: the workflow proves no provider request was sent. No package date was exposed, and a later attempt requires a fresh package identity.

A same-package retry after discovery exposure must use the exact original package and exposure identity. A pending sealed claim takes precedence and can only resume with its original candidates, archive snapshot, and holdout dates. A successful package does not exhaust the active target; the existing scheduler may continue when another independent package exists.

Full-archive training reuse does not waive independent validation. If the remaining chronology cannot provide two fresh holdouts in each direction plus the 40-draw discovery minimum, the scheduler waits for genuinely new eligible history. It must not recycle old discovery as a holdout, lower the minima, or expose the target to manufacture an eligible package.

The package registry contains only dates and safe provenance metadata, not draw-number sets, target values, or per-draw scores. Reverse results remain retrospective-only.

## Recovery after a completed V3 sealed evaluation

If a V3 claim has reached `EVALUATED` but the local hidden-target scoring step is interrupted, recovery reuses only the exact evaluated claim, archive snapshot, and forward/reverse candidate pair recovered from validated GENERAL memory. It does not send another hosted-model request and does not score either sealed holdout again.

The scheduler permits this path only after a terminal `FAILED/SEALED_EVALUATION_INCOMPLETE` attempt bound to the same V3 package. Before reusing the package, preflight revalidates its archive and package identity, the complete prior-unavailable-date snapshot, both original holdout date lists, and the unique matching `EVALUATED` claim. The new scheduler attempt remains bound to the original package-exposure attempt ID. If the exact claim or candidate pair cannot be recovered, the workflow fails closed rather than starting fresh discovery or reopening consumed dates.
