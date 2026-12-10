"""Prospective, append-only forward tracking for GENERAL-discovered formulas.

Forward proposals from the sealed model lane and frozen symbolic candidates
from the target-independent lane become eligible only on draws strictly later
than their recorded discovery target. Historical rows are never backfilled.
Each later draw is scored locally with its strictly earlier canonical prefix;
the frozen formula is never tuned from these outcomes. Reverse proposals are
never registered.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import statistics
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import general_execution_spec_dispatch as execution_dispatch

VERSION = "0.1.0"
SCHEMA_VERSION = 1
PURPOSE = "APPEND_ONLY_PROSPECTIVE_FORWARD_FORMULA_MONITORING"
MIN_REFERENCE_DRAWS = 2
MAX_FORMULAS = 100_000
MAX_EVALUATIONS_PER_FORMULA = 100_000
HEX64 = re.compile(r"^[0-9a-f]{64}$")


class ForwardFormulaTrackingError(ValueError):
    """Forward formula-tracking provenance or chronology could not be proven."""


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def _sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _day(value: Any, field: str) -> str:
    if not isinstance(value, str):
        raise ForwardFormulaTrackingError(field + " must be an ISO date.")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ForwardFormulaTrackingError(field + " is invalid.") from None
    if parsed.isoformat() != value:
        raise ForwardFormulaTrackingError(field + " must use YYYY-MM-DD.")
    return value


def _timestamp(value: Any, field: str) -> None:
    if not isinstance(value, str):
        raise ForwardFormulaTrackingError(field + " must be a timezone-aware timestamp.")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ForwardFormulaTrackingError(field + " is invalid.") from None
    if parsed.tzinfo is None or parsed.utcoffset() is None or parsed.utcoffset().total_seconds() != 0:
        raise ForwardFormulaTrackingError(field + " must be a UTC timestamp.")


def empty_tracking_document() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "purpose": PURPOSE,
        "activated_at_utc": None,
        "activation_target_date": None,
        "entries": [],
    }


def _formula_hash(entry: dict[str, Any]) -> str:
    return _sha(_canonical({
        key: value for key, value in entry.items() if key != "content_sha256"
    }))


def _validate_evaluation(value: Any, *, discovery_target_date: str, previous_date: str | None) -> dict[str, Any]:
    keys = {
        "target_date", "prefix_sha256", "reference_prefix_sha256",
        "available_prior_draw_count", "reference_draw_count", "hit_count",
        "uniform_random_expected_hits_out_of_6", "evaluated_at_utc",
    }
    if not isinstance(value, dict) or set(value) != keys:
        raise ForwardFormulaTrackingError("Forward evaluation receipt schema is invalid.")
    target_date = _day(value["target_date"], "Forward evaluation target date")
    if target_date <= discovery_target_date or (previous_date and target_date <= previous_date):
        raise ForwardFormulaTrackingError("Forward evaluation dates must be strictly after discovery and chronological.")
    if (
        not isinstance(value["prefix_sha256"], str)
        or not HEX64.fullmatch(value["prefix_sha256"])
        or not isinstance(value["reference_prefix_sha256"], str)
        or not HEX64.fullmatch(value["reference_prefix_sha256"])
    ):
        raise ForwardFormulaTrackingError("Forward evaluation prefix hash is invalid.")
    if type(value["available_prior_draw_count"]) is not int or value["available_prior_draw_count"] < MIN_REFERENCE_DRAWS:
        raise ForwardFormulaTrackingError("Forward evaluation needs at least two earlier draws.")
    if (
        type(value["reference_draw_count"]) is not int
        or not 1 <= value["reference_draw_count"] <= value["available_prior_draw_count"]
    ):
        raise ForwardFormulaTrackingError("Forward evaluation scoring-context count is invalid.")
    if type(value["hit_count"]) is not int or not 0 <= value["hit_count"] <= 6:
        raise ForwardFormulaTrackingError("Forward evaluation hit count is outside 0..6.")
    if type(value["uniform_random_expected_hits_out_of_6"]) not in {int, float} or value["uniform_random_expected_hits_out_of_6"] != 0.6:
        raise ForwardFormulaTrackingError("Forward evaluation random baseline must be exactly 0.600/6.")
    _timestamp(value["evaluated_at_utc"], "Forward evaluation timestamp")
    return value


def _validate_formula_entry(value: Any, expected_index: int | None = None) -> dict[str, Any]:
    keys = {
        "formula_id", "source", "direction", "source_entry_id",
        "source_cycle_id", "discovery_archive_sha256", "discovery_target_date",
        "discovery_window_start_date", "discovery_window_end_date",
        "discovery_window_draw_count", "execution_spec_dsl_version",
        "execution_spec", "execution_spec_sha256", "registered_at_utc",
        "evaluations", "content_sha256",
    }
    if not isinstance(value, dict) or set(value) not in (keys, keys | {"registered_target_date"}):
        raise ForwardFormulaTrackingError("Tracked formula entry schema is invalid.")
    if not isinstance(value["formula_id"], str) or not HEX64.fullmatch(value["formula_id"]):
        raise ForwardFormulaTrackingError("Tracked formula ID is invalid.")
    if value["source"] not in {
        "GENERAL/open-research",
        "GENERAL/target-independent-symbolic-discovery",
    } or value["direction"] != "forward":
        raise ForwardFormulaTrackingError("Only GENERAL-origin forward formulas may be tracked.")
    if type(value["source_entry_id"]) is not int or value["source_entry_id"] < 1:
        raise ForwardFormulaTrackingError("Tracked formula source entry ID is invalid.")
    if not isinstance(value["source_cycle_id"], str) or not HEX64.fullmatch(value["source_cycle_id"]):
        raise ForwardFormulaTrackingError("Tracked formula source cycle ID is invalid.")
    if not isinstance(value["discovery_archive_sha256"], str) or not HEX64.fullmatch(value["discovery_archive_sha256"]):
        raise ForwardFormulaTrackingError("Tracked formula discovery archive hash is invalid.")
    discovery_date = _day(value["discovery_target_date"], "Formula discovery target date")
    start_date = _day(value["discovery_window_start_date"], "Formula discovery-window start")
    end_date = _day(value["discovery_window_end_date"], "Formula discovery-window end")
    if start_date > end_date or end_date > discovery_date:
        raise ForwardFormulaTrackingError("Formula discovery-window chronology is invalid.")
    if type(value["discovery_window_draw_count"]) is not int or value["discovery_window_draw_count"] < MIN_REFERENCE_DRAWS:
        raise ForwardFormulaTrackingError("Formula discovery window must contain at least two draws.")
    spec = execution_dispatch.validate_execution_spec(value["execution_spec"])
    version = execution_dispatch.execution_spec_version(spec)
    if type(value["execution_spec_dsl_version"]) is not int or value["execution_spec_dsl_version"] != version:
        raise ForwardFormulaTrackingError("Tracked formula DSL version does not match its specification.")
    direction = execution_dispatch.execution_spec_direction(spec)
    if direction not in {None, "forward"}:
        raise ForwardFormulaTrackingError("A reverse DSL specification cannot enter forward tracking.")
    spec_hash = _sha(_canonical(spec))
    if value["execution_spec_sha256"] != spec_hash or value["formula_id"] != spec_hash:
        raise ForwardFormulaTrackingError("Tracked formula hash does not match its frozen specification.")
    _timestamp(value["registered_at_utc"], "Formula registration timestamp")
    try:
        registration_day = date.fromisoformat(value["registered_at_utc"][:10])
    except (TypeError, ValueError):
        raise ForwardFormulaTrackingError("Formula registration date is not canonical.") from None
    if registration_day.isoformat() != value["registered_at_utc"][:10] or registration_day < date.fromisoformat(discovery_date):
        raise ForwardFormulaTrackingError("Formula registration chronology predates its discovery target.")
    registered_target = (
        _day(value["registered_target_date"], "Formula registration target date")
        if "registered_target_date" in value else None
    )
    if registered_target is not None and (
        registered_target < discovery_date
        or registered_target > registration_day.isoformat()
    ):
        raise ForwardFormulaTrackingError(
            "Formula registration target falls outside its discovery/registration chronology."
        )
    evaluations = value["evaluations"]
    if not isinstance(evaluations, list) or len(evaluations) > MAX_EVALUATIONS_PER_FORMULA:
        raise ForwardFormulaTrackingError("Tracked formula evaluation list is invalid.")
    previous_date = None
    if version == 1:
        import general_hypothesis_execution as execution_v1
        context_limit = execution_v1.MAX_HISTORY_DRAWS
    else:
        context_limit = 2
    for item in evaluations:
        _validate_evaluation(item, discovery_target_date=discovery_date, previous_date=previous_date)
        if registered_target is not None and item["target_date"] <= registered_target:
            raise ForwardFormulaTrackingError(
                "A newly registered formula contains an evaluation at or before its registration target."
            )
        expected_context_count = min(item["available_prior_draw_count"], context_limit)
        if item["reference_draw_count"] != expected_context_count:
            raise ForwardFormulaTrackingError("Forward receipt scoring-context count does not match the frozen DSL version.")
        previous_date = item["target_date"]
    if not isinstance(value["content_sha256"], str) or value["content_sha256"] != _formula_hash(value):
        raise ForwardFormulaTrackingError("Tracked formula content hash does not match its record.")
    return value


def validate_tracking_document(value: Any) -> dict[str, Any]:
    keys = {
        "schema_version", "purpose", "activated_at_utc",
        "activation_target_date", "entries",
    }
    if not isinstance(value, dict) or set(value) != keys:
        raise ForwardFormulaTrackingError("Forward formula-tracking document schema is invalid.")
    if type(value["schema_version"]) is not int or value["schema_version"] != SCHEMA_VERSION or value["purpose"] != PURPOSE:
        raise ForwardFormulaTrackingError("Forward formula-tracking version or purpose is invalid.")
    if value["activated_at_utc"] is None:
        if value["activation_target_date"] is not None:
            raise ForwardFormulaTrackingError("Unactivated tracking cannot have an activation target.")
    else:
        _timestamp(value["activated_at_utc"], "Tracking activation timestamp")
        _day(value["activation_target_date"], "Tracking activation target date")
    entries = value["entries"]
    if not isinstance(entries, list) or len(entries) > MAX_FORMULAS:
        raise ForwardFormulaTrackingError("Forward formula-tracking entries are invalid.")
    seen_formula_ids: set[str] = set()
    seen_cycles: set[str] = set()
    previous_discovery: str | None = None
    for index, entry in enumerate(entries, start=1):
        _validate_formula_entry(entry, index)
        if entry["formula_id"] in seen_formula_ids:
            raise ForwardFormulaTrackingError("Duplicate formula hashes cannot inflate forward sample counts.")
        if entry["source_cycle_id"] in seen_cycles:
            raise ForwardFormulaTrackingError("A source cycle cannot register multiple tracked formulas.")
        if previous_discovery and entry["discovery_target_date"] < previous_discovery:
            raise ForwardFormulaTrackingError("Tracked formula registration must preserve discovery chronology.")
        seen_formula_ids.add(entry["formula_id"])
        seen_cycles.add(entry["source_cycle_id"])
        previous_discovery = entry["discovery_target_date"]
    return value


def is_append_only_update(previous: Any, updated: Any) -> bool:
    try:
        old = validate_tracking_document(previous)
        new = validate_tracking_document(updated)
    except Exception:
        return False
    if old["activated_at_utc"] is not None:
        if (
            new["activated_at_utc"] != old["activated_at_utc"]
            or new["activation_target_date"] != old["activation_target_date"]
        ):
            return False
    elif (new["activated_at_utc"] is None) != (new["activation_target_date"] is None):
        return False
    if len(new["entries"]) < len(old["entries"]):
        return False
    for index, old_entry in enumerate(old["entries"]):
        new_entry = new["entries"][index]
        old_body = {key: value for key, value in old_entry.items() if key not in {"evaluations", "content_sha256"}}
        new_body = {key: value for key, value in new_entry.items() if key not in {"evaluations", "content_sha256"}}
        if old_body != new_body:
            return False
        if new_entry["evaluations"][:len(old_entry["evaluations"])] != old_entry["evaluations"]:
            return False
    old_ids = {item["formula_id"] for item in old["entries"]}
    if any(item["formula_id"] in old_ids for item in new["entries"][len(old["entries"]):]):
        return False
    if old["entries"] and new["entries"][len(old["entries"]):]:
        last_discovery = old["entries"][-1]["discovery_target_date"]
        if any(item["discovery_target_date"] < last_discovery for item in new["entries"][len(old["entries"]):]):
            return False
    return True


def _target_independent_source_cycle_id(candidate: dict[str, Any]) -> str:
    return _sha(_canonical({
        "source": "GENERAL/target-independent-symbolic-discovery",
        "candidate_id": candidate["candidate_id"],
        "catalogue_index": candidate["catalogue_index"],
        "discovery_target_date": candidate["discovery_target_date"],
        "discovery_archive_sha256": candidate["discovery_archive_sha256"],
        "execution_spec_sha256": candidate["specification_sha256"],
    }))


def validate_tracking_sources(
    tracking: dict[str, Any],
    research_entries: list[dict[str, Any]],
    target_independent_research: dict[str, Any] | None = None,
) -> None:
    """Bind each tracked formula to its exact sealed or symbolic GENERAL source."""
    by_cycle: dict[str, list[dict[str, Any]]] = {}
    for entry in research_entries:
        if isinstance(entry, dict) and isinstance(entry.get("cycle_id"), str):
            by_cycle.setdefault(entry["cycle_id"], []).append(entry)

    symbolic_candidates = []
    if target_independent_research is not None:
        import general_target_independent_research as target_independent
        try:
            target_independent.validate_memory_document(target_independent_research)
        except Exception as exc:
            raise ForwardFormulaTrackingError(
                "Target-independent source memory failed validation: " + type(exc).__name__
            ) from None
        symbolic_candidates = target_independent_research["promising_candidates"]

    for formula in tracking["entries"]:
        if formula["source"] == "GENERAL/open-research":
            matches = by_cycle.get(formula["source_cycle_id"], [])
            if len(matches) != 1:
                raise ForwardFormulaTrackingError("Tracked formula has no unique GENERAL source-memory entry.")
            source = matches[0]
            window = source.get("discovery_window")
            if not isinstance(window, dict):
                raise ForwardFormulaTrackingError("Tracked formula source discovery window is missing.")
            if (
                source.get("entry_id") != formula["source_entry_id"]
                or source.get("source") != "GENERAL/open-research"
                or source.get("direction") != "forward"
                or source.get("target_date") != formula["discovery_target_date"]
                or source.get("archive_sha256") != formula["discovery_archive_sha256"]
                or window.get("start_date") != formula["discovery_window_start_date"]
                or window.get("end_date") != formula["discovery_window_end_date"]
                or window.get("draw_count") != formula["discovery_window_draw_count"]
                or source.get("execution_spec_status") != "VALIDATED_SPECS"
                or source.get("proposal_status") != "VALID_PROPOSALS"
                or source.get("execution_spec") != formula["execution_spec"]
                or source.get("execution_spec_sha256") != formula["execution_spec_sha256"]
            ):
                raise ForwardFormulaTrackingError("Tracked formula does not match its exact GENERAL source-memory entry.")
            continue

        if formula["source"] == "GENERAL/target-independent-symbolic-discovery":
            matches = [
                candidate for candidate in symbolic_candidates
                if candidate["catalogue_index"] + 1 == formula["source_entry_id"]
                and _target_independent_source_cycle_id(candidate) == formula["source_cycle_id"]
            ]
            if len(matches) != 1:
                raise ForwardFormulaTrackingError(
                    "Tracked symbolic formula has no unique target-independent candidate source."
                )
            candidate = matches[0]
            try:
                discovered_at = datetime.fromisoformat(
                    candidate["discovered_at_utc"].replace("Z", "+00:00")
                ).astimezone(timezone.utc)
                registered_at = datetime.fromisoformat(
                    formula["registered_at_utc"].replace("Z", "+00:00")
                ).astimezone(timezone.utc)
            except (TypeError, ValueError, AttributeError):
                raise ForwardFormulaTrackingError(
                    "Tracked symbolic formula discovery/registration timestamps are invalid."
                ) from None
            if registered_at < discovered_at:
                raise ForwardFormulaTrackingError(
                    "A symbolic formula cannot be registered before its immutable discovery timestamp."
                )
            if (
                candidate["discovery_target_date"] != formula["discovery_target_date"]
                or candidate["discovery_archive_sha256"] != formula["discovery_archive_sha256"]
                or candidate["discovery_window_start_date"] != formula["discovery_window_start_date"]
                or candidate["discovery_window_end_date"] != formula["discovery_window_end_date"]
                or candidate["discovery_window_draw_count"] != formula["discovery_window_draw_count"]
                or candidate["execution_spec"] != formula["execution_spec"]
                or candidate["specification_sha256"] != formula["execution_spec_sha256"]
            ):
                raise ForwardFormulaTrackingError(
                    "Tracked symbolic formula does not match its immutable target-independent source record."
                )
            continue
        raise ForwardFormulaTrackingError("Tracked formula source type is not supported.")


def validate_tracking_archive_bindings(
    tracking: dict[str, Any],
    archive_rows: list[dict[str, Any]],
) -> None:
    """Recompute stored prefix hashes before extending tracking on a refreshed archive."""
    date_to_index = {row["date"]: index for index, row in enumerate(archive_rows)}
    activation_date = tracking["activation_target_date"]
    if activation_date is not None and activation_date not in date_to_index:
        raise ForwardFormulaTrackingError("Tracking activation target is absent from the canonical archive.")
    for formula in tracking["entries"]:
        discovery_date = formula["discovery_target_date"]
        if discovery_date not in date_to_index:
            raise ForwardFormulaTrackingError("Tracked formula discovery target is absent from the canonical archive.")
        if (
            formula["discovery_window_start_date"] not in date_to_index
            or formula["discovery_window_end_date"] not in date_to_index
        ):
            raise ForwardFormulaTrackingError("Tracked formula discovery window is absent from the canonical archive.")
        registered_target = formula.get("registered_target_date")
        if registered_target is not None and registered_target not in date_to_index:
            raise ForwardFormulaTrackingError(
                "Tracked formula registration target is absent from the canonical archive."
            )
        if formula["source"] == "GENERAL/target-independent-symbolic-discovery":
            discovery_index = date_to_index[discovery_date]
            pre_target_rows = archive_rows[:discovery_index]
            if (
                len(pre_target_rows) != formula["discovery_window_draw_count"]
                or not pre_target_rows
                or pre_target_rows[0]["date"] != formula["discovery_window_start_date"]
                or pre_target_rows[-1]["date"] != formula["discovery_window_end_date"]
                or _prefix_hash(pre_target_rows) != formula["discovery_archive_sha256"]
            ):
                raise ForwardFormulaTrackingError(
                    "Target-independent formula discovery digest does not match its exact pre-target archive prefix."
                )
        for evaluation in formula["evaluations"]:
            index = date_to_index.get(evaluation["target_date"])
            if index is None:
                raise ForwardFormulaTrackingError("A tracked evaluation target is absent from the canonical archive.")
            earlier = archive_rows[:index]
            through_target = archive_rows[:index + 1]
            if (
                evaluation["available_prior_draw_count"] != len(earlier)
                or evaluation["reference_prefix_sha256"] != _prefix_hash(earlier)
                or evaluation["prefix_sha256"] != _prefix_hash(through_target)
            ):
                raise ForwardFormulaTrackingError("A tracked evaluation prefix no longer matches the canonical archive.")
            expected_context = _effective_reference_count(
                formula["execution_spec"], earlier
            )
            if evaluation["reference_draw_count"] != expected_context:
                raise ForwardFormulaTrackingError("A tracked evaluation scoring context no longer matches its frozen DSL.")


def _effective_reference_count(spec: dict[str, Any], prior_history: list[dict[str, Any]]) -> int:
    """Return the actual history slice consumed by the frozen DSL version."""
    version = execution_dispatch.execution_spec_version(spec)
    if version == 1:
        import general_hypothesis_execution as execution_v1
        return min(len(prior_history), execution_v1.MAX_HISTORY_DRAWS)
    # DSL v2 uses exactly the two immediately preceding states as A/B;
    # the complete prefix is still passed and checked as canonical provenance.
    return min(len(prior_history), 2)


def _prefix_hash(rows: list[dict[str, Any]]) -> str:
    return _sha(_canonical([
        {"date": row["date"], "numbers": row["numbers"]}
        for row in rows
    ]))


def _new_formula_entry(
    memory_entry: dict[str, Any],
    *,
    registered_at_utc: str,
    registered_target_date: str | None = None,
) -> dict[str, Any]:
    spec = execution_dispatch.validate_execution_spec(memory_entry["execution_spec"])
    synthetic = execution_dispatch.run_synthetic_contract_tests(spec)
    if synthetic.get("status") != "PASS":
        raise ForwardFormulaTrackingError("A newly discovered forward formula failed synthetic-only validation.")
    spec_hash = _sha(_canonical(spec))
    window = memory_entry["discovery_window"]
    entry = {
        "formula_id": spec_hash,
        "source": memory_entry["source"],
        "direction": "forward",
        "source_entry_id": memory_entry["entry_id"],
        "source_cycle_id": memory_entry["cycle_id"],
        "discovery_archive_sha256": memory_entry["archive_sha256"],
        "discovery_target_date": memory_entry["target_date"],
        "discovery_window_start_date": window["start_date"],
        "discovery_window_end_date": window["end_date"],
        "discovery_window_draw_count": window["draw_count"],
        "execution_spec_dsl_version": execution_dispatch.execution_spec_version(spec),
        "execution_spec": spec,
        "execution_spec_sha256": spec_hash,
        "registered_at_utc": registered_at_utc,
        **(
            {"registered_target_date": _day(registered_target_date, "Formula registration target date")}
            if registered_target_date is not None else {}
        ),
        "evaluations": [],
    }
    entry["content_sha256"] = _formula_hash(entry)
    return _validate_formula_entry(entry)


def _new_formula_entry_from_target_independent(
    candidate: dict[str, Any],
    *,
    registered_at_utc: str,
    registered_target_date: str,
) -> dict[str, Any]:
    """Freeze one complete symbolic candidate for strictly later forward evaluation."""
    import general_target_independent_research as target_independent

    target_independent._validate_candidate_record(candidate)
    spec = execution_dispatch.validate_execution_spec(candidate["execution_spec"])
    if execution_dispatch.execution_spec_version(spec) != 1:
        raise ForwardFormulaTrackingError("Target-independent symbolic candidates must retain their exact DSL v1 spec.")
    synthetic = execution_dispatch.run_synthetic_contract_tests(spec)
    if synthetic.get("status") != "PASS":
        raise ForwardFormulaTrackingError("A target-independent candidate failed synthetic-only tracking validation.")
    spec_hash = _sha(_canonical(spec))
    if spec_hash != candidate["specification_sha256"]:
        raise ForwardFormulaTrackingError("Target-independent candidate specification hash changed.")
    entry = {
        "formula_id": spec_hash,
        "source": "GENERAL/target-independent-symbolic-discovery",
        "direction": "forward",
        "source_entry_id": candidate["catalogue_index"] + 1,
        "source_cycle_id": _target_independent_source_cycle_id(candidate),
        "discovery_archive_sha256": candidate["discovery_archive_sha256"],
        "discovery_target_date": candidate["discovery_target_date"],
        "discovery_window_start_date": candidate["discovery_window_start_date"],
        "discovery_window_end_date": candidate["discovery_window_end_date"],
        "discovery_window_draw_count": candidate["discovery_window_draw_count"],
        "execution_spec_dsl_version": 1,
        "execution_spec": spec,
        "execution_spec_sha256": spec_hash,
        "registered_at_utc": registered_at_utc,
        "registered_target_date": _day(
            registered_target_date, "Formula registration target date"
        ),
        "evaluations": [],
    }
    entry["content_sha256"] = _formula_hash(entry)
    return _validate_formula_entry(entry)


def _formula_summary(
    formula: dict[str, Any],
    *,
    newly_registered_this_run: bool,
    new_evaluations_this_run: int,
) -> dict[str, Any]:
    registration_date = max(
        date.fromisoformat(formula.get("registered_target_date", formula["registered_at_utc"][:10])),
        date.fromisoformat(formula["registered_at_utc"][:10]),
    )
    pre_registration_evaluations = [
        item for item in formula["evaluations"]
        if item["target_date"] <= registration_date.isoformat()
    ]
    prospective_evaluations = [
        item for item in formula["evaluations"]
        if item["target_date"] > registration_date.isoformat()
    ]
    hits = [item["hit_count"] for item in prospective_evaluations]
    mean_hits = round(statistics.fmean(hits), 6) if hits else None
    return {
        "formula_id": formula["formula_id"],
        "source": formula["source"],
        "source_entry_id": formula["source_entry_id"],
        "discovery_target_date": formula["discovery_target_date"],
        "registration_date": registration_date.isoformat(),
        "pre_registration_evaluation_count": len(pre_registration_evaluations),
        "evaluation_count": len(prospective_evaluations),
        "newly_registered_this_run": newly_registered_this_run,
        "new_evaluations_this_run": new_evaluations_this_run,
        "first_evaluated_date": prospective_evaluations[0]["target_date"] if prospective_evaluations else None,
        "last_evaluated_date": prospective_evaluations[-1]["target_date"] if prospective_evaluations else None,
        "mean_hits_out_of_6": mean_hits,
        "uniform_random_expected_hits_out_of_6": 0.6,
        "mean_minus_random_baseline": (
            round(mean_hits - 0.6, 6) if mean_hits is not None else None
        ),
        "hit_distribution": {
            str(value): sum(score == value for score in hits)
            for value in range(7)
        },
    }


def _register_pending_formulas_in_discovery_order(
    tracking: dict[str, Any],
    pending_formulas: list[dict[str, Any]],
) -> tuple[int, int, set[str]]:
    """Append new formula sources in nondecreasing discovery chronology."""
    known_ids = {item["formula_id"] for item in tracking["entries"]}
    watermark = max(
        (item["discovery_target_date"] for item in tracking["entries"]),
        default="0000-00-00",
    )
    ordered = sorted(
        pending_formulas,
        key=lambda item: (
            item["discovery_target_date"],
            0 if item["source"] == "GENERAL/open-research" else 1,
            item["source_entry_id"],
            item["formula_id"],
        ),
    )
    registrations = 0
    skipped_out_of_order = 0
    newly_registered: set[str] = set()
    for formula in ordered:
        if formula["formula_id"] in known_ids:
            continue
        if formula["discovery_target_date"] < watermark:
            skipped_out_of_order += 1
            continue
        if len(tracking["entries"]) >= MAX_FORMULAS:
            raise ForwardFormulaTrackingError(
                "Forward formula tracker reached its explicit storage safety limit."
            )
        tracking["entries"].append(formula)
        known_ids.add(formula["formula_id"])
        newly_registered.add(formula["formula_id"])
        registrations += 1
        watermark = formula["discovery_target_date"]
    return registrations, skipped_out_of_order, newly_registered


def _write_report(path: str | Path, report: dict[str, Any]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    temporary = target.with_name(target.name + ".tmp")
    try:
        temporary.write_text(raw, encoding="utf-8")
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def process_tracking(
    archive_path: str | Path,
    memory_path: str | Path,
    *,
    run_id: str,
    run_attempt: str = "1",
    source_archive_path: str | Path | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Score on the latest canonical archive and register against this run's pinned source archive."""
    if not isinstance(run_id, str) or not run_id.strip() or not isinstance(run_attempt, str) or not run_attempt.strip():
        raise ForwardFormulaTrackingError("GitHub run identity is required for idempotent formula registration.")
    from general_sealed_evaluation import load_archive
    from general_target_evaluator import _rank_frozen_forward_candidate
    import general_research_memory as research_memory

    archive = load_archive(archive_path)
    rows = archive["rows"]
    current_target = archive["last_date"]
    source_archive = load_archive(
        source_archive_path if source_archive_path is not None else archive_path
    )
    source_rows = source_archive["rows"]
    source_target = source_archive["last_date"]
    source_target_index = next(
        (index for index, row in enumerate(rows) if row["date"] == source_target),
        None,
    )
    if (
        source_target_index is None
        or rows[:source_target_index + 1] != source_rows
        or source_target > current_target
    ):
        raise ForwardFormulaTrackingError(
            "The pinned source archive is not an exact chronological prefix of the latest canonical archive."
        )
    if now is not None and (now.tzinfo is None or now.utcoffset() is None):
        raise ForwardFormulaTrackingError("Injected tracking timestamp must be timezone-aware.")
    timestamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
    memory = research_memory.load_memory(memory_path)
    tracking = copy.deepcopy(validate_tracking_document(memory["forward_formula_tracking"]))
    validate_tracking_sources(
        tracking,
        memory["entries"],
        memory["target_independent_research"],
    )
    validate_tracking_archive_bindings(tracking, rows)
    changed = False
    if tracking["activated_at_utc"] is None:
        tracking["activated_at_utc"] = timestamp
        tracking["activation_target_date"] = current_target
        changed = True

    pending_formulas: list[dict[str, Any]] = []
    # Promising target-independent candidates and the current pinned-target
    # forward proposal can have different discovery dates when the FIFO queue
    # is backlogged. Collect both before appending so the append-only tracker
    # never receives a newer symbolic source ahead of an older current-cycle
    # source.
    for candidate in memory["target_independent_research"]["promising_candidates"]:
        pending_formulas.append(
            _new_formula_entry_from_target_independent(
                candidate,
                registered_at_utc=timestamp,
                registered_target_date=current_target,
            )
        )

    # Register only forward entries created by this exact run, binding them
    # to the exact pinned source archive while prospective scoring uses the
    # latest canonical archive.
    cycle_id = hashlib.sha256(
        (run_id + "|" + run_attempt + "|" + source_target + "|" + source_archive["archive_sha256"] + "|forward").encode("utf-8")
    ).hexdigest()
    for memory_entry in memory["entries"]:
        if memory_entry["cycle_id"] != cycle_id:
            continue
        if (
            memory_entry["direction"] != "forward"
            or memory_entry["target_date"] != source_target
            or memory_entry["archive_sha256"] != source_archive["archive_sha256"]
            or memory_entry["execution_spec_status"] != "VALIDATED_SPECS"
            or memory_entry["proposal_status"] != "VALID_PROPOSALS"
            or not isinstance(memory_entry["execution_spec"], dict)
        ):
            continue
        pending_formulas.append(
            _new_formula_entry(
                memory_entry,
                registered_at_utc=timestamp,
                registered_target_date=current_target,
            )
        )

    registrations, skipped_out_of_order_candidate_count, newly_registered_ids = (
        _register_pending_formulas_in_discovery_order(tracking, pending_formulas)
    )
    changed = changed or registrations > 0

    validate_tracking_document(tracking)
    validate_tracking_sources(
        tracking,
        memory["entries"],
        memory["target_independent_research"],
    )
    validate_tracking_archive_bindings(tracking, rows)

    evaluated_count = 0
    new_evaluations_by_formula: dict[str, int] = {}
    for formula in tracking["entries"]:
        # Historical rows already present when a formula is registered are
        # never a prospective test, even when they are later than its original
        # discovery target. The UTC registration date is a conservative
        # activation boundary; same-day draws are deliberately excluded.
        try:
            registration_date = date.fromisoformat(formula["registered_at_utc"][:10])
        except (TypeError, ValueError):
            raise ForwardFormulaTrackingError(
                "Tracked formula registration date is not canonical."
            ) from None
        registration_watermark = max(
            formula.get("registered_target_date", registration_date.isoformat()),
            registration_date.isoformat(),
        )
        last_evaluated = max(
            formula["evaluations"][-1]["target_date"] if formula["evaluations"]
            else formula["discovery_target_date"],
            registration_watermark,
        )
        for index, target in enumerate(rows):
            if target["date"] <= last_evaluated:
                continue
            if target["date"] <= formula["discovery_target_date"]:
                continue
            prior_history = rows[:index]
            if len(prior_history) < MIN_REFERENCE_DRAWS:
                raise ForwardFormulaTrackingError("A post-discovery target lacks two earlier draws.")
            ranking = _rank_frozen_forward_candidate(
                {"execution_spec": formula["execution_spec"]},
                prior_history,
                target["date"],
            )
            if not isinstance(ranking, list) or len(ranking) < 6:
                raise ForwardFormulaTrackingError("Frozen forward formula did not produce a complete top-six ranking.")
            top_six = ranking[:6]
            selected = {
                item.get("number") for item in top_six
                if isinstance(item, dict) and type(item.get("number")) is int
            }
            if len(selected) != 6 or any(value < 1 or value > 60 for value in selected):
                raise ForwardFormulaTrackingError("Frozen forward formula produced an invalid top-six set.")
            hit_count = len(selected.intersection(target["numbers"]))
            evaluation = {
                "target_date": target["date"],
                "prefix_sha256": _prefix_hash(rows[:index + 1]),
                "reference_prefix_sha256": _prefix_hash(prior_history),
                "available_prior_draw_count": len(prior_history),
                "reference_draw_count": _effective_reference_count(
                    formula["execution_spec"], prior_history
                ),
                "hit_count": hit_count,
                "uniform_random_expected_hits_out_of_6": 0.6,
                "evaluated_at_utc": timestamp,
            }
            _validate_evaluation(
                evaluation,
                discovery_target_date=formula["discovery_target_date"],
                previous_date=last_evaluated,
            )
            formula["evaluations"].append(evaluation)
            last_evaluated = target["date"]
            evaluated_count += 1
            new_evaluations_by_formula[formula["formula_id"]] = (
                new_evaluations_by_formula.get(formula["formula_id"], 0) + 1
            )
            changed = True
        formula["content_sha256"] = _formula_hash(formula)

    # Register only a forward entry created by this exact run. Existing memory
    # is not backfilled: old target-bound formulas start tracking only when
    # explicitly rediscovered as a new current-cycle entry.
    cycle_id = hashlib.sha256(
        (run_id + "|" + run_attempt + "|" + source_target + "|" + source_archive["archive_sha256"] + "|forward").encode("utf-8")
    ).hexdigest()
    for memory_entry in memory["entries"]:
        if memory_entry["cycle_id"] != cycle_id:
            continue
        if (
            memory_entry["direction"] != "forward"
            or memory_entry["target_date"] != source_target
            or memory_entry["archive_sha256"] != source_archive["archive_sha256"]
            or memory_entry["execution_spec_status"] != "VALIDATED_SPECS"
            or memory_entry["proposal_status"] != "VALID_PROPOSALS"
            or not isinstance(memory_entry["execution_spec"], dict)
        ):
            continue
        candidate = _new_formula_entry(
            memory_entry,
            registered_at_utc=timestamp,
            registered_target_date=current_target,
        )
        if candidate["formula_id"] in known_ids:
            continue
        tracking["entries"].append(candidate)
        known_ids.add(candidate["formula_id"])
        registrations += 1
        newly_registered_ids.add(candidate["formula_id"])
        changed = True

    validate_tracking_document(tracking)
    validate_tracking_sources(tracking, memory["entries"], memory["target_independent_research"])
    validate_tracking_archive_bindings(tracking, rows)
    if changed:
        research_memory.update_forward_formula_tracking(tracking, path=memory_path)
    result = {
        "schema_version": 1,
        "purpose": PURPOSE,
        "status": "UPDATED" if changed else "NO_CHANGE",
        "updated": changed,
        "active_target_date": current_target,
        "activation_target_date": tracking["activation_target_date"],
        "registered_formula_count": registrations,
        "skipped_out_of_order_candidate_count": skipped_out_of_order_candidate_count,
        "tracked_formula_count": len(tracking["entries"]),
        "new_forward_draw_evaluations": evaluated_count,
        "reverse_formulas_tracked": 0,
        "formula_summaries": [
            _formula_summary(
                formula,
                newly_registered_this_run=formula["formula_id"] in newly_registered_ids,
                new_evaluations_this_run=new_evaluations_by_formula.get(formula["formula_id"], 0),
            )
            for formula in tracking["entries"]
        ],
        "notification_recommended": bool(
            registrations or evaluated_count or skipped_out_of_order_candidate_count
        ),
        "target_numbers_stored": False,
        "predicted_numbers_stored": False,
        "target_values_sent_to_model": False,
        "tracking_results_added_to_model_context": False,
        "predictive_claim": False,
        "method_registry_modified": False,
    }
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    process = sub.add_parser("process", help="Score tracked forward formulas and register this run's forward proposal.")
    process.add_argument("--archive", type=Path, default=Path("super_loto_archive.json"))
    process.add_argument(
        "--source-archive",
        type=Path,
        default=None,
        help="Pinned archive snapshot that produced this run's target-bound GENERAL source records.",
    )
    process.add_argument("--memory", type=Path, default=Path("general_research_memory.json"))
    process.add_argument("--run-id", required=True)
    process.add_argument("--run-attempt", default="1")
    process.add_argument("--github-output")
    process.add_argument("--report", type=Path)
    args = parser.parse_args(argv)
    try:
        result = process_tracking(
            args.archive,
            args.memory,
            run_id=args.run_id,
            run_attempt=args.run_attempt,
            source_archive_path=args.source_archive,
        )
        if args.report:
            _write_report(args.report, result)
    except Exception as exc:
        print("FORWARD FORMULA TRACKING FAILED:", type(exc).__name__, str(exc), file=sys.stderr)
        return 1
    if args.github_output:
        with Path(args.github_output).open("a", encoding="utf-8") as handle:
            handle.write("forward_tracking_updated=" + str(result["updated"]).lower() + "\n")
            handle.write("forward_tracking_registered=" + str(result["registered_formula_count"]) + "\n")
            handle.write("forward_tracking_new_draw_evaluations=" + str(result["new_forward_draw_evaluations"]) + "\n")
            handle.write("forward_tracking_notification_recommended=" + str(result["notification_recommended"]).lower() + "\n")
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
