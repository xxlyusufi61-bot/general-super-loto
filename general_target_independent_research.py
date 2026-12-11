#!/usr/bin/env python3
"""Target-independent, append-only symbolic formula exploration.

Formula generation is driven only by a deterministic catalogue cursor. The
archive is opened only by the evaluation phase; no draw row or target value is
passed to candidate generation. Historical scores are exploratory walk-forward
feedback, never fresh sealed validation or proof of future predictive success.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import general_hypothesis_execution as engine
import general_sealed_evaluation as sealed

VERSION = "0.5.0"
CATALOGUE_VERSION = 5
SCHEMA_VERSION = 1
BATCH_SIZE = 16
MAX_BATCH_SIZE = 64
MIN_TRAIN_DRAWS = 40
MAX_WALK_FORWARD_DRAWS = 30
# Preserve every index from the original finite v4 grid as an immutable prefix.
# The generator continues beyond this boundary into the remaining integer pairs.
LEGACY_PARAMETER_SCALE = 100_000_000_000_000
LEGACY_PARAMETER_MAX_VALUE = 100_000.0
LEGACY_CANDIDATE_PREFIX_COUNT = (
    LEGACY_PARAMETER_SCALE * LEGACY_PARAMETER_SCALE * 3
)
CATALOGUE_PER_PARAMETER_PAIR = 3
FAMILIES = (
    "distance_kernel",
    "recency_distance_kernel",
    "age_additive_distance_kernel",
)
SHA_RE = __import__("re").compile(r"^[0-9a-f]{64}$")


class TargetIndependentResearchError(RuntimeError):
    """Raised when target-independent discovery or state validation is unsafe."""


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def _sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _var(name: str) -> dict[str, Any]:
    return {"op": "var", "name": name}


def _const(value: int | float | str) -> dict[str, Any]:
    return {"op": "const", "value": value}


def _binary(op: str, left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    return {"op": op, "left": left, "right": right}


def _abs_difference(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    return {"op": "abs", "arg": _binary("sub", left, right)}


def _number_sum(expression: dict[str, Any]) -> dict[str, Any]:
    return {
        "op": "aggregate_history_numbers",
        "aggregate": "sum",
        "expression": expression,
    }


def _kernel_expression(family: str, parameter: int | float | str, distance_weight: int | float | str):
    value = _var("value")
    candidate = _var("candidate")
    age = _var("draw_age")
    distance = _abs_difference(value, candidate)
    weighted_distance = _binary("mul", distance, _const(distance_weight))
    weighted_age = _binary("mul", age, _const(distance_weight))
    if family == "distance_kernel":
        denominator = _binary("add", weighted_distance, _const(parameter))
    elif family == "recency_distance_kernel":
        denominator = _binary(
            "mul",
            _binary("add", distance, _const(1)),
            _binary("add", weighted_age, _const(parameter)),
        )
    elif family == "age_additive_distance_kernel":
        denominator = _binary(
            "add",
            _binary("add", distance, weighted_age),
            _const(parameter),
        )
    else:
        raise TargetIndependentResearchError("Unknown symbolic formula family.")
    # The three non-modular formula branches remain within DSL depth/node/literal limits.
    return _number_sum(_binary("div", _const(1), denominator))


def _integer_text(value: int) -> str:
    """Render a non-negative integer without Python's fixed decimal-string digit guard."""
    if type(value) is not int or value < 0:
        raise TargetIndependentResearchError("A symbolic catalogue coordinate must be a non-negative integer.")
    if value == 0:
        return "0"
    chunks = []
    while value:
        value, remainder = divmod(value, 1_000_000_000)
        chunks.append(remainder)
    return str(chunks[-1]) + "".join(f"{part:09d}" for part in reversed(chunks[:-1]))


def _unpair_catalogue_coordinate(pair_index: int) -> tuple[int, int]:
    """Invert Cantor pairing to enumerate every non-negative parameter pair."""
    if type(pair_index) is not int or pair_index < 0:
        raise TargetIndependentResearchError("A symbolic catalogue pair index must be non-negative.")
    diagonal = (math.isqrt(8 * pair_index + 1) - 1) // 2
    diagonal_start = diagonal * (diagonal + 1) // 2
    second = pair_index - diagonal_start
    first = diagonal - second
    return first, second


def _legacy_parameter_value(index: int) -> float:
    """Reproduce the exact v4 finite-grid value for old immutable candidate IDs."""
    if type(index) is not int or not 0 <= index < LEGACY_PARAMETER_SCALE:
        raise TargetIndependentResearchError("A legacy parameter coordinate is outside its preserved range.")
    return 1.0 + index * (
        (LEGACY_PARAMETER_MAX_VALUE - 1.0) / (LEGACY_PARAMETER_SCALE - 1)
    )


def _parameter_value(index: int) -> str:
    """Map every non-negative extension coordinate to a canonical integer literal."""
    if type(index) is not int or index < 0:
        raise TargetIndependentResearchError("A symbolic parameter coordinate must be non-negative.")
    return _integer_text(index + 1)


def candidate_at(index: int) -> dict[str, Any]:
    """Build an open-ended candidate while preserving the immutable original v4 index prefix."""
    if type(index) is not int or index < 0:
        raise TargetIndependentResearchError("Candidate catalogue index must be a non-negative integer.")
    if index < LEGACY_CANDIDATE_PREFIX_COUNT:
        pair_index, within_pair = divmod(index, CATALOGUE_PER_PARAMETER_PAIR)
        scale_index, weight_index = divmod(pair_index, LEGACY_PARAMETER_SCALE)
        parameter = _legacy_parameter_value(scale_index)
        distance_weight = _legacy_parameter_value(weight_index)
        candidate_id = "TIR-" + str(index + 1).zfill(16)
    else:
        extension_index = index - LEGACY_CANDIDATE_PREFIX_COUNT
        pair_index, within_pair = divmod(extension_index, CATALOGUE_PER_PARAMETER_PAIR)
        # Enumerate both infinite strips outside the legacy finite square. This
        # retains every old definition and eventually visits every new pair.
        strip_index, strip_side = divmod(pair_index, 2)
        if strip_side == 0:
            x_extra, weight_index = _unpair_catalogue_coordinate(strip_index)
            scale_index = LEGACY_PARAMETER_SCALE + x_extra
        else:
            scale_index = strip_index % LEGACY_PARAMETER_SCALE
            weight_index = LEGACY_PARAMETER_SCALE + (
                strip_index // LEGACY_PARAMETER_SCALE
            )
        parameter = _parameter_value(scale_index)
        distance_weight = _parameter_value(weight_index)
        candidate_id = "TIR-" + _integer_text(index + 1)
    family = FAMILIES[within_pair]
    spec = {
        "schema_version": 1,
        "score_expression": _kernel_expression(family, parameter, distance_weight),
    }
    checked = engine.validate_execution_spec(spec, allow_arbitrary_precision=True)
    return {
        "candidate_id": candidate_id,
        "catalogue_index": index,
        "family": family,
        "parameters": {
            "scale": parameter,
            ("distance_weight" if family == "distance_kernel" else "age_weight"): distance_weight,
        },
        "execution_spec": checked,
        "specification_sha256": _sha(_canonical(checked)),
    }

def empty_memory() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "runner_version": VERSION,
        "next_candidate_index": 0,
        "total_candidates_tested": 0,
        "total_batches": 0,
        "family_test_counts": {family: 0 for family in FAMILIES},
        "promising_candidates": [],
        "last_batch": None,
    }


def _validate_candidate_record(record: Any) -> dict[str, Any]:
    required = {
        "candidate_id", "catalogue_index", "family", "parameters",
        "execution_spec", "specification_sha256", "synthetic_tests",
        "walk_forward", "time_ordered_cross_validation",
        "discovery_target_date", "discovery_archive_sha256",
        "discovery_window_start_date", "discovery_window_end_date",
        "discovery_window_draw_count", "discovered_at_utc",
    }
    if not isinstance(record, dict) or set(record) != required:
        raise TargetIndependentResearchError("Stored target-independent candidate schema is invalid.")
    index = record["catalogue_index"]
    if type(index) is not int or index < 0:
        raise TargetIndependentResearchError("Stored candidate index is invalid.")
    expected = candidate_at(index)
    for key in ("candidate_id", "family", "parameters", "execution_spec", "specification_sha256"):
        if record[key] != expected[key]:
            raise TargetIndependentResearchError("Stored candidate does not match its deterministic catalogue definition.")
    try:
        discovery_target = date.fromisoformat(record["discovery_target_date"])
        window_start = date.fromisoformat(record["discovery_window_start_date"])
        window_end = date.fromisoformat(record["discovery_window_end_date"])
    except (TypeError, ValueError):
        raise TargetIndependentResearchError("Stored candidate discovery chronology is invalid.") from None
    if (
        discovery_target.isoformat() != record["discovery_target_date"]
        or window_start.isoformat() != record["discovery_window_start_date"]
        or window_end.isoformat() != record["discovery_window_end_date"]
        or window_start != engine.RESEARCH_SCOPE_START
        or window_start > window_end
        or window_end >= discovery_target
        or not isinstance(record["discovery_archive_sha256"], str)
        or not SHA_RE.fullmatch(record["discovery_archive_sha256"])
        or type(record["discovery_window_draw_count"]) is not int
        or record["discovery_window_draw_count"] < MIN_TRAIN_DRAWS + 5
    ):
        raise TargetIndependentResearchError("Stored candidate discovery provenance is inconsistent.")
    try:
        discovered_at = datetime.fromisoformat(record["discovered_at_utc"].replace("Z", "+00:00"))
    except (TypeError, ValueError, AttributeError):
        raise TargetIndependentResearchError("Stored candidate discovery timestamp is invalid.") from None
    if (
        discovered_at.tzinfo is None
        or discovered_at.utcoffset() is None
        or discovered_at.utcoffset().total_seconds() != 0
        or discovered_at.date() < discovery_target
    ):
        raise TargetIndependentResearchError(
            "Stored candidate discovery timestamp must be UTC and not predate its isolated target."
        )
    synthetic = record["synthetic_tests"]
    if (
        not isinstance(synthetic, dict)
        or set(synthetic) != {"status", "synthetic_cases", "ranked_values_checked"}
        or synthetic.get("status") != "PASS"
        or type(synthetic.get("synthetic_cases")) is not int
        or synthetic["synthetic_cases"] < 1
        or type(synthetic.get("ranked_values_checked")) is not int
        or synthetic["ranked_values_checked"] < 1
    ):
        raise TargetIndependentResearchError("Stored synthetic-test receipt is invalid.")
    metrics = record["walk_forward"]
    metric_keys = {
        "validation_draw_count", "mean_hits_out_of_6",
        "standard_error_of_mean_hits", "uniform_random_expected_hits_out_of_6",
        "zero_hit_count", "six_hit_count", "predictive_evidence",
        "independent_confirmation",
    }
    if not isinstance(metrics, dict) or set(metrics) != metric_keys:
        raise TargetIndependentResearchError("Stored walk-forward metric schema is invalid.")
    n = metrics["validation_draw_count"]
    expected_validation_count = min(
        MAX_WALK_FORWARD_DRAWS,
        record["discovery_window_draw_count"] - MIN_TRAIN_DRAWS,
    )
    if type(n) is not int or n != expected_validation_count:
        raise TargetIndependentResearchError(
            "Stored walk-forward draw count does not match its exact discovery window."
        )
    for field in ("mean_hits_out_of_6", "standard_error_of_mean_hits", "uniform_random_expected_hits_out_of_6"):
        value = metrics[field]
        if type(value) not in {int, float} or not math.isfinite(float(value)):
            raise TargetIndependentResearchError("Stored walk-forward metric is not finite.")
    if (
        not 0 <= float(metrics["mean_hits_out_of_6"]) <= 6
        or float(metrics["standard_error_of_mean_hits"]) < 0
        or abs(float(metrics["uniform_random_expected_hits_out_of_6"]) - 0.6) > 1e-9
        or type(metrics["zero_hit_count"]) is not int
        or not 0 <= metrics["zero_hit_count"] <= n
        or type(metrics["six_hit_count"]) is not int
        or not 0 <= metrics["six_hit_count"] <= n
        or metrics["predictive_evidence"] is not False
        or metrics["independent_confirmation"] is not False
    ):
        raise TargetIndependentResearchError("Stored walk-forward metrics or safety flags are invalid.")
    cv = record["time_ordered_cross_validation"]
    cv_keys = {
        "fold_count", "validation_draw_count", "mean_hits_out_of_6",
        "uniform_random_expected_hits_out_of_6", "predictive_evidence",
        "independent_confirmation",
    }
    if not isinstance(cv, dict) or set(cv) != cv_keys:
        raise TargetIndependentResearchError("Stored time-ordered CV schema is invalid.")
    if (
        type(cv["fold_count"]) is not int or cv["fold_count"] != 5
        or type(cv["validation_draw_count"]) is not int
        or cv["validation_draw_count"] != n
        or type(cv["mean_hits_out_of_6"]) not in {int, float}
        or not math.isfinite(float(cv["mean_hits_out_of_6"]))
        or not 0 <= float(cv["mean_hits_out_of_6"]) <= 6
        or type(cv["uniform_random_expected_hits_out_of_6"]) not in {int, float}
        or abs(float(cv["uniform_random_expected_hits_out_of_6"]) - 0.6) > 1e-9
        or cv["predictive_evidence"] is not False
        or cv["independent_confirmation"] is not False
    ):
        raise TargetIndependentResearchError("Stored time-ordered CV metrics or safety flags are invalid.")
    return record


def validate_memory_document(payload: Any) -> dict[str, Any]:
    required = {
        "schema_version", "runner_version", "next_candidate_index",
        "total_candidates_tested", "total_batches", "family_test_counts",
        "promising_candidates", "last_batch",
    }
    if not isinstance(payload, dict) or set(payload) != required:
        raise TargetIndependentResearchError("Target-independent memory root schema is invalid.")
    if (
        payload.get("schema_version") != SCHEMA_VERSION
        or payload.get("runner_version") not in {"0.4.0", VERSION}
    ):
        raise TargetIndependentResearchError("Target-independent memory version is unsupported.")
    cursor = payload.get("next_candidate_index")
    total = payload.get("total_candidates_tested")
    batches = payload.get("total_batches")
    if (
        type(cursor) is not int or cursor < 0
        or type(total) is not int or total != cursor
        or type(batches) is not int or batches < 0
    ):
        raise TargetIndependentResearchError("Target-independent catalogue cursor/counters are inconsistent.")
    counts = payload.get("family_test_counts")
    if not isinstance(counts, dict) or set(counts) != set(FAMILIES):
        raise TargetIndependentResearchError("Target-independent family counters are invalid.")
    if any(type(counts[name]) is not int or counts[name] < 0 for name in FAMILIES):
        raise TargetIndependentResearchError("Target-independent family counters must be non-negative integers.")
    expected_total_family_counts = {
        family: cursor // len(FAMILIES)
        + (1 if family_index < cursor % len(FAMILIES) else 0)
        for family_index, family in enumerate(FAMILIES)
    }
    if counts != expected_total_family_counts:
        raise TargetIndependentResearchError(
            "Target-independent family counters do not match the deterministic catalogue cursor."
        )
    promising = payload.get("promising_candidates")
    if not isinstance(promising, list):
        raise TargetIndependentResearchError("Target-independent promising candidate list is invalid.")
    indices = []
    for item in promising:
        _validate_candidate_record(item)
        indices.append(item["catalogue_index"])
    if indices != sorted(set(indices)) or any(index >= cursor for index in indices):
        raise TargetIndependentResearchError("Promising candidate catalogue indices are not append-only.")
    last = payload.get("last_batch")
    if last is not None:
        last_keys = {
            "start_index", "end_index", "candidate_count", "archive_sha256",
            "discovery_archive_sha256", "discovery_window_draw_count",
            "family_test_counts", "history_start_date", "history_end_date",
            "test_start_date", "test_end_date", "isolated_target_date",
            "test_draw_count", "mean_hits_out_of_6", "random_baseline",
            "created_at_utc", "candidate_generation_used_archive_values",
            "active_target_excluded_from_scoring", "active_target_numbers_used_for_scoring",
            "candidate_selection", "predictive_evidence",
        }
        if not isinstance(last, dict) or set(last) != last_keys:
            raise TargetIndependentResearchError("Target-independent last-batch receipt is invalid.")
        expected_batch_family_counts = {
            family: sum(
                FAMILIES[index % len(FAMILIES)] == family
                for index in range(last["start_index"], last["end_index"])
            )
            for family in FAMILIES
        } if (
            type(last.get("start_index")) is int
            and type(last.get("end_index")) is int
            and type(last.get("candidate_count")) is int
            and 1 <= last["end_index"] - last["start_index"] <= MAX_BATCH_SIZE
            and last["candidate_count"] == last["end_index"] - last["start_index"]
        ) else None
        if (
            type(last["start_index"]) is not int or type(last["end_index"]) is not int
            or type(last["candidate_count"]) is not int
            or expected_batch_family_counts is None
            or last["start_index"] < 0 or last["end_index"] <= last["start_index"]
            or last["candidate_count"] > MAX_BATCH_SIZE
            or last["end_index"] != cursor
            or last["candidate_count"] != last["end_index"] - last["start_index"]
            or not isinstance(last["archive_sha256"], str) or not SHA_RE.fullmatch(last["archive_sha256"])
            or not isinstance(last["discovery_archive_sha256"], str)
            or not SHA_RE.fullmatch(last["discovery_archive_sha256"])
            or type(last["discovery_window_draw_count"]) is not int
            or last["discovery_window_draw_count"] < MIN_TRAIN_DRAWS + 5
            or last["history_start_date"] != engine.RESEARCH_SCOPE_START.isoformat()
            or last["test_draw_count"] != min(
                MAX_WALK_FORWARD_DRAWS,
                last["discovery_window_draw_count"] - MIN_TRAIN_DRAWS,
            )
            or not isinstance(last["family_test_counts"], dict)
            or set(last["family_test_counts"]) != set(FAMILIES)
            or any(
                type(last["family_test_counts"][family]) is not int
                or last["family_test_counts"][family] < 0
                for family in FAMILIES
            )
            or sum(last["family_test_counts"].values()) != last["candidate_count"]
            or last["family_test_counts"] != expected_batch_family_counts
            or type(last["test_draw_count"]) is not int or not 1 <= last["test_draw_count"] <= MAX_WALK_FORWARD_DRAWS
            or type(last["mean_hits_out_of_6"]) not in {int, float}
            or not math.isfinite(float(last["mean_hits_out_of_6"]))
            or type(last["random_baseline"]) not in {int, float}
            or abs(float(last["random_baseline"]) - 0.6) > 1e-9
            or last["candidate_generation_used_archive_values"] is not False
            or last["active_target_excluded_from_scoring"] is not True
            or last["active_target_numbers_used_for_scoring"] is not False
            or last["candidate_selection"] != "NONE"
            or last["predictive_evidence"] is not False
        ):
            raise TargetIndependentResearchError("Target-independent batch receipt failed its invariants.")
        for field in ("history_start_date", "history_end_date", "test_start_date", "test_end_date", "isolated_target_date"):
            try:
                day = date.fromisoformat(last[field])
            except (TypeError, ValueError):
                raise TargetIndependentResearchError("Target-independent batch date metadata is invalid.") from None
            if day.isoformat() != last[field]:
                raise TargetIndependentResearchError("Target-independent batch date metadata is not canonical.")
        if (
            last["history_start_date"] > last["history_end_date"]
            or last["test_start_date"] > last["test_end_date"]
            or last["test_end_date"] > last["history_end_date"]
            or last["history_end_date"] >= last["isolated_target_date"]
        ):
            raise TargetIndependentResearchError("Target-independent batch date ranges violate target isolation.")
        try:
            timestamp = datetime.fromisoformat(last["created_at_utc"].replace("Z", "+00:00"))
        except (TypeError, ValueError, AttributeError):
            raise TargetIndependentResearchError("Target-independent timestamp is invalid.") from None
        if (
            timestamp.tzinfo is None
            or timestamp.utcoffset() is None
            or timestamp.utcoffset().total_seconds() != 0
        ):
            raise TargetIndependentResearchError("Target-independent timestamp must be UTC.")
    elif cursor != 0 or total != 0 or batches != 0:
        raise TargetIndependentResearchError("A non-empty target-independent cursor requires a batch receipt.")
    return payload


def sufficient_pre_target_history(archive_path: str | Path) -> bool:
    """Confirm the newest target is isolated and enough strictly earlier rows exist."""
    archive = sealed.load_archive(archive_path)
    rows = engine._validate_rows(
        archive["rows"],
        pool_size=60,
        field="target_independent_archive_preflight",
        maximum=engine.MAX_INPUT_HISTORY_DRAWS,
    )
    if not rows or rows[-1]["date"] != archive["last_date"]:
        raise TargetIndependentResearchError("Canonical archive watermark does not match its newest row.")
    isolated = sealed.guard.isolate_target(rows, rows[-1]["date"])
    if (
        not isinstance(isolated, dict)
        or isolated.get("isolation_pass") is not True
        or isolated.get("target_present_in_archive") is not True
        or isolated.get("target_numbers_exposed") is not False
    ):
        raise TargetIndependentResearchError("Data Guard failed the target-independent preflight isolation.")
    pre_target = isolated.get("train")
    if not isinstance(pre_target, list):
        raise TargetIndependentResearchError("Data Guard did not return a pre-target training partition.")
    expected_dates = [row["date"] for row in rows if row["date"] < rows[-1]["date"]]
    if [row["date"] for row in pre_target] != expected_dates:
        raise TargetIndependentResearchError("Pre-target history does not match canonical archive chronology.")
    return len(pre_target) >= MIN_TRAIN_DRAWS + 5


def catalogue_available(payload: dict[str, Any]) -> bool:
    validate_memory_document(payload)
    return True


def _evaluate_candidate(
    rows: list[dict[str, Any]], spec: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    start = max(MIN_TRAIN_DRAWS, len(rows) - MAX_WALK_FORWARD_DRAWS)
    hits_per_draw = []
    for target_index in range(start, len(rows)):
        history = rows[max(0, target_index - engine.MAX_HISTORY_DRAWS):target_index]
        checked_history = engine._validate_rows(
            history,
            pool_size=60,
            field="target_independent_walk_forward_prefix",
            maximum=engine.MAX_HISTORY_DRAWS,
        )
        ranking = engine._rank_checked_history(
            checked_history,
            number_pool_size=60,
            spec=spec,
            direction="forward",
        )
        if not isinstance(ranking, list) or len(ranking) < 6:
            raise TargetIndependentResearchError(
                "A historical walk-forward ranking did not contain six candidates."
            )
        top_six = [
            item.get("number") if isinstance(item, dict) else None
            for item in ranking[:6]
        ]
        if (
            len(top_six) != 6
            or any(type(value) is not int or not 1 <= value <= 60 for value in top_six)
            or len(set(top_six)) != 6
        ):
            raise TargetIndependentResearchError(
                "A historical walk-forward ranking did not contain six unique 1..60 values."
            )
        predicted = set(top_six)
        actual = set(rows[target_index]["numbers"])
        hits_per_draw.append(len(predicted.intersection(actual)))
    if not hits_per_draw:
        raise TargetIndependentResearchError("No eligible chronological walk-forward dates exist.")
    count = len(hits_per_draw)
    mean = sum(hits_per_draw) / count
    if count > 1:
        sample_variance = sum((value - mean) ** 2 for value in hits_per_draw) / (count - 1)
        standard_error = math.sqrt(sample_variance / count)
    else:
        standard_error = 0.0
    training = rows[:start]
    validation = rows[start:]
    cutoff_date = (date.fromisoformat(rows[-1]["date"]) + timedelta(days=1)).isoformat()
    cross_validation = engine.evaluate_time_ordered_cv(
        training,
        validation,
        cutoff_date=cutoff_date,
        number_pool_size=60,
        execution_spec=spec,
        folds=5,
        min_train_draws=MIN_TRAIN_DRAWS,
        allow_arbitrary_precision=True,
    )
    if (
        cross_validation.get("status") != "EVALUATED"
        or cross_validation.get("folds") != 5
        or cross_validation.get("validation_draw_count") != len(hits_per_draw)
        or cross_validation.get("current_isolated_target_included") is not False
        or cross_validation.get("current_target_numbers_exposed") is not False
        or cross_validation.get("automatic_candidate_selection") is not False
        or cross_validation.get("method_registry_modified") is not False
    ):
        raise TargetIndependentResearchError("Time-ordered CV did not preserve its frozen evaluation contract.")
    return {
        "validation_draw_count": count,
        "mean_hits_out_of_6": round(mean, 8),
        "standard_error_of_mean_hits": round(standard_error, 8),
        "uniform_random_expected_hits_out_of_6": 0.6,
        "zero_hit_count": sum(value == 0 for value in hits_per_draw),
        "six_hit_count": sum(value == 6 for value in hits_per_draw),
        "predictive_evidence": False,
        "independent_confirmation": False,
    }, {
        "fold_count": cross_validation["folds"],
        "validation_draw_count": cross_validation["validation_draw_count"],
        "mean_hits_out_of_6": cross_validation["mean_hits_out_of_6"],
        "uniform_random_expected_hits_out_of_6": cross_validation["uniform_random_expected_hits_out_of_6"],
        "predictive_evidence": False,
        "independent_confirmation": False,
    }


def run_cycle(
    *,
    archive_path: str | Path,
    memory_path: str | Path,
    report_path: str | Path,
    batch_size: int = BATCH_SIZE,
) -> dict[str, Any]:
    if type(batch_size) is not int or not 1 <= batch_size <= MAX_BATCH_SIZE:
        raise TargetIndependentResearchError("Batch size is outside the safe bounded range.")
    archive = sealed.load_archive(archive_path)
    rows = engine._validate_rows(
        archive["rows"],
        pool_size=60,
        field="target_independent_archive",
        maximum=engine.MAX_INPUT_HISTORY_DRAWS,
    )
    if rows[0]["date"] != "2020-08-02":
        raise TargetIndependentResearchError("Target-independent archive must begin at the canonical research scope.")
    memory_module = __import__("general_research_memory")
    current_root = memory_module.load_memory(memory_path)
    current = validate_memory_document(current_root["target_independent_research"])
    if rows[-1]["date"] != archive["last_date"]:
        raise TargetIndependentResearchError("Canonical latest draw does not match the validated archive watermark.")
    isolated_target_date = rows[-1]["date"]
    isolation = sealed.guard.isolate_target(rows, isolated_target_date)
    if (
        not isinstance(isolation, dict)
        or isolation.get("isolation_pass") is not True
        or isolation.get("target_present_in_archive") is not True
        or isolation.get("target_date") != isolated_target_date
        or isolation.get("target_numbers_exposed") is not False
    ):
        raise TargetIndependentResearchError("Data Guard did not verify complete isolation of the newest target.")
    research_rows = isolation.get("train")
    expected_pre_target_dates = [
        row["date"] for row in rows if row["date"] < isolated_target_date
    ]
    if (
        not isinstance(research_rows, list)
        or [row["date"] for row in research_rows] != expected_pre_target_dates
        or any(row["date"] >= isolated_target_date for row in research_rows)
    ):
        raise TargetIndependentResearchError("Data Guard pre-target history does not exactly match canonical chronology.")
    # The isolated target values are never passed to candidate generation,
    # walk-forward scoring, or CV.
    if len(research_rows) < MIN_TRAIN_DRAWS + 5:
        result = {
            "schema_version": 1,
            "runner_version": VERSION,
            "status": "WAITING_FOR_CHRONOLOGICAL_HISTORY",
            "candidate_count": 0,
            "next_candidate_index": current["next_candidate_index"],
            "isolated_target_date": isolated_target_date,
            "active_target_excluded_from_scoring": True,
            "active_target_numbers_used_for_scoring": False,
            "active_target_numbers_exposed_to_candidate_generation": False,
            "target_values_exposed_to_candidate_generation": False,
            "candidate_selection": "NONE",
            "predictive_evidence": False,
        }
        Path(report_path).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return result
    start_index = current["next_candidate_index"]
    end_index = start_index + batch_size

    # Candidate generation receives only integer indices. The archive rows are
    # not passed to, or inspected by, the symbolic catalogue generator.
    batch = [candidate_at(index) for index in range(start_index, end_index)]
    # Bind the candidate's provenance digest only to the pre-target
    # discovery input. The full-archive digest includes the isolated target
    # numbers and must never be copied into a candidate sent to later model
    # context, even as a hash (which could be brute-forced from a known prefix).
    discovery_archive_sha256 = _sha(_canonical([
        {"date": row["date"], "numbers": row["numbers"]}
        for row in research_rows
    ]))
    results = []
    batch_created_at_utc = datetime.now(timezone.utc).isoformat()
    for candidate in batch:
        spec = candidate["execution_spec"]
        synthetic = engine.run_synthetic_contract_tests(
            spec,
            allow_arbitrary_precision=True,
        )
        if synthetic.get("status") != "PASS":
            raise TargetIndependentResearchError("A generated candidate failed its deterministic synthetic contract.")
        metrics, cv_metrics = _evaluate_candidate(research_rows, spec)
        candidate_result = {
            **candidate,
            "discovery_target_date": isolated_target_date,
            "discovery_archive_sha256": discovery_archive_sha256,
            "discovery_window_start_date": research_rows[0]["date"],
            "discovery_window_end_date": research_rows[-1]["date"],
            "discovery_window_draw_count": len(research_rows),
            "discovered_at_utc": batch_created_at_utc,
            "synthetic_tests": {
                "status": synthetic["status"],
                "synthetic_cases": synthetic["synthetic_cases"],
                "ranked_values_checked": synthetic["ranked_values_checked"],
            },
            "walk_forward": metrics,
            "time_ordered_cross_validation": cv_metrics,
        }
        _validate_candidate_record(candidate_result)
        results.append(candidate_result)

    updated = json.loads(json.dumps(current))
    updated["runner_version"] = VERSION
    updated["next_candidate_index"] = end_index
    updated["total_candidates_tested"] += len(results)
    updated["total_batches"] += 1
    for item in results:
        updated["family_test_counts"][item["family"]] += 1
        updated["promising_candidates"].append(item)
    test_start = max(MIN_TRAIN_DRAWS, len(research_rows) - MAX_WALK_FORWARD_DRAWS)
    mean_of_means = sum(item["walk_forward"]["mean_hits_out_of_6"] for item in results) / len(results)
    updated["last_batch"] = {
        "start_index": start_index,
        "end_index": end_index,
        "candidate_count": len(results),
        "archive_sha256": archive["archive_sha256"],
        "discovery_archive_sha256": discovery_archive_sha256,
        "discovery_window_draw_count": len(research_rows),
        "family_test_counts": {
            family: sum(item["family"] == family for item in results)
            for family in FAMILIES
        },
        "history_start_date": research_rows[0]["date"],
        "history_end_date": research_rows[-1]["date"],
        "test_start_date": research_rows[test_start]["date"],
        "test_end_date": research_rows[-1]["date"],
        "isolated_target_date": isolated_target_date,
        "test_draw_count": len(research_rows) - test_start,
        "mean_hits_out_of_6": round(mean_of_means, 8),
        "random_baseline": 0.6,
        "created_at_utc": batch_created_at_utc,
        "candidate_generation_used_archive_values": False,
        "active_target_excluded_from_scoring": True,
        "active_target_numbers_used_for_scoring": False,
        "candidate_selection": "NONE",
        "predictive_evidence": False,
    }
    validate_memory_document(updated)
    appended = memory_module.append_target_independent_research_memory(
        updated, path=memory_path
    )
    if appended.get("status") != "APPENDED":
        raise TargetIndependentResearchError("Target-independent memory append was not confirmed.")
    result = {
        "schema_version": 1,
        "runner_version": VERSION,
        "status": "COMPLETED_TARGET_INDEPENDENT_EXPLORATION",
        "catalogue_version": CATALOGUE_VERSION,
        "candidate_index_start": start_index,
        "candidate_index_end_exclusive": end_index,
        "candidate_count": len(results),
        "total_candidates_tested": end_index,
        "catalogue_capacity": "UNBOUNDED",
        "archive_sha256": archive["archive_sha256"],
        "history_draw_count": len(research_rows),
        "history_start_date": research_rows[0]["date"],
        "history_end_date": research_rows[-1]["date"],
        "test_start_date": research_rows[test_start]["date"],
        "test_end_date": research_rows[-1]["date"],
        "isolated_target_date": isolated_target_date,
        "test_draw_count": len(research_rows) - test_start,
        "random_baseline": 0.6,
        "candidate_generation_used_archive_values": False,
        "target_values_exposed_to_candidate_generation": False,
        "target_or_future_rows_used_for_candidate_generation": False,
        "active_target_excluded_from_scoring": True,
        "active_target_numbers_used_for_scoring": False,
        "active_target_numbers_exposed_to_candidate_generation": False,
        "candidate_selection": "NONE",
        "automatic_candidate_selection": False,
        "method_registry_modified": False,
        "sealed_holdout_used": False,
        "predictive_evidence": False,
        "independent_confirmation": False,
        "future_draw_validation_performed": False,
        "prospective_tracking_candidate_count": len(results),
        "candidates": results,
        "interpretation": (
            "This is a deterministic target-independent symbolic search. Candidate definitions "
            "are generated only from a catalogue cursor, without archive rows or target values. "
            "The newest canonical draw remains isolated and is excluded from all walk-forward/CV scoring. "
            "Scores use chronological historical walk-forward and five-fold time-ordered CV over the reported pre-target test interval. "
            "The same historical interval is an exploratory comparison set across distinct fixed "
            "formula definitions, not an independent sealed holdout. No formula is selected, "
            "promoted, or declared predictive. Every tested candidate is retained for "
            "prospective tracking on the next safe pass. Only later real canonical draws "
            "can provide prospective evidence; a future 6/6 result must still be independently repeated."
        ),
    }
    Path(report_path).write_text(
        json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run")
    run.add_argument("--archive", type=Path, default=Path("super_loto_archive.json"))
    run.add_argument("--memory", type=Path, default=Path("general_research_memory.json"))
    run.add_argument("--report", type=Path, default=Path("general_target_independent_research_report.json"))
    run.add_argument("--github-output")
    run.add_argument("--batch-size", type=int, default=BATCH_SIZE)
    args = parser.parse_args(argv)
    try:
        result = run_cycle(
            archive_path=args.archive,
            memory_path=args.memory,
            report_path=args.report,
            batch_size=args.batch_size,
        )
        if args.github_output:
            with Path(args.github_output).open("a", encoding="utf-8") as handle:
                handle.write("target_independent_status=" + result["status"] + "\n")
                handle.write("target_independent_candidate_count=" + str(result.get("candidate_count", 0)) + "\n")
                handle.write("target_independent_next_index=" + str(result.get("candidate_index_end_exclusive", result.get("next_candidate_index", 0))) + "\n")
        print(json.dumps({
            "status": result["status"],
            "candidate_count": result.get("candidate_count", 0),
            "candidate_index_start": result.get("candidate_index_start"),
            "candidate_index_end_exclusive": result.get("candidate_index_end_exclusive"),
            "predictive_evidence": False,
            "target_values_exposed_to_candidate_generation": False,
            "candidate_selection": "NONE",
        }, sort_keys=True))
        return 0
    except Exception as exc:
        print("TARGET-INDEPENDENT RESEARCH BLOCKED: " + type(exc).__name__ + ": " + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
