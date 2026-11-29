#!/usr/bin/env python3
"""Gate full-history walk-forward on a newly appended, validated archive draw.

The previous canonical archive is captured before refresh. A run is allowed
only when the refreshed archive preserves every previous date/number row and
adds one or more later draws. This keeps old targets from being replayed merely
because a scheduled workflow ran again.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

import general_sealed_evaluation as sealed
import general_chronological_walkforward as walkforward


class ChronologicalTriggerError(RuntimeError):
    """Raised when a new-draw trigger or report cannot be proven safe."""


def _draw_identity(row: dict[str, Any]) -> tuple[str, tuple[int, ...]]:
    return row["date"], tuple(row["numbers"])


def detect_new_verified_draw(
    previous_archive_path: str | Path,
    current_archive_path: str | Path,
) -> dict[str, Any]:
    """Detect an append-only, Data-Guard-validated increase in canonical draws."""
    try:
        previous = sealed.load_archive(previous_archive_path)
        current = sealed.load_archive(current_archive_path)
    except Exception as exc:
        raise ChronologicalTriggerError(
            "Previous or refreshed canonical archive failed validation: "
            + type(exc).__name__
        ) from None

    previous_rows = previous["rows"]
    current_rows = current["rows"]
    if not previous_rows:
        raise ChronologicalTriggerError(
            "A non-empty previous canonical archive is required to establish the trigger watermark."
        )
    if len(current_rows) < len(previous_rows):
        raise ChronologicalTriggerError(
            "The refreshed archive is shorter than the previous canonical archive."
        )

    previous_prefix = [_draw_identity(row) for row in previous_rows]
    current_prefix = [_draw_identity(row) for row in current_rows[:len(previous_rows)]]
    if current_prefix != previous_prefix:
        raise ChronologicalTriggerError(
            "The refreshed archive changed or reordered an existing draw; chronological analysis is blocked."
        )

    added_rows = current_rows[len(previous_rows):]
    if not added_rows:
        if current["last_date"] != previous["last_date"]:
            raise ChronologicalTriggerError(
                "Archive date metadata changed without an appended canonical draw."
            )
        return {
            "new_verified_draw": False,
            "reason_code": "NO_NEW_DRAW",
            "previous_target_date": previous["last_date"],
            "target_date": current["last_date"],
            "archive_sha256": current["archive_sha256"],
            "archive_record_count": current["record_count"],
            "added_draw_count": 0,
        }

    if added_rows[0]["date"] <= previous["last_date"]:
        raise ChronologicalTriggerError(
            "New archive rows are not strictly later than the previous verified target."
        )
    if current["last_date"] <= previous["last_date"]:
        raise ChronologicalTriggerError(
            "The refreshed archive did not advance its latest draw date."
        )

    return {
        "new_verified_draw": True,
        "reason_code": "APPEND_ONLY_VERIFIED_DRAW",
        "previous_target_date": previous["last_date"],
        "target_date": current["last_date"],
        "archive_sha256": current["archive_sha256"],
        "archive_record_count": current["record_count"],
        "added_draw_count": len(added_rows),
    }


def _contains_forbidden_number_fields(value: Any) -> bool:
    if isinstance(value, dict):
        if any(key in {"numbers", "target_numbers", "predicted_numbers"} for key in value):
            return True
        return any(_contains_forbidden_number_fields(item) for item in value.values())
    if isinstance(value, list):
        return any(_contains_forbidden_number_fields(item) for item in value)
    return False


def verify_walkforward_report(
    report_path: str | Path,
    *,
    expected_target_date: str,
    expected_archive_sha256: str,
    expected_archive_record_count: int,
) -> dict[str, Any]:
    """Bind the report to the exact refreshed archive and recheck target isolation."""
    try:
        report = json.loads(Path(report_path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise ChronologicalTriggerError(
            "Chronological walk-forward report could not be read as valid JSON."
        ) from None
    if not isinstance(report, dict):
        raise ChronologicalTriggerError("Chronological walk-forward report root is invalid.")

    if not re.fullmatch(r"[0-9a-f]{64}", expected_archive_sha256):
        raise ChronologicalTriggerError("Expected archive SHA-256 is invalid.")
    if type(expected_archive_record_count) is not int or expected_archive_record_count < 1:
        raise ChronologicalTriggerError("Expected archive record count is invalid.")

    required_exact = {
        "status": "COMPLETED_FULL_HISTORY_CHRONOLOGICAL_WALK_FORWARD",
        "active_target_date": expected_target_date,
        "archive_sha256": expected_archive_sha256,
        "archive_record_count": expected_archive_record_count,
        "pre_target_history_records": expected_archive_record_count - 1,
        "all_pre_target_dates_accounted_for": True,
        "candidate_selection": "NONE",
        "automatic_candidate_selection": False,
        "current_target_excluded_from_scoring": True,
        "current_target_numbers_used_for_scoring": False,
        "current_target_numbers_exposed": False,
        "target_or_future_rows_used": False,
    }
    for field, expected in required_exact.items():
        if report.get(field) != expected:
            raise ChronologicalTriggerError(
                "Walk-forward report failed its archive-binding or isolation check: " + field
            )

    if _contains_forbidden_number_fields(report):
        raise ChronologicalTriggerError(
            "Walk-forward report contains a raw target or predicted number field."
        )

    pre_target_count = expected_archive_record_count - 1
    expected_test_count = pre_target_count - walkforward.MIN_TRAIN_DRAWS
    schedule = report.get("test_schedule")
    if (
        expected_test_count < 1
        or not isinstance(schedule, list)
        or len(schedule) != expected_test_count
        or report.get("evaluated_historical_draws") != expected_test_count
    ):
        raise ChronologicalTriggerError(
            "Walk-forward report does not account for the complete eligible historical test schedule."
        )

    schedule_dates = []
    for offset, item in enumerate(schedule):
        if not isinstance(item, dict):
            raise ChronologicalTriggerError("Walk-forward test schedule contains an invalid row.")
        test_date = item.get("test_date")
        training_end = item.get("training_end_date")
        if (
            not isinstance(test_date, str)
            or not isinstance(training_end, str)
            or training_end >= test_date
            or item.get("training_draw_count") != walkforward.MIN_TRAIN_DRAWS + offset
        ):
            raise ChronologicalTriggerError(
                "Walk-forward schedule does not preserve strict expanding-prefix chronology."
            )
        schedule_dates.append(test_date)
    if (
        schedule_dates != sorted(schedule_dates)
        or len(set(schedule_dates)) != len(schedule_dates)
        or schedule_dates[-1] >= expected_target_date
        or report.get("first_test_date") != schedule_dates[0]
        or report.get("last_test_date") != schedule_dates[-1]
    ):
        raise ChronologicalTriggerError(
            "Walk-forward test dates are not uniquely chronological and strictly pre-target."
        )

    active_discovery = report.get("active_target_discovery")
    if (
        not isinstance(active_discovery, dict)
        or active_discovery.get("training_draw_count") != pre_target_count
        or active_discovery.get("target_numbers_used") is not False
        or active_discovery.get("target_or_future_rows_used") is not False
        or active_discovery.get("candidate_selection") != "NONE"
        or active_discovery.get("automatic_candidate_selection") is not False
    ):
        raise ChronologicalTriggerError(
            "Final active-target discovery did not use the exact complete pre-target history safely."
        )

    cv = report.get("time_ordered_cross_validation")
    folds = cv.get("folds") if isinstance(cv, dict) else None
    if (
        not isinstance(folds, list)
        or len(folds) < 2
        or cv.get("evaluated_draw_count") != expected_test_count
        or sum(
            item.get("validation_draw_count", 0)
            for item in folds if isinstance(item, dict)
        ) != expected_test_count
        or cv.get("independent_confirmation") is not False
    ):
        raise ChronologicalTriggerError(
            "Walk-forward report does not contain complete, correctly labelled chronological CV."
        )

    for key in ("baseline_walk_forward", "baseline_time_ordered_cross_validation"):
        baseline = report.get(key)
        if not isinstance(baseline, dict) or baseline.get("evaluated_draws") != expected_test_count:
            raise ChronologicalTriggerError(
                "Walk-forward report baseline does not cover the exact historical test schedule."
            )

    return {
        "status": report["status"],
        "active_target_date": report["active_target_date"],
        "pre_target_history_records": pre_target_count,
        "evaluated_historical_draws": expected_test_count,
        "candidate_count": report.get("candidate_count"),
        "target_numbers_exposed": False,
        "target_or_future_rows_used": False,
    }


def _append_outputs(path: str | None, values: dict[str, Any]) -> None:
    if not path:
        return
    with Path(path).open("a", encoding="utf-8") as handle:
        for key, value in values.items():
            handle.write(f"{key}={str(value).lower() if isinstance(value, bool) else value}\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    detect = subparsers.add_parser("detect")
    detect.add_argument("--previous-archive", type=Path, required=True)
    detect.add_argument("--current-archive", type=Path, required=True)
    detect.add_argument("--github-output")

    verify = subparsers.add_parser("verify-report")
    verify.add_argument("--report", type=Path, required=True)
    verify.add_argument("--expected-target-date", required=True)
    verify.add_argument("--expected-archive-sha256", required=True)
    verify.add_argument("--expected-archive-record-count", type=int, required=True)
    verify.add_argument("--github-output")

    args = parser.parse_args(argv)
    try:
        if args.command == "detect":
            result = detect_new_verified_draw(
                args.previous_archive, args.current_archive
            )
            outputs = {
                "new_verified_draw": result["new_verified_draw"],
                "chronological_trigger_reason": result["reason_code"],
                "chronological_target_date": result["target_date"],
                "chronological_archive_sha256": result["archive_sha256"],
                "chronological_archive_record_count": result["archive_record_count"],
                "chronological_added_draw_count": result["added_draw_count"],
            }
        else:
            result = verify_walkforward_report(
                args.report,
                expected_target_date=args.expected_target_date,
                expected_archive_sha256=args.expected_archive_sha256,
                expected_archive_record_count=args.expected_archive_record_count,
            )
            outputs = {
                "chronological_report_verified": True,
                "chronological_target_date": result["active_target_date"],
                "chronological_test_draws": result["evaluated_historical_draws"],
                "chronological_candidate_count": result["candidate_count"],
            }
        _append_outputs(args.github_output, outputs)
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return 0
    except Exception as exc:
        print(
            "CHRONOLOGICAL TRIGGER FAILED: "
            + type(exc).__name__ + ": " + str(exc),
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
