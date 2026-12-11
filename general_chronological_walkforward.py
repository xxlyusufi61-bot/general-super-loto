"""Full-history chronological walk-forward for GENERAL's fresh symbolic catalogue.

Every eligible historical draw is tested once using only the complete earlier
prefix. After that test, the draw naturally becomes part of later training.
The active archive target is never passed to the evaluator.
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from pathlib import Path
from typing import Any

import general_hypothesis_execution as engine
import general_offline_hypothesis_discovery as discovery
import general_sealed_evaluation as sealed
import general_walkforward as baseline_engine

MIN_TRAIN_DRAWS = engine.DEFAULT_MIN_TRAIN_DRAWS
RESEARCH_SCOPE_START = "2020-08-02"
DEFAULT_FOLDS = 5
VERSION = "0.1.0"


class ChronologicalWalkForwardError(RuntimeError):
    """Raised when full-history walk-forward cannot prove chronology or isolation."""


def _canonical_day(value: Any, field: str) -> str:
    if not isinstance(value, str):
        raise ChronologicalWalkForwardError(field + " must be an ISO date.")
    from datetime import date
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ChronologicalWalkForwardError(field + " is invalid.") from None
    if parsed.isoformat() != value:
        raise ChronologicalWalkForwardError(field + " must use YYYY-MM-DD.")
    return value


def _score_summary(records: list[dict[str, Any]]) -> dict[str, Any]:
    scores = [item["hit_count"] for item in records]
    if not scores:
        return {
            "evaluated_draw_count": 0,
            "mean_hits_out_of_6": None,
            "standard_error_of_mean_hits": None,
            "hit_distribution": {str(value): 0 for value in range(7)},
        }
    standard_error = (
        statistics.stdev(scores) / math.sqrt(len(scores)) if len(scores) > 1 else None
    )
    return {
        "evaluated_draw_count": len(scores),
        "mean_hits_out_of_6": round(statistics.fmean(scores), 6),
        "standard_error_of_mean_hits": (
            round(standard_error, 6) if standard_error is not None else None
        ),
        "hit_distribution": {
            str(value): sum(score == value for score in scores) for value in range(7)
        },
    }



def _validated_catalogue() -> list[dict[str, Any]]:
    catalogue = []
    for family, template_id, rationale, raw_spec in discovery._candidate_templates():
        spec = engine.validate_execution_spec(raw_spec)
        synthetic = engine.run_synthetic_contract_tests(spec)
        if synthetic.get("status") != "PASS" or synthetic.get("real_archive_used") is not False:
            raise ChronologicalWalkForwardError("A fixed catalogue specification failed synthetic-only validation.")
        spec_sha = discovery._sha(discovery._canonical(spec))
        catalogue.append({
            "family": family,
            "template_id": template_id,
            "rationale": rationale,
            "execution_spec": spec,
            "specification_sha256": spec_sha,
        })
    return catalogue


def _training_rankings(training: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Calculate the exact fixed-catalogue scores with one pass over the prefix."""
    counts = [0] * 61
    parity_counts = [0, 0]
    final_digit_counts = [0] * 10
    mod5_counts = [0] * 5
    masks = []

    for row in training:
        mask = 0
        for number in row["numbers"]:
            counts[number] += 1
            parity_counts[number % 2] += 1
            final_digit_counts[number % 10] += 1
            mod5_counts[number % 5] += 1
            mask |= 1 << (number - 1)
        masks.append(mask)

    abc_counts = {
        "abc_persistent_membership": [0] * 61,
        "abc_disappearing_membership": [0] * 61,
        "abc_new_persistent_membership": [0] * 61,
        "abc_reappearance_membership": [0] * 61,
    }
    candidate_mask = (1 << 60) - 1
    for index in range(2, len(masks)):
        a, b, c = masks[index - 2:index + 1]
        patterns = (
            ("abc_persistent_membership", a & b & c),
            ("abc_disappearing_membership", a & b & (candidate_mask ^ c)),
            ("abc_new_persistent_membership", (candidate_mask ^ a) & b & c),
            ("abc_reappearance_membership", a & (candidate_mask ^ b) & c),
        )
        for template_id, bits_value in patterns:
            bits = bits_value
            while bits:
                lowest = bits & -bits
                number = lowest.bit_length()
                abc_counts[template_id][number] += 1
                bits ^= lowest

    recent_exact: dict[int, list[int]] = {}
    recent_mod5: dict[int, list[int]] = {}
    for window in (5, 10, 20):
        exact = [0] * 61
        residues = [0] * 5
        for row in training[-window:]:
            for number in row["numbers"]:
                exact[number] += 1
                residues[number % 5] += 1
        recent_exact[window] = exact
        recent_mod5[window] = residues

    vectors: dict[str, list[int]] = dict(abc_counts)
    vectors["at_exact_historical_frequency"] = counts
    vectors["at_same_parity"] = [parity_counts[number % 2] for number in range(61)]
    vectors["at_same_final_digit"] = [final_digit_counts[number % 10] for number in range(61)]
    for window in (5, 10, 20):
        vectors["at_recent_exact_frequency_" + str(window)] = recent_exact[window]
        vectors["mod5_recent_same_residue_frequency_" + str(window)] = [
            recent_mod5[window][number % 5] for number in range(61)
        ]
    for radius in (1, 2):
        vectors["at_neighbourhood_radius_" + str(radius)] = [
            sum(counts[max(1, number - radius):min(60, number + radius) + 1])
            for number in range(61)
        ]
    vectors["mod5_same_residue_frequency"] = [
        mod5_counts[number % 5] for number in range(61)
    ]

    return {
        template_id: sorted(
            (
                {"number": number, "score": vector[number]}
                for number in range(1, 61)
            ),
            key=lambda item: (-item["score"], item["number"]),
        )
        for template_id, vector in vectors.items()
    }


def evaluate_full_history(
    pre_target_history: list[dict[str, Any]],
    *,
    active_target_date: str,
    folds: int = DEFAULT_FOLDS,
) -> dict[str, Any]:
    """Replay all history chronologically, with fold-start and active-target discovery."""
    target_date = _canonical_day(active_target_date, "active_target_date")
    if type(folds) is not int or folds < 2:
        raise ChronologicalWalkForwardError("At least two chronological CV folds are required.")
    sequenced_history = [
        {
            "date": row["date"],
            "numbers": list(row["numbers"]),
            "sequence_index": index,
        }
        for index, row in enumerate(pre_target_history)
    ]
    checked = engine._validate_rows(
        sequenced_history,
        pool_size=60,
        field="full_history_walk_forward",
        maximum=max(1, len(sequenced_history)),
    )
    if checked[0]["date"] != RESEARCH_SCOPE_START:
        raise ChronologicalWalkForwardError(
            "Full-history walk-forward must begin at the canonical research start date 2020-08-02."
        )
    if any(row["date"] >= target_date for row in checked):
        raise ChronologicalWalkForwardError("The active target or a future row entered walk-forward history.")
    if len(checked) <= MIN_TRAIN_DRAWS:
        raise ChronologicalWalkForwardError("History is too short for the initial training window.")

    test_count = len(checked) - MIN_TRAIN_DRAWS
    fold_count = min(folds, test_count)
    if fold_count < 2:
        raise ChronologicalWalkForwardError("Not enough historical test dates for chronological CV.")

    catalogue = _validated_catalogue()
    template_by_id = {item["template_id"]: item for item in catalogue}
    test_dates = [row["date"] for row in checked[MIN_TRAIN_DRAWS:]]
    base_size, extra = divmod(test_count, fold_count)

    # Freeze candidate eligibility from each fold's earlier prefix. Inside the
    # fold, rankings can use only the prefix before the current test draw.
    fold_boundaries: list[tuple[int, int]] = []
    fold_reports: list[dict[str, Any]] = []
    fold_eligible_templates: list[set[str]] = []
    fold_index_by_history_index: dict[int, int] = {}
    cursor = 0
    for fold_index in range(fold_count):
        size = base_size + (1 if fold_index < extra else 0)
        end = cursor + size
        absolute_start = MIN_TRAIN_DRAWS + cursor
        fold_training = checked[:absolute_start]
        fold_start_rankings = _training_rankings(fold_training)
        eligible = set()
        for item in catalogue:
            scores = [entry["score"] for entry in fold_start_rankings[item["template_id"]]]
            if len(set(scores)) >= 2 and max(scores) > min(scores):
                eligible.add(item["template_id"])
        fold_eligible_templates.append(eligible)
        fold_boundaries.append((cursor, end))
        for relative_index in range(cursor, end):
            fold_index_by_history_index[MIN_TRAIN_DRAWS + relative_index] = fold_index
        fold_reports.append({
            "fold": fold_index + 1,
            "training_draw_count": len(fold_training),
            "training_start_date": fold_training[0]["date"],
            "training_end_date": fold_training[-1]["date"],
            "validation_draw_count": size,
            "validation_start_date": test_dates[cursor],
            "validation_end_date": test_dates[end - 1],
            "candidate_count": len(eligible),
        })
        cursor = end

    scores_by_template: dict[str, dict[str, Any]] = {}
    cv_scores_by_template: dict[str, list[list[dict[str, Any]]]] = {
        item["template_id"]: [[] for _ in range(fold_count)]
        for item in catalogue
    }
    test_schedule: list[dict[str, Any]] = []

    for index in range(MIN_TRAIN_DRAWS, len(checked)):
        training = checked[:index]
        target = checked[index]
        rankings = _training_rankings(training)
        fold_index = fold_index_by_history_index[index]
        fold_eligible = fold_eligible_templates[fold_index]
        tested_candidate_count = 0

        for candidate in catalogue:
            template_id = candidate["template_id"]
            ranking = rankings.get(template_id)
            if not isinstance(ranking, list) or len(ranking) != 60:
                raise ChronologicalWalkForwardError("A fixed catalogue ranking is missing or incomplete.")
            scores = [item["score"] for item in ranking]
            selected = {item["number"] for item in ranking[:6]}
            hit_count = len(selected.intersection(target["numbers"]))

            # Main walk-forward applies the existing training-only variation screen at each date.
            if len(set(scores)) >= 2 and max(scores) > min(scores):
                summary = scores_by_template.setdefault(template_id, {
                    "template_id": template_id,
                    "family": candidate["family"],
                    "specification_sha256": candidate["specification_sha256"],
                    "records": [],
                })
                summary["records"].append({
                    "test_date": target["date"],
                    "hit_count": hit_count,
                })
                tested_candidate_count += 1

            # Blocked CV keeps this fold's candidate set fixed after the pre-fold screen.
            if template_id in fold_eligible:
                cv_scores_by_template[template_id][fold_index].append({
                    "test_date": target["date"],
                    "hit_count": hit_count,
                })

        test_schedule.append({
            "test_date": target["date"],
            "training_draw_count": len(training),
            "training_start_date": training[0]["date"],
            "training_end_date": training[-1]["date"],
            "candidate_count": tested_candidate_count,
            "cv_fold": fold_index + 1,
        })

    candidate_reports = []
    included_templates = set(scores_by_template)
    included_templates.update(
        template_id
        for template_id, fold_values in cv_scores_by_template.items()
        if any(fold_values)
    )
    for template_id in sorted(included_templates):
        historical = scores_by_template.get(template_id)
        records = historical["records"] if historical else []
        candidate_folds = []
        for fold_index, (begin, end) in enumerate(fold_boundaries):
            fold_records = cv_scores_by_template[template_id][fold_index]
            candidate_folds.append({
                "fold": fold_index + 1,
                "candidate_screened_on_fold_training_prefix": (
                    template_id in fold_eligible_templates[fold_index]
                ),
                "validation_start_date": test_dates[begin],
                "validation_end_date": test_dates[end - 1],
                **_score_summary(fold_records),
            })
        candidate_reports.append({
            "template_id": template_id,
            "family": template_by_id[template_id]["family"],
            "specification_sha256": template_by_id[template_id]["specification_sha256"],
            "uniform_random_expected_hits_out_of_6": 0.6,
            **_score_summary(records),
            "time_ordered_cross_validation": candidate_folds,
            "predictive_claim": False,
            "candidate_promoted": False,
        })

    # The active target's discovery pass uses every pre-target draw. No active
    # target row or number is made available to this final discovery step.
    active_rankings = _training_rankings(checked)
    active_candidates = []
    for candidate in catalogue:
        values = [item["score"] for item in active_rankings[candidate["template_id"]]]
        distinct_score_values = len(set(values))
        score_range = max(values) - min(values)
        if distinct_score_values < 2 or score_range <= 0:
            continue
        active_candidates.append({
            "template_id": candidate["template_id"],
            "family": candidate["family"],
            "specification_sha256": candidate["specification_sha256"],
            "training_draw_count": len(checked),
            "distinct_score_values": distinct_score_values,
            "score_range": score_range,
            "validation_data_used": False,
            "target_data_used": False,
        })

    active_target_discovery = {
        "status": "COMPLETED_EXPLORATORY_ONLY",
        "training_draw_count": len(checked),
        "training_start_date": checked[0]["date"],
        "training_end_date": checked[-1]["date"],
        "candidate_count": len(active_candidates),
        "candidates": active_candidates,
        "candidate_selection": "NONE",
        "automatic_candidate_selection": False,
        "target_numbers_used": False,
        "target_or_future_rows_used": False,
    }

    baseline_walk_forward = baseline_engine._forward_walk_forward(
        checked, MIN_TRAIN_DRAWS, 60
    )
    baseline_cross_validation = baseline_engine._blocked_time_cv(
        checked, MIN_TRAIN_DRAWS, fold_count, 60
    )
    if (
        baseline_walk_forward.get("evaluated_draws") != len(test_schedule)
        or baseline_cross_validation.get("evaluated_draws") != len(test_schedule)
        or baseline_walk_forward.get("first_test_date") != test_schedule[0]["test_date"]
        or baseline_walk_forward.get("last_test_date") != test_schedule[-1]["test_date"]
    ):
        raise ChronologicalWalkForwardError(
            "Baseline evaluation does not cover the exact same chronological test dates."
        )

    return {
        "schema_version": 1,
        "runner_version": VERSION,
        "status": "COMPLETED_FULL_HISTORY_CHRONOLOGICAL_WALK_FORWARD",
        "active_target_date": target_date,
        "pre_target_history_records": len(checked),
        "history_start_date": checked[0]["date"],
        "history_end_date": checked[-1]["date"],
        "initial_training_draws": MIN_TRAIN_DRAWS,
        "evaluated_historical_draws": len(test_schedule),
        "first_test_date": test_schedule[0]["test_date"],
        "last_test_date": test_schedule[-1]["test_date"],
        "all_pre_target_dates_accounted_for": (
            len(test_schedule) + MIN_TRAIN_DRAWS == len(checked)
        ),
        "test_schedule": test_schedule,
        "candidate_count": len(candidate_reports),
        "candidate_summaries": candidate_reports,
        "active_target_discovery": active_target_discovery,
        "baseline_walk_forward": baseline_walk_forward,
        "baseline_time_ordered_cross_validation": baseline_cross_validation,
        "candidate_selection": "NONE",
        "automatic_candidate_selection": False,
        "method_registry_modified": False,
        "current_target_excluded_from_scoring": True,
        "current_target_numbers_used_for_scoring": False,
        "current_target_numbers_exposed": False,
        "target_or_future_rows_used": False,
        "time_ordered_cross_validation": {
            "protocol": (
                "blocked chronological CV; candidate membership is screened on each fold's earlier "
                "training prefix and frozen within that fold; rankings update only with earlier observed draws"
            ),
            "folds": fold_reports,
            "evaluated_draw_count": len(test_schedule),
            "independent_confirmation": False,
            "interpretation": (
                "Each CV fold freezes candidate eligibility using only its pre-fold training prefix. "
                "Within a fold, rankings may use earlier observed validation draws for later test dates. "
                "The same archive supports the walk-forward and CV reports; these are not independent confirmation."
            ),
        },
        "interpretation": (
            "Each historical draw after the initial training window was tested once using the full "
            "chronological prefix strictly before it. After testing, that draw is available to later "
            "training prefixes. A separate final discovery pass uses every pre-target draw for the active "
            "target. The first 40 draws form the initial training window. The active target was excluded "
            "entirely. Results are exploratory historical evidence, not proof of a predictive mechanism."
        ),
    }

def run_archive(archive_path: str | Path, report_path: str | Path, *, folds: int = DEFAULT_FOLDS) -> dict[str, Any]:
    """Load the canonical archive, isolate the latest target, and write the safe summary."""
    archive = sealed.load_archive(archive_path)
    rows = archive["rows"]
    target_date = archive["last_date"]
    if not rows or rows[-1]["date"] != target_date:
        raise ChronologicalWalkForwardError("Canonical archive target does not match its final row.")
    pre_target = [row for row in rows if row["date"] < target_date]
    if len(pre_target) != len(rows) - 1:
        raise ChronologicalWalkForwardError("Target isolation did not exclude exactly the latest row.")
    result = evaluate_full_history(
        pre_target, active_target_date=target_date, folds=folds
    )
    result["archive_sha256"] = archive["archive_sha256"]
    result["archive_record_count"] = archive["record_count"]
    path = Path(report_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    temporary = path.with_name(path.name + ".tmp")
    try:
        temporary.write_text(raw, encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=Path("super_loto_archive.json"))
    parser.add_argument("--report", type=Path, default=Path("general_chronological_walkforward_report.json"))
    parser.add_argument("--github-output")
    parser.add_argument("--folds", type=int, default=DEFAULT_FOLDS)
    args = parser.parse_args(argv)
    try:
        result = run_archive(args.archive, args.report, folds=args.folds)
        if args.github_output:
            with Path(args.github_output).open("a", encoding="utf-8") as handle:
                for key, value in {
                    "chronological_status": result["status"],
                    "chronological_test_draws": result["evaluated_historical_draws"],
                    "chronological_candidate_count": result["candidate_count"],
                }.items():
                    handle.write(f"{key}={value}\n")
        print(json.dumps({
            "status": result["status"],
            "active_target_date": result["active_target_date"],
            "pre_target_history_records": result["pre_target_history_records"],
            "evaluated_historical_draws": result["evaluated_historical_draws"],
            "candidate_count": result["candidate_count"],
            "current_target_numbers_exposed": result["current_target_numbers_exposed"],
        }, ensure_ascii=False, sort_keys=True))
        return 0
    except Exception as exc:
        print("CHRONOLOGICAL WALK-FORWARD FAILED: " + type(exc).__name__ + ": " + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
