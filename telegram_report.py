"""GitHub Actions test ve araştırma raporlarını Türkçe olarak Telegram'a gönderir."""
import argparse
import hashlib
import json
import math
import os
import re
import time
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

LABELS = {
    "abc_transition_to_c": "A->B->C deneysel adayı",
    "a_to_t_pair_counts": "A->T deneysel adayı",
    "mod5_state_to_t": "MOD5->T deneysel adayı",
    "frequency_top6": "En sık çıkan 6 sayı temel yöntemi",
    "frequency_bottom6": "En az çıkan 6 sayı temel yöntemi",
    "adjacent_draw_overlap": "Ardışık çekiliş örtüşmesi temel yöntemi",
}


def read_report(path):
    if not path:
        return None
    try:
        raw = Path(path).read_text(encoding="utf-8")
    except OSError:
        return None

    # Evaluation reports are pretty-printed JSON files, while older logs may
    # contain one JSON object per line. Support both without exposing raw data.
    try:
        value = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        value = None
    if isinstance(value, dict):
        return value

    for line in reversed(raw.splitlines()):
        try:
            value = json.loads(line.strip())
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(value, dict):
            return value
    return None


def metric_lines(value):
    output = []
    if not isinstance(value, dict):
        return output
    for name, stats in value.items():
        if not isinstance(stats, dict):
            continue
        hits = stats.get("mean_hits_out_of_6", stats.get("observed_mean_hits_out_of_6"))
        count = stats.get("evaluated_draws")
        if isinstance(hits, (int, float)) and not isinstance(hits, bool):
            suffix = f"{hits:.3f}/6 ortalama isabet"
            if isinstance(count, int):
                suffix += f", {count} çekiliş"
            output.append(f"- {LABELS.get(name, name)}: {suffix}")
    return output


def _safe_number(value, field):
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise ValueError(field + " is missing or invalid.")
    number = float(value)
    if not math.isfinite(number) or not 0.0 <= number <= 6.0:
        raise ValueError(field + " must be a finite hit metric in the 0..6 range.")
    return number


def _safe_candidate(candidate_id, spec_sha, field):
    if not isinstance(candidate_id, str) or not candidate_id or len(candidate_id) > 100:
        raise ValueError(field + " candidate identifier is invalid.")
    if (
        not isinstance(spec_sha, str)
        or len(spec_sha) != 64
        or any(char not in "0123456789abcdef" for char in spec_sha)
    ):
        raise ValueError(field + " specification hash is invalid.")
    return candidate_id, spec_sha


def _format_draw_lines(draws, direction, candidate_id, spec_sha, target_day):
    if not isinstance(draws, list) or not draws or len(draws) > 30:
        raise ValueError(direction + " per-draw details are missing or outside the safe report limit.")
    output = []
    expected_direction = "forward" if direction == "forward" else "reverse_retrospective"
    history_key = "training_draw_count" if direction == "forward" else "later_training_draw_count"
    dates = []
    for item in draws:
        if not isinstance(item, dict) or item.get("direction") != expected_direction:
            raise ValueError(direction + " per-draw direction mismatch.")
        if item.get("hypothesis_id") != candidate_id or item.get("spec_sha256") != spec_sha:
            raise ValueError(direction + " per-draw candidate provenance mismatch.")
        if item.get("target_numbers_reported") is not False:
            raise ValueError(direction + " report does not prove target-number omission.")
        if item.get("predicted_number_values_reported") is not False:
            raise ValueError(direction + " report does not prove predicted-number omission.")
        day = item.get("test_date")
        try:
            parsed = date.fromisoformat(day)
        except (TypeError, ValueError):
            raise ValueError(direction + " test date is invalid.") from None
        if parsed.isoformat() != day:
            raise ValueError(direction + " test date is not canonical.")
        if parsed < date(2020, 8, 2) or parsed >= target_day:
            raise ValueError(direction + " test date is outside the pre-target 6-of-60 scope.")
        dates.append(day)
        history_count = item.get(history_key)
        hit_count = item.get("hit_count")
        positions = item.get("hit_column_positions_1_to_6")
        if type(history_count) is not int or history_count < 1:
            raise ValueError(direction + " reference-history count is invalid.")
        if type(hit_count) is not int or not 0 <= hit_count <= 6:
            raise ValueError(direction + " hit count is invalid.")
        if not isinstance(positions, list) or len(positions) != hit_count:
            raise ValueError(direction + " matched-column positions do not reconcile to hit count.")
        if any(type(position) is not int or not 1 <= position <= 6 for position in positions):
            raise ValueError(direction + " matched-column positions are invalid.")
        if positions != sorted(set(positions)):
            raise ValueError(direction + " matched-column positions are duplicated or unordered.")
        position_text = ", ".join(str(value) for value in positions) if positions else "yok"
        output.append(
            f"{day}: {hit_count}/6 isabet | sütunlar: {position_text} | referans geçmiş: {history_count}"
        )
    expected_dates = sorted(dates, reverse=(direction == "reverse"))
    if dates != expected_dates or len(dates) != len(set(dates)):
        raise ValueError(direction + " test dates must be unique and directionally chronological.")
    return output


def format_research_messages(report, run_url="", branch="main", title="Otonom Araştırma"):
    """Create separate safe forward and reverse Telegram messages."""
    if not isinstance(report, dict) or report.get("status") != "EVALUATED_EXPLORATORY_FIXED_SPEC":
        raise ValueError("A completed sealed evaluation report is required.")
    safety_flags = (
        "current_isolated_target_included",
        "current_target_numbers_exposed",
        "target_or_future_rows_used",
        "per_draw_target_numbers_reported",
        "candidate_rankings_reported",
    )
    if any(report.get(key) is not False for key in safety_flags):
        raise ValueError("Evaluation report failed target/number omission checks.")

    target_date = report.get("target_date")
    try:
        target_day = date.fromisoformat(target_date)
    except (TypeError, ValueError):
        raise ValueError("Isolated target date is invalid.") from None
    if target_day.isoformat() != target_date:
        raise ValueError("Isolated target date is not canonical.")

    selection = report.get("candidate_selection")
    forward = report.get("forward_walk_forward")
    reverse = report.get("reverse_discovered_candidate_holdout")
    forward_cv = report.get("time_ordered_cross_validation")
    reverse_cv = report.get("reverse_time_ordered_cross_validation")
    if not all(isinstance(item, dict) for item in (selection, forward, reverse, forward_cv, reverse_cv)):
        raise ValueError("Bidirectional evaluation sections are incomplete.")

    forward_id, forward_sha = _safe_candidate(
        selection.get("forward_hypothesis_id"),
        selection.get("forward_spec_sha256"),
        "forward",
    )
    reverse_id, reverse_sha = _safe_candidate(
        selection.get("reverse_hypothesis_id"),
        selection.get("reverse_spec_sha256"),
        "reverse",
    )
    if reverse.get("predictive_evidence") is not False:
        raise ValueError("Reverse results must be explicitly marked retrospective-only.")
    if reverse_cv.get("predictive_evidence") is not False:
        raise ValueError("Reverse cross-validation must be explicitly marked retrospective-only.")

    forward_mean = _safe_number(forward.get("mean_hits_out_of_6"), "forward mean")
    forward_random = _safe_number(
        forward.get("uniform_random_expected_hits_out_of_6"), "forward random reference"
    )
    forward_cv_mean = _safe_number(forward_cv.get("mean_hits_out_of_6"), "forward CV mean")
    reverse_mean = _safe_number(reverse.get("mean_hits_out_of_6"), "reverse mean")
    reverse_random = _safe_number(
        reverse.get("uniform_random_expected_hits_out_of_6"), "reverse random reference"
    )
    reverse_cv_mean = _safe_number(reverse_cv.get("mean_hits_out_of_6"), "reverse CV mean")
    forward_count = forward.get("validation_draw_count")
    reverse_count = reverse.get("test_draw_count")
    forward_folds = forward_cv.get("folds")
    reverse_folds = reverse_cv.get("folds")
    if any(type(item) is not int or item < 1 for item in (
        forward_count, reverse_count, forward_folds, reverse_folds
    )):
        raise ValueError("Directional evaluation counts or fold counts are invalid.")

    forward_draws = _format_draw_lines(forward.get("per_draw"), "forward", forward_id, forward_sha, target_day)
    reverse_draws = _format_draw_lines(reverse.get("per_draw"), "reverse", reverse_id, reverse_sha, target_day)
    if len(forward_draws) != forward_count or len(reverse_draws) != reverse_count:
        raise ValueError("Per-draw report counts do not match their directional holdout counts.")
    forward_dates = [item["test_date"] for item in forward["per_draw"]]
    reverse_dates = [item["test_date"] for item in reverse["per_draw"]]
    if set(forward_dates).intersection(reverse_dates):
        raise ValueError("Forward and reverse Telegram reports contain overlapping holdout dates.")
    if forward_dates[0] != report.get("validation_start_date") or forward_dates[-1] != report.get("validation_end_date"):
        raise ValueError("Forward Telegram dates do not match the sealed validation range.")
    if reverse_dates[0] != reverse.get("first_test_date") or reverse_dates[-1] != reverse.get("last_test_date"):
        raise ValueError("Reverse Telegram dates do not match the sealed validation range.")

    common = [
        f"Hedef tarihi (çekiliş sayıları gizli): {target_date}",
        "Arşiv kapsamı: 02.08.2020 ve sonrası, 6/60.",
        "Hedef çekiliş keşif ve puanlamaya alınmadı.",
    ]
    link = f"GitHub Actions: {run_url}" if run_url else ""
    forward_lines = [
        f"✅ GENERAL — İLERİ YÖN | {title}",
        *common,
        f"Aday: {forward_id}",
        f"Tanım SHA-256: {forward_sha}",
        f"İleri holdout: {report.get('validation_start_date')} – {report.get('validation_end_date')}",
        f"Test: {forward_count} çekiliş | ortalama {forward_mean:.3f}/6",
        f"Rastgele referans: {forward_random:.3f}/6",
        f"Zaman sıralı CV: {forward_folds} kat | {forward_cv_mean:.3f}/6",
        "Not: CV, aynı mühürlü aralığın bölünmüş özetidir; bağımsız doğrulama değildir.",
        "Çekiliş başına sonuçlar (tahmin edilen sayılar gösterilmez):",
        *forward_draws,
        "Durum: Deneysel bulgu; tek başına tahmin gücü veya mekanizma kanıtı değildir.",
    ]
    reverse_lines = [
        f"✅ GENERAL — TERS YÖN / RETROSPEKTİF | {title}",
        *common,
        f"Aday: {reverse_id}",
        f"Tanım SHA-256: {reverse_sha}",
        f"Ters holdout: {reverse.get('first_test_date')} – {reverse.get('last_test_date')}",
        f"Test: {reverse_count} çekiliş | ortalama {reverse_mean:.3f}/6",
        f"Rastgele referans: {reverse_random:.3f}/6",
        f"Ters zaman sıralı CV: {reverse_folds} kat | {reverse_cv_mean:.3f}/6",
        "Not: CV, aynı ters holdout aralığının bölünmüş özetidir; bağımsız doğrulama değildir.",
        "Çekiliş başına sonuçlar (tahmin edilen sayılar gösterilmez):",
        *reverse_draws,
        "ÖNEMLİ: Ters yön daha sonraki tarihli verileri kullandığından yalnızca retrospektif stres testidir; ileriye dönük tahmin kanıtı değildir.",
    ]
    if branch:
        forward_lines.append("Dal: " + branch)
        reverse_lines.append("Dal: " + branch)
    if link:
        forward_lines.extend(["", link])
        reverse_lines.extend(["", link])
    return ["\n".join(forward_lines)[:3800], "\n".join(reverse_lines)[:3800]]



OFFLINE_TEMPLATE_FAMILIES = {
    "abc_persistent_membership": "A→B→C",
    "abc_disappearing_membership": "A→B→C",
    "abc_new_persistent_membership": "A→B→C",
    "abc_reappearance_membership": "A→B→C",
    "at_exact_historical_frequency": "A→T",
    "at_same_parity": "A→T",
    "at_same_final_digit": "A→T",
    "at_recent_exact_frequency_5": "A→T",
    "at_recent_exact_frequency_10": "A→T",
    "at_recent_exact_frequency_20": "A→T",
    "at_neighbourhood_radius_1": "A→T",
    "at_neighbourhood_radius_2": "A→T",
    "mod5_same_residue_frequency": "MOD5→T",
    "mod5_recent_same_residue_frequency_5": "MOD5→T",
    "mod5_recent_same_residue_frequency_10": "MOD5→T",
    "mod5_recent_same_residue_frequency_20": "MOD5→T",
}


def _offline_metric(value, field):
    return _safe_number(value, field)


def _validate_offline_candidate(candidate, training_count, development_count):
    from general_hypothesis_execution import validate_execution_spec
    from general_hypothesis_proposals import _render_expression, execution_spec_matches_proposal

    required = {
        "hypothesis_id", "family", "template_id", "proposal",
        "execution_spec", "specification_sha256", "training_signal",
        "synthetic_tests", "forward_walk_forward",
        "time_ordered_cross_validation", "reverse_retrospective_only",
    }
    if not isinstance(candidate, dict) or set(candidate) != required:
        raise ValueError("Offline candidate fields do not match the safe report schema.")
    hypothesis_id = candidate.get("hypothesis_id")
    if not isinstance(hypothesis_id, str) or not re.fullmatch(
        r"HYP-(?!000$)(?:[0-9]{3}|[1-9][0-9]{3,})", hypothesis_id
    ):
        raise ValueError("Offline hypothesis identifier is invalid.")
    family = candidate.get("family")
    template_id = candidate.get("template_id")
    if (
        template_id not in OFFLINE_TEMPLATE_FAMILIES
        or OFFLINE_TEMPLATE_FAMILIES[template_id] != family
    ):
        raise ValueError("Offline hypothesis family/template pairing is invalid.")

    spec = validate_execution_spec(candidate["execution_spec"])
    encoded = json.dumps(
        spec, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    spec_hash = hashlib.sha256(encoded).hexdigest()
    if candidate["specification_sha256"] != spec_hash:
        raise ValueError("Offline hypothesis specification hash is invalid.")

    proposal = candidate["proposal"]
    if (
        not isinstance(proposal, dict)
        or proposal.get("hypothesis_id") != hypothesis_id
        or proposal.get("proposed_family") != family
        or proposal.get("discovery_direction") != "forward"
        or proposal.get("status") != "PROPOSAL_ONLY"
        or proposal.get("execution_ready") is not False
        or proposal.get("registry_write_allowed") is not False
        or not execution_spec_matches_proposal(proposal, spec)
    ):
        raise ValueError("Offline proposal does not match the non-executable DSL candidate.")
    expected_definition = (
        "Formal DSL definition: score(candidate) = "
        + _render_expression(spec["score_expression"]) + "."
    )
    if proposal.get("exact_definition") != expected_definition:
        raise ValueError("Offline proposal definition is not the canonical rendered DSL expression.")

    training = candidate["training_signal"]
    if (
        not isinstance(training, dict)
        or set(training) != {
            "distinct_score_values", "score_range", "training_draw_count",
            "selection_source", "validation_data_used", "target_data_used",
        }
        or type(training.get("distinct_score_values")) is not int
        or not 2 <= training["distinct_score_values"] <= 60
        or type(training.get("score_range")) is not int
        or training["score_range"] <= 0
        or training.get("training_draw_count") != training_count
        or training.get("selection_source") != "training_prefix_only"
        or training.get("validation_data_used") is not False
        or training.get("target_data_used") is not False
    ):
        raise ValueError("Offline training-only discovery signal is invalid.")

    synthetic = candidate["synthetic_tests"]
    if (
        not isinstance(synthetic, dict)
        or synthetic.get("status") != "PASS"
        or synthetic.get("target_values_used") is not False
        or synthetic.get("real_archive_used") is not False
    ):
        raise ValueError("Offline deterministic DSL test evidence is invalid.")

    forward = candidate["forward_walk_forward"]
    cv = candidate["time_ordered_cross_validation"]
    reverse = candidate["reverse_retrospective_only"]
    if (
        not isinstance(forward, dict)
        or forward.get("predictive_claim") is not False
        or forward.get("validation_draw_count") != development_count
        or not isinstance(cv, dict)
        or cv.get("predictive_claim") is not False
        or cv.get("validation_draw_count") != development_count
        or cv.get("folds") != 5
        or not isinstance(reverse, dict)
        or reverse.get("status") != "EVALUATED_RETROSPECTIVE_ONLY"
        or reverse.get("predictive_evidence") is not False
    ):
        raise ValueError("Offline evaluation protocol/safety metadata is invalid.")

    forward_mean = _offline_metric(forward.get("mean_hits_out_of_6"), "forward walk-forward mean")
    forward_baseline = _offline_metric(
        forward.get("uniform_random_expected_hits_out_of_6"), "forward random baseline"
    )
    cv_mean = _offline_metric(cv.get("mean_hits_out_of_6"), "time-ordered CV mean")
    cv_baseline = _offline_metric(
        cv.get("uniform_random_expected_hits_out_of_6"), "CV random baseline"
    )
    reverse_mean = _offline_metric(reverse.get("mean_hits_out_of_6"), "reverse retrospective mean")
    reverse_baseline = _offline_metric(
        reverse.get("uniform_random_expected_hits_out_of_6"), "reverse random baseline"
    )
    if any(abs(value - 0.6) > 1e-6 for value in (
        forward_baseline, cv_baseline, reverse_baseline
    )):
        raise ValueError("Offline 6-of-60 baseline must equal 0.600/6.")

    expression = expected_definition[
        len("Formal DSL definition: score(candidate) = "):-1
    ]
    return {
        "hypothesis_id": hypothesis_id,
        "family": family,
        "template_id": template_id,
        "expression": expression,
        "distinct_score_values": training["distinct_score_values"],
        "score_range": training["score_range"],
        "forward_mean": forward_mean,
        "cv_mean": cv_mean,
        "reverse_mean": reverse_mean,
    }



def format_chronological_walkforward_messages(
    report, run_url="", branch="general-automation-state", title="Tam arşiv kronolojik Walk-Forward"
):
    """Validate and format complete walk-forward, blocked CV, active discovery, and baselines."""
    if (
        not isinstance(report, dict)
        or report.get("status") != "COMPLETED_FULL_HISTORY_CHRONOLOGICAL_WALK_FORWARD"
        or report.get("current_target_excluded_from_scoring") is not True
        or report.get("current_target_numbers_used_for_scoring") is not False
        or report.get("current_target_numbers_exposed") is not False
        or report.get("target_or_future_rows_used") is not False
        or report.get("candidate_selection") != "NONE"
        or report.get("automatic_candidate_selection") is not False
        or report.get("all_pre_target_dates_accounted_for") is not True
    ):
        raise ValueError("Chronological walk-forward report failed its isolation, coverage, or selection guards.")

    target = report.get("active_target_date")
    history_start = report.get("history_start_date")
    history_end = report.get("history_end_date")
    try:
        target_day = date.fromisoformat(target)
        start_day = date.fromisoformat(history_start)
        end_day = date.fromisoformat(history_end)
    except (TypeError, ValueError):
        raise ValueError("Chronological walk-forward dates are invalid.") from None
    if (
        target_day.isoformat() != target
        or start_day.isoformat() != history_start
        or end_day.isoformat() != history_end
        or history_start != "2020-08-02"
        or end_day >= target_day
    ):
        raise ValueError("Chronological walk-forward does not cover the canonical pre-target date range.")

    history_count = report.get("pre_target_history_records")
    test_count = report.get("evaluated_historical_draws")
    initial = report.get("initial_training_draws")
    candidates = report.get("candidate_summaries")
    cv = report.get("time_ordered_cross_validation")
    schedule = report.get("test_schedule")
    active_discovery = report.get("active_target_discovery")
    baseline = report.get("baseline_walk_forward")
    baseline_cv = report.get("baseline_time_ordered_cross_validation")
    candidate_count = report.get("candidate_count")
    if (
        type(history_count) is not int or history_count < 41
        or type(test_count) is not int or test_count < 1
        or type(initial) is not int or initial != 40
        or initial + test_count != history_count
        or not isinstance(candidates, list)
        or type(candidate_count) is not int or candidate_count != len(candidates)
        or not isinstance(schedule, list) or len(schedule) != test_count
        or not isinstance(cv, dict)
        or cv.get("independent_confirmation") is not False
        or cv.get("evaluated_draw_count") != test_count
        or not isinstance(active_discovery, dict)
        or active_discovery.get("status") != "COMPLETED_EXPLORATORY_ONLY"
        or active_discovery.get("training_draw_count") != history_count
        or active_discovery.get("training_start_date") != history_start
        or active_discovery.get("training_end_date") != history_end
        or active_discovery.get("target_numbers_used") is not False
        or active_discovery.get("target_or_future_rows_used") is not False
        or active_discovery.get("candidate_selection") != "NONE"
        or active_discovery.get("automatic_candidate_selection") is not False
        or not isinstance(active_discovery.get("candidates"), list)
        or active_discovery.get("candidate_count") != len(active_discovery["candidates"])
        or not isinstance(baseline, dict)
        or baseline.get("evaluated_draws") != test_count
        or baseline.get("first_test_date") != report.get("first_test_date")
        or baseline.get("last_test_date") != report.get("last_test_date")
        or not isinstance(baseline.get("baselines"), dict)
        or not isinstance(baseline_cv, dict)
        or baseline_cv.get("evaluated_draws") != test_count
        or baseline_cv.get("random_uniform_expected_hits_out_of_6") != 0.6
        or not isinstance(baseline_cv.get("baselines"), dict)
    ):
        raise ValueError("Chronological walk-forward counts or discovery/baseline metadata are invalid.")

    if (
        schedule[0].get("test_date") != report.get("first_test_date")
        or schedule[-1].get("test_date") != report.get("last_test_date")
        or schedule[-1].get("test_date") != history_end
    ):
        raise ValueError("Chronological test schedule does not match its reported endpoints.")
    previous_test_date = None
    for index, item in enumerate(schedule):
        if not isinstance(item, dict):
            raise ValueError("Chronological test schedule contains a malformed row.")
        try:
            test_day = date.fromisoformat(item.get("test_date"))
            training_end = date.fromisoformat(item.get("training_end_date"))
            training_start = date.fromisoformat(item.get("training_start_date"))
        except (TypeError, ValueError):
            raise ValueError("Chronological test schedule contains an invalid date.") from None
        if (
            test_day.isoformat() != item["test_date"]
            or training_end.isoformat() != item["training_end_date"]
            or training_start.isoformat() != item["training_start_date"]
            or item.get("training_draw_count") != initial + index
            or item.get("training_start_date") != history_start
            or training_end >= test_day
            or test_day >= target_day
            or (previous_test_date is not None and test_day <= previous_test_date)
            or (index > 0 and item.get("training_end_date") != previous_test_date.isoformat())
            or type(item.get("candidate_count")) is not int
            or item["candidate_count"] < 0
            or type(item.get("cv_fold")) is not int
            or not 1 <= item["cv_fold"] <= len(cv.get("folds", []))
        ):
            raise ValueError("Chronological test schedule failed its expanding-prefix checks.")
        previous_test_date = test_day

    folds = cv.get("folds")
    if not isinstance(folds, list) or len(folds) < 2:
        raise ValueError("Chronological CV fold summary is missing.")
    if (
        sum(item.get("validation_draw_count", 0) for item in folds if isinstance(item, dict)) != test_count
        or any(
            not isinstance(item, dict)
            or type(item.get("validation_draw_count")) is not int
            or item["validation_draw_count"] < 1
            or type(item.get("candidate_count")) is not int
            or item["candidate_count"] < 0
            for item in folds
        )
    ):
        raise ValueError("Chronological CV folds do not cover all walk-forward test draws.")

    candidate_by_id = {}
    for item in candidates:
        cv_items = item.get("time_ordered_cross_validation") if isinstance(item, dict) else None
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("template_id"), str)
            or not isinstance(item.get("family"), str)
            or type(item.get("evaluated_draw_count")) is not int
            or not 1 <= item["evaluated_draw_count"] <= test_count
            or type(item.get("mean_hits_out_of_6")) not in {int, float}
            or not math.isfinite(float(item["mean_hits_out_of_6"]))
            or not 0 <= item["mean_hits_out_of_6"] <= 6
            or not isinstance(cv_items, list)
            or len(cv_items) != len(folds)
        ):
            raise ValueError("Chronological candidate summary is malformed.")
        if item["template_id"] in candidate_by_id:
            raise ValueError("Chronological candidate summary contains duplicate templates.")
        candidate_by_id[item["template_id"]] = item

    active_candidates = active_discovery["candidates"]
    active_by_id = {}
    for item in active_candidates:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("template_id"), str)
            or not isinstance(item.get("family"), str)
            or item.get("training_draw_count") != history_count
            or item.get("validation_data_used") is not False
            or item.get("target_data_used") is not False
            or type(item.get("distinct_score_values")) is not int
            or not 2 <= item["distinct_score_values"] <= 60
            or type(item.get("score_range")) not in {int, float}
            or not math.isfinite(float(item["score_range"]))
            or item["score_range"] <= 0
        ):
            raise ValueError("Active-target discovery candidate is malformed.")
        if item["template_id"] in active_by_id:
            raise ValueError("Active-target discovery contains duplicate templates.")
        active_by_id[item["template_id"]] = item

    baseline_methods = ("frequency_top6", "frequency_bottom6", "adjacent_draw_overlap")
    baseline_lines = []
    baseline_cv_lines = []
    for name in baseline_methods:
        for source, output, title_text in (
            (baseline["baselines"], baseline_lines, "walk-forward"),
            (baseline_cv["baselines"], baseline_cv_lines, "blocked CV"),
        ):
            item = source.get(name)
            if (
                not isinstance(item, dict)
                or item.get("evaluated_draws") != test_count
                or type(item.get("mean_hits_out_of_6")) not in {int, float}
                or not math.isfinite(float(item["mean_hits_out_of_6"]))
            ):
                raise ValueError("Baseline " + title_text + " results are incomplete.")
            output.append(f"- {name}: {item['mean_hits_out_of_6']:.3f}/6")

    candidate_lines = []
    for template_id in sorted(set(candidate_by_id) | set(active_by_id)):
        historical = candidate_by_id.get(template_id)
        active = active_by_id.get(template_id)
        source = historical or active
        family = source["family"]
        if historical:
            result_text = (
                f"{historical['mean_hits_out_of_6']:.3f}/6, "
                f"{historical['evaluated_draw_count']} test"
            )
            cv_values = []
            for fold_item in historical["time_ordered_cross_validation"]:
                if (
                    not isinstance(fold_item, dict)
                    or type(fold_item.get("evaluated_draw_count")) is not int
                    or fold_item["evaluated_draw_count"] < 0
                ):
                    raise ValueError("Chronological candidate CV fold is malformed.")
                mean = fold_item.get("mean_hits_out_of_6")
                if fold_item["evaluated_draw_count"] == 0:
                    if mean is not None:
                        raise ValueError("Empty candidate CV fold contains a score.")
                    cv_values.append("-")
                else:
                    if type(mean) not in {int, float} or not math.isfinite(float(mean)):
                        raise ValueError("Candidate CV fold metric is invalid.")
                    cv_values.append(f"{mean:.2f}")
            result_text += "; CV=" + "/".join(cv_values)
        else:
            result_text = "historical walk-forward result unavailable"
        active_text = "active-target discovery" if active else "not eligible in final training prefix"
        candidate_lines.append(f"- {family} / {template_id}: {result_text}; {active_text}")

    if (
        type(active_discovery.get("candidate_count")) is not int
        or active_discovery["candidate_count"] != len(active_candidates)
    ):
        raise ValueError("Active-target candidate count is inconsistent.")

    lines = [
        f"✅ GENERAL: {title}",
        f"Aktif hedef: {target}",
        "Hedef izolasyonu: BAŞARILI",
        f"Hedef öncesi arşiv: {history_count} çekiliş ({history_start} → {history_end})",
        f"İlk eğitim penceresi: {initial} çekiliş",
        f"Tarih bazlı test sayısı: {test_count}",
        f"Test aralığı: {report.get('first_test_date')} → {report.get('last_test_date')}",
        (
            f"Aktif hedef için son keşif: {len(active_candidates)} aday, "
            f"{history_count} geçmiş çekiliş kullanıldı; hedef sayıları kullanılmadı."
        ),
        f"Tarihsel olarak test edilen formül şablonu: {len(candidate_by_id)}",
        "Tarih başına eğitim yalnızca o tarihten önceki tüm çekilişleri içerir.",
        "Walk-forward karşılaştırma baselineleri:",
        *baseline_lines,
        f"Teorik rastgele referans: {baseline_cv['random_uniform_expected_hits_out_of_6']:.3f}/6",
        "Bloklu kronolojik CV baselineleri:",
        *baseline_cv_lines,
        "Formül şablonlarının tarihsel sonuçları (CV bloklarıyla):",
        *candidate_lines,
        (
            f"Aday CV: {len(folds)} kronolojik blok; her blokta aday uygunluğu yalnızca blok öncesi "
            "eğitimle belirlendi. Bloklar aynı arşivden gelir, bağımsız ikinci doğrulama değildir."
        ),
        "Otomatik formül seçimi/terfisi: YOK. Sonuçlar keşif amaçlıdır; başarı garantisi değildir.",
    ]
    if run_url:
        lines.append("GitHub: " + run_url)
    message = "\n".join(lines)
    if len(message) > 3900:
        raise ValueError("Chronological Telegram summary exceeds the safe single-message limit.")
    return [message]

def format_offline_research_messages(report, run_url="", branch="general-automation-state", title="Çevrimdışı matematiksel keşif"):
    """Format offline GENERAL discoveries without exposing draw or predicted-number values."""
    if not isinstance(report, dict) or report.get("status") != "COMPLETED_EXPLORATORY_ONLY":
        raise ValueError("A completed offline exploratory report is required.")
    for key in (
        "target_numbers_exposed", "target_or_future_rows_used",
        "sealed_holdout_used", "method_registry_modified",
        "automatic_candidate_selection",
    ):
        if report.get(key) is not False:
            raise ValueError("Offline report failed the " + key + " safety check.")
    if report.get("candidate_selection") != "NONE":
        raise ValueError("Offline report must not select a winning candidate.")
    target_date = report.get("target_date")
    try:
        target_day = date.fromisoformat(target_date)
    except (TypeError, ValueError):
        raise ValueError("Offline isolated target date is invalid.") from None
    if target_day.isoformat() != target_date:
        raise ValueError("Offline isolated target date is not canonical.")

    training_count = report.get("training_draw_count")
    development_count = report.get("development_draw_count")
    candidates = report.get("candidates")
    if (
        type(training_count) is not int or training_count < 40
        or type(development_count) is not int or development_count < 5
        or not isinstance(candidates, list)
        or not candidates
        or report.get("candidate_count") != len(candidates)
        or report.get("development_interval_is_confirmatory") is not False
    ):
        raise ValueError("Offline training/development counts or candidate list are invalid.")
    checked = [
        _validate_offline_candidate(item, training_count, development_count)
        for item in candidates
    ]
    ids = [item["hypothesis_id"] for item in checked]
    if len(ids) != len(set(ids)):
        raise ValueError("Offline report contains duplicate hypothesis identifiers.")

    common = [
        f"Hedef tarihi: {target_date} (çekiliş sayıları gizli)",
        f"Eğitim: {training_count} çekiliş | geliştirme: {development_count} yeni çekiliş",
        "Aday tanımları yalnızca eğitim ön ekiyle üretildi ve puan çeşitliliği açısından tarandı.",
        "İleri değerlendirme: walk-forward + 5 katlı zaman sıralı CV.",
        "Ters değerlendirme: yalnızca retrospektif stres testi; tahmin kanıtı değildir.",
        "Rastgele 6/60 referansı: 0.600/6.",
        "Otomatik kazanan/formül seçimi: YOK | Method registry değişikliği: YOK.",
        "Geliştirme aralığı keşif amaçlı tüketilmiştir; bağımsız doğrulama değildir.",
    ]
    link = f"GitHub Actions: {run_url}" if run_url else ""
    overview = (
        f"✅ GENERAL — ÇEVRİMDIŞI MATEMATİKSEL KEŞİF | {title}\n"
        + "\n".join(common)
        + f"\nGeçerli aday: {len(checked)} | Hedef izolasyonu: BAŞARILI"
        + (f"\nDal: {branch}" if branch else "")
        + (f"\n{link}" if link else "")
    )
    if len(overview) > 3800:
        raise ValueError("Offline overview exceeds the Telegram safe message limit.")
    messages = [overview]

    def append_bounded_messages(lines):
        if not lines:
            return
        heading = lines[0]
        if len(heading) > 3800:
            raise ValueError("Offline report heading exceeds the Telegram safe message limit.")
        chunks = []
        current = [heading]
        for line in lines[1:]:
            if len(line) > 3800:
                raise ValueError("A single offline report line exceeds the Telegram safe message limit.")
            candidate_message = "\n".join(current + [line])
            if len(candidate_message) > 3800:
                chunks.append("\n".join(current))
                continued_heading = heading + " (devam)"
                current = [continued_heading, line]
                if len("\n".join(current)) > 3800:
                    raise ValueError("Offline report line cannot fit with its continuation heading.")
            else:
                current.append(line)
        if current:
            chunks.append("\n".join(current))
        if any(len(message) > 3800 for message in chunks):
            raise ValueError("Offline report pagination exceeded the Telegram safe message limit.")
        messages.extend(chunks)
    for family in ("A→B→C", "A→T", "MOD5→T"):
        family_candidates = [item for item in checked if item["family"] == family]
        if not family_candidates:
            continue
        lines = [f"GENERAL — {family} | {len(family_candidates)} eğitim-temelli aday"]
        for item in family_candidates:
            lines.extend([
                f"{item['hypothesis_id']} · {item['template_id']}",
                "DSL: " + item["expression"],
                (
                    f"Eğitim sinyali: {item['distinct_score_values']} farklı skor "
                    f"(aralık {item['score_range']})"
                ),
                (
                    f"İleri walk-forward: {item['forward_mean']:.3f}/6 | "
                    f"5-kat CV: {item['cv_mean']:.3f}/6 | "
                    f"Ters retrospektif: {item['reverse_mean']:.3f}/6"
                ),
            ])
        lines.append("Bulgular deneysel özettir; formül onayı veya tahmin garantisi değildir.")
        if branch:
            lines.append("Dal: " + branch)
        if link:
            lines.append(link)
        append_bounded_messages(lines)
    return messages




def _format_symbolic_parameter(value):
    if isinstance(value, str):
        if (
            not value
            or not value.isascii()
            or not value.isdigit()
            or (len(value) > 1 and value.startswith("0"))
        ):
            raise ValueError("Target-independent arbitrary-precision parameter is not canonical.")
        return value
    if type(value) not in {int, float} or not math.isfinite(float(value)):
        raise ValueError("Target-independent formula parameter is not finite.")
    if float(value).is_integer():
        return str(int(value))
    return format(float(value), ".17g")


def _target_independent_formula_description(candidate):
    family = candidate["family"]
    parameters = candidate["parameters"]
    scale = _format_symbolic_parameter(parameters["scale"])
    weight_key = "distance_weight" if family == "distance_kernel" else "age_weight"
    weight = _format_symbolic_parameter(parameters[weight_key])
    distance = "abs(v-c)"
    if family == "distance_kernel":
        return f"SUM 1/({weight}*{distance}+{scale})"
    if family == "recency_distance_kernel":
        return f"SUM 1/(({distance}+1)*({weight}*age+{scale}))"
    if family == "age_additive_distance_kernel":
        return f"SUM 1/({distance}+{weight}*age+{scale})"
    raise ValueError("Unknown target-independent symbolic formula family.")


def format_target_independent_research_messages(
    report, run_url="", branch="general-automation-state",
    title="Hedef bağımsız sembolik araştırma",
):
    """Format number-safe target-independent symbolic research aggregates."""
    required_false = (
        "candidate_generation_used_archive_values",
        "target_values_exposed_to_candidate_generation",
        "target_or_future_rows_used_for_candidate_generation",
        "automatic_candidate_selection",
        "method_registry_modified",
        "sealed_holdout_used",
        "predictive_evidence",
        "independent_confirmation",
        "future_draw_validation_performed",
        "active_target_numbers_used_for_scoring",
        "active_target_numbers_exposed_to_candidate_generation",
    )
    from general_target_independent_research import (
        CATALOGUE_VERSION,
        VERSION,
        _validate_candidate_record,
    )
    required_report_keys = {
        "schema_version", "runner_version", "status", "catalogue_version",
        "candidate_index_start", "candidate_index_end_exclusive",
        "candidate_count", "total_candidates_tested", "catalogue_capacity",
        "archive_sha256", "history_draw_count", "history_start_date", "history_end_date",
        "test_start_date", "test_end_date", "isolated_target_date",
        "test_draw_count", "random_baseline",
        "candidate_generation_used_archive_values",
        "target_values_exposed_to_candidate_generation",
        "target_or_future_rows_used_for_candidate_generation",
        "active_target_excluded_from_scoring",
        "active_target_numbers_used_for_scoring",
        "active_target_numbers_exposed_to_candidate_generation",
        "candidate_selection", "automatic_candidate_selection",
        "method_registry_modified", "sealed_holdout_used",
        "predictive_evidence", "independent_confirmation",
        "future_draw_validation_performed", "prospective_tracking_candidate_count",
        "candidates", "interpretation",
    }
    if (
        not isinstance(report, dict)
        or set(report) != required_report_keys
        or type(report.get("schema_version")) is not int
        or report.get("schema_version") != 1
        or report.get("runner_version") != VERSION
        or report.get("catalogue_version") != CATALOGUE_VERSION
        or report.get("status") != "COMPLETED_TARGET_INDEPENDENT_EXPLORATION"
        or report.get("candidate_selection") != "NONE"
        or report.get("random_baseline") != 0.6
        or type(report.get("candidate_count")) is not int
        or report["candidate_count"] < 1
        or not isinstance(report.get("candidates"), list)
        or report["candidate_count"] != len(report["candidates"])
        or report.get("catalogue_capacity") != "UNBOUNDED"
        or report.get("total_candidates_tested") != report.get("candidate_index_end_exclusive")
        or not isinstance(report.get("interpretation"), str)
    ):
        raise ValueError("Target-independent research report failed its schema contract.")
    for key in required_false:
        if report.get(key) is not False:
            raise ValueError("Target-independent report failed the " + key + " safety check.")
    def canonical_report_day(field):
        value = report.get(field)
        if not isinstance(value, str):
            raise ValueError("Target-independent report has invalid " + field + ".")
        try:
            parsed = date.fromisoformat(value)
        except ValueError:
            raise ValueError("Target-independent report has invalid " + field + ".") from None
        if parsed.isoformat() != value:
            raise ValueError("Target-independent report has non-canonical " + field + ".")
        return parsed

    history_start = canonical_report_day("history_start_date")
    history_end = canonical_report_day("history_end_date")
    test_start = canonical_report_day("test_start_date")
    test_end = canonical_report_day("test_end_date")
    isolated_target = canonical_report_day("isolated_target_date")
    if (
        report.get("active_target_excluded_from_scoring") is not True
        or not history_start <= test_start <= test_end == history_end < isolated_target
    ):
        raise ValueError("Target-independent report did not exclude the isolated target from scoring.")
    if (
        type(report.get("history_draw_count")) is not int
        or report["history_draw_count"] < 45
        or type(report.get("test_draw_count")) is not int
        or report["test_draw_count"] not in {report["history_draw_count"] - 40, min(30, report["history_draw_count"] - 40)}
        or not isinstance(report.get("archive_sha256"), str)
        or not re.fullmatch(r"[0-9a-f]{64}", report["archive_sha256"])
    ):
        raise ValueError("Target-independent report has invalid test-window metadata or archive digest.")
    if (
        type(report.get("candidate_index_start")) is not int
        or type(report.get("candidate_index_end_exclusive")) is not int
        or report["candidate_index_start"] < 0
        or report["candidate_index_end_exclusive"] <= report["candidate_index_start"]
        or report["candidate_index_end_exclusive"] - report["candidate_index_start"] != report["candidate_count"]
        or type(report.get("prospective_tracking_candidate_count")) is not int
        or report["prospective_tracking_candidate_count"] != report["candidate_count"]
    ):
        raise ValueError("Target-independent catalogue cursor or screening count is invalid.")
    checked = [_validate_candidate_record(item) for item in report["candidates"]]
    indices = [item["catalogue_index"] for item in checked]
    if indices != list(range(report["candidate_index_start"], report["candidate_index_end_exclusive"])):
        raise ValueError("Target-independent report candidate sequence is not contiguous.")
    if any(
        item["discovery_target_date"] != report["isolated_target_date"]
        or item["discovery_window_start_date"] != report["history_start_date"]
        or item["discovery_window_end_date"] != report["history_end_date"]
        or item["discovery_window_draw_count"] != report["history_draw_count"]
        or item["walk_forward"]["validation_draw_count"] != report["test_draw_count"]
        or item["time_ordered_cross_validation"]["validation_draw_count"] != report["test_draw_count"]
        for item in checked
    ):
        raise ValueError("Target-independent candidates do not share the exact report discovery window.")
    if report["prospective_tracking_candidate_count"] != len(checked):
        raise ValueError("Every target-independent candidate must be retained for prospective tracking.")
    header = [
        "✅ GENERAL — HEDEF BAĞIMSIZ FORMÜL ARAŞTIRMASI",
        f"Durum: Sembolik araştırma turu tamamlandı | {len(checked)} yeni aday test edildi.",
        f"Açık uçlu katalog: {report['candidate_index_end_exclusive']:,} aday değerlendirildi; önceden tanımlı toplam kapasite yok.",
        f"Tarihsel değerlendirme: {report.get('test_draw_count')} kronolojik çekiliş, son test {report.get('test_end_date')} | İzole gün {report.get('isolated_target_date')} puanlamaya alınmadı | Rastgele 6/60: 0.600/6.",
        "Formül üretimi arşiv sayılarından bağımsızdır; her formül açık uçlu parametre eşlemesinden türetilmiştir.",
        "Geçmiş walk-forward sonuçları keşif amaçlı karşılaştırmadır. Aynı tarihsel aralık formüller arasında yeniden kullanılmıştır; bağımsız holdout değildir.",
        "Gelecek çekiliş doğrulaması yapılmadı. Başarı, tahmin üstünlüğü veya 6/6 kanıtı iddia edilmiyor.",
        f"İleriye dönük takip: Bu turda test edilen {report['prospective_tracking_candidate_count']} adayın tamamı sonraki güvenli geçişte kaydedilecek.",
        "Nihai kazanan seçimi/otomatik terfi: YOK | Method Registry değişikliği: YOK.",
        "",
        "Bu turda test edilen adaylar (sıralama değildir):",
    ]
    footer = []
    if branch:
        footer.append("Dal: " + branch)
    if run_url:
        footer.append("GitHub Actions: " + run_url)

    candidate_lines = []
    for item in checked:
        metrics = item["walk_forward"]
        cv = item["time_ordered_cross_validation"]
        formula = _target_independent_formula_description(item)
        candidate_lines.append(
            f"{item['candidate_id']} · {item['family']} · Skor(c)={formula} · "
            f"walk-forward {metrics['mean_hits_out_of_6']:.3f}/6 "
            f"(SE {metrics['standard_error_of_mean_hits']:.3f}) · "
            f"5-kat CV {cv['mean_hits_out_of_6']:.3f}/6 · "
            f"6/6: {metrics['six_hit_count']} · test: {metrics['validation_draw_count']}"
        )

    messages = []
    current = list(header)
    current_count = 0

    def finalize(lines):
        message = "\\n".join(lines + footer)
        if len(message) > 3800:
            raise ValueError("A target-independent Telegram page exceeds the safe message limit.")
        messages.append(message)

    for line in candidate_lines:
        proposed = current + [line]
        if len("\\n".join(proposed + footer)) <= 3800:
            current = proposed
            current_count += 1
            continue
        if current_count == 0:
            raise ValueError("A target-independent formula line cannot fit in a Telegram page.")
        finalize(current)
        current = [
            "✅ GENERAL — HEDEF BAĞIMSIZ FORMÜL ARAŞTIRMASI (devam)",
            f"Açık uçlu katalog: {report['candidate_index_end_exclusive']:,} aday değerlendirildi; önceden tanımlı toplam kapasite yok.",
            "Önceki ve bu sayfadaki sonuçlar keşif amaçlıdır; bağımsız holdout veya başarı kanıtı değildir.",
            "Bu turda test edilen adaylar (sıralama değildir):",
            line,
        ]
        current_count = 1
        if len("\\n".join(current + footer)) > 3800:
            raise ValueError("A target-independent continuation page exceeds the safe message limit.")
    finalize(current)
    return messages



def format_forward_formula_tracking_messages(
    report, run_url="", branch="general-automation-state",
    title="İleriye dönük formül ölçümü",
):
    """Format safe prospective formula metrics; never expose draw/prediction values."""
    required = {
        "schema_version", "purpose", "status", "active_target_date",
        "activation_target_date", "updated", "registered_formula_count",
        "skipped_out_of_order_candidate_count", "tracked_formula_count",
        "new_forward_draw_evaluations",
        "reverse_formulas_tracked", "formula_summaries",
        "notification_recommended", "target_numbers_stored",
        "predicted_numbers_stored", "target_values_sent_to_model",
        "tracking_results_added_to_model_context", "predictive_claim",
        "method_registry_modified",
    }
    if not isinstance(report, dict) or set(report) != required:
        raise ValueError("Forward formula-tracking report schema is invalid.")
    if (
        type(report.get("schema_version")) is not int
        or report.get("schema_version") != 1
        or report.get("purpose") != "APPEND_ONLY_PROSPECTIVE_FORWARD_FORMULA_MONITORING"
        or report.get("status") != "UPDATED"
        or report.get("updated") is not True
        or report.get("reverse_formulas_tracked") != 0
        or report.get("target_numbers_stored") is not False
        or report.get("predicted_numbers_stored") is not False
        or report.get("target_values_sent_to_model") is not False
        or report.get("tracking_results_added_to_model_context") is not False
        or report.get("predictive_claim") is not False
        or report.get("method_registry_modified") is not False
    ):
        raise ValueError("Forward formula-tracking safety contract is invalid.")

    def canonical_day(value, field):
        if not isinstance(value, str):
            raise ValueError(field + " is invalid.")
        try:
            parsed = date.fromisoformat(value)
        except ValueError:
            raise ValueError(field + " is invalid.") from None
        if parsed.isoformat() != value:
            raise ValueError(field + " is invalid.")
        return parsed

    active_target = canonical_day(report["active_target_date"], "active target date")
    activation_target = canonical_day(report["activation_target_date"], "tracking activation date")
    if activation_target > active_target:
        raise ValueError("Forward formula-tracking activation is after the active target.")
    for field in (
        "registered_formula_count", "skipped_out_of_order_candidate_count",
        "tracked_formula_count", "new_forward_draw_evaluations",
    ):
        if type(report[field]) is not int or report[field] < 0:
            raise ValueError(field + " is invalid.")
    summaries = report["formula_summaries"]
    if (
        not isinstance(summaries, list)
        or report["tracked_formula_count"] != len(summaries)
        or report["registered_formula_count"] > len(summaries)
    ):
        raise ValueError("Forward formula summary counts are inconsistent.")
    if report["notification_recommended"] is not True:
        raise ValueError("Forward formula-tracking report has no new result to notify.")
    expected_summary_keys = {
        "formula_id", "source", "source_entry_id", "discovery_target_date",
        "registration_date", "pre_registration_evaluation_count",
        "evaluation_count", "newly_registered_this_run",
        "new_evaluations_this_run", "first_evaluated_date", "last_evaluated_date",
        "mean_hits_out_of_6", "uniform_random_expected_hits_out_of_6",
        "mean_minus_random_baseline", "hit_distribution",
    }
    seen_ids = set()
    new_eval_sum = 0
    safe_summaries = []
    for item in summaries:
        if not isinstance(item, dict) or set(item) != expected_summary_keys:
            raise ValueError("Forward formula summary schema is invalid.")
        formula_id = item["formula_id"]
        if not isinstance(formula_id, str) or not re.fullmatch(r"[0-9a-f]{64}", formula_id):
            raise ValueError("Forward formula identifier is invalid.")
        if formula_id in seen_ids:
            raise ValueError("Forward formula identifiers must be unique.")
        seen_ids.add(formula_id)
        if item["source"] not in {
            "GENERAL/open-research",
            "GENERAL/target-independent-symbolic-discovery",
        }:
            raise ValueError("Forward formula source provenance is invalid.")
        if type(item["source_entry_id"]) is not int or item["source_entry_id"] < 1:
            raise ValueError("Forward formula source identifier is invalid.")
        discovery_day = canonical_day(item["discovery_target_date"], "formula discovery date")
        registration_day = canonical_day(item["registration_date"], "formula registration date")
        if registration_day < discovery_day:
            raise ValueError("Forward formula registration date predates discovery.")
        pre_registration_count = item["pre_registration_evaluation_count"]
        if type(pre_registration_count) is not int or pre_registration_count < 0:
            raise ValueError("Pre-registration evaluation count is invalid.")
        count = item["evaluation_count"]
        new_count = item["new_evaluations_this_run"]
        if type(count) is not int or count < 0 or type(new_count) is not int or not 0 <= new_count <= count:
            raise ValueError("Forward formula evaluation counts are invalid.")
        if item["uniform_random_expected_hits_out_of_6"] != 0.6:
            raise ValueError("Forward formula random baseline is invalid.")
        if type(item["newly_registered_this_run"]) is not bool:
            raise ValueError("Forward formula registration flag is invalid.")
        if item["newly_registered_this_run"] and (
            count != 0
            or new_count != 0
            or registration_day < active_target
        ):
            raise ValueError(
                "A newly registered formula must be untested and registered no earlier than the active archive target."
            )
        distribution = item["hit_distribution"]
        if (
            not isinstance(distribution, dict)
            or set(distribution) != {str(value) for value in range(7)}
            or any(type(distribution[str(value)]) is not int or distribution[str(value)] < 0 for value in range(7))
            or sum(distribution.values()) != count
        ):
            raise ValueError("Forward formula hit distribution is invalid.")
        mean = item["mean_hits_out_of_6"]
        delta = item["mean_minus_random_baseline"]
        if count == 0:
            if mean is not None or delta is not None or item["first_evaluated_date"] is not None or item["last_evaluated_date"] is not None:
                raise ValueError("Untested formula must not contain invented performance metrics.")
        else:
            if (
                isinstance(mean, bool) or not isinstance(mean, (int, float))
                or not math.isfinite(mean) or not 0 <= mean <= 6
                or isinstance(delta, bool) or not isinstance(delta, (int, float))
                or not math.isfinite(delta) or abs(delta - (mean - 0.6)) > 0.00001
            ):
                raise ValueError("Forward formula aggregate metric is invalid.")
            first_day = canonical_day(item["first_evaluated_date"], "first evaluation date")
            last_day = canonical_day(item["last_evaluated_date"], "last evaluation date")
            if not (discovery_day <= registration_day < first_day <= last_day <= active_target):
                raise ValueError("Forward formula evaluation dates violate registration chronology.")
        if count > 0:
            distribution_mean = sum(
                value * distribution[str(value)] for value in range(7)
            ) / count
            if abs(mean - distribution_mean) > 0.00001:
                raise ValueError("Forward formula mean does not match its hit distribution.")
        new_eval_sum += new_count
        safe_summaries.append(item)
    new_registration_sum = sum(item["newly_registered_this_run"] for item in safe_summaries)
    if (
        new_eval_sum != report["new_forward_draw_evaluations"]
        or new_registration_sum != report["registered_formula_count"]
    ):
        raise ValueError("Forward formula new-result totals are inconsistent.")
    notified_summaries = [
        item for item in safe_summaries
        if item["newly_registered_this_run"] or item["new_evaluations_this_run"] > 0
    ]
    if not notified_summaries:
        raise ValueError("Forward formula-tracking report has nothing new to report.")

    chunks = [notified_summaries[index:index + 5] for index in range(0, len(notified_summaries), 5)]
    messages = []
    for chunk_index, chunk in enumerate(chunks):
        lines = [
            "📊 GENERAL: " + title,
            "Hedef tarihi: " + report["active_target_date"],
            "Yeni formül kaydı: " + str(report["registered_formula_count"]),
            "Sıra dışı gecikmiş aday (eklenmedi): " + str(report["skipped_out_of_order_candidate_count"]),
            "Yeni ileriye dönük test: " + str(report["new_forward_draw_evaluations"]),
            "Takipteki formül: " + str(report["tracked_formula_count"]),
        ]
        for item in chunk:
            lines.append("")
            lines.append("Formül kimliği: " + item["formula_id"][:12])
            lines.append("Kaynak: " + item["source"])
            lines.append("Keşif hedefi: " + item["discovery_target_date"])
            lines.append("Kayıt tarihi (UTC): " + item["registration_date"])
            if item["pre_registration_evaluation_count"] > 0:
                lines.append(
                    "Kayıt öncesi arşiv tekrarı (prospektif kanıt sayılmadı): "
                    + str(item["pre_registration_evaluation_count"])
                )
            if item["evaluation_count"] == 0:
                lines.append("Prospektif test henüz yok; sonraki kayıt-sonrası çekiliş bekleniyor.")
            else:
                lines.append(
                    "Test: " + str(item["evaluation_count"])
                    + " (bu çalışmada yeni: " + str(item["new_evaluations_this_run"]) + ")"
                )
                lines.append(
                    "Ortalama isabet: " + f'{item["mean_hits_out_of_6"]:.3f}/6'
                    + " | Rastgele referans: 0.600/6"
                    + " | Fark: " + f'{item["mean_minus_random_baseline"]:+.3f}'
                )
                lines.append(
                    "Test aralığı: " + item["first_evaluated_date"]
                    + " – " + item["last_evaluated_date"]
                )
                lines.append(
                    "İsabet dağılımı (0–6): "
                    + ", ".join(str(value) + ":" + str(item["hit_distribution"][str(value)]) for value in range(7))
                )
        lines.append("")
        lines.append("Ters yön formülleri bu tahmin ölçümüne dahil edilmedi.")
        lines.append("Bu gözlemsel ölçümler bağımsız doğrulama, tahmin üstünlüğü veya formül onayı değildir.")
        if branch:
            lines.append("Dal: " + branch)
        if run_url:
            lines.append("GitHub Actions: " + run_url)
        if len(chunks) > 1:
            lines.append("Bölüm: " + str(chunk_index + 1) + "/" + str(len(chunks)))
        message = "\n".join(lines)
        if len(message) > 3800:
            raise ValueError("A forward formula-tracking Telegram message exceeds the safe length limit.")
        messages.append(message)
    return messages


def format_message(title, status, run_url, branch, kind="status", report=None):
    normalized_status = status.lower()
    basarili = normalized_status == "success"
    atlandi = normalized_status == "skipped"
    status_label = "ATLANDI" if atlandi else "BAŞARILI" if basarili else "BAŞARISIZ"
    status_icon = "⏭" if atlandi else "✅" if basarili else "❌"
    lines = [
        f"{status_icon} {status_label} — GENERAL: {title}",
        f"Sonuç: {status_label}",
        f"Dal: {branch or 'bilinmiyor'}",
    ]
    if atlandi:
        lines.append(
            "Araştırma çalıştırılmadı; global NVIDIA güvenlik kilidi etkin."
        )
    elif not basarili:
        lines.append("Hata ayrıntıları için aşağıdaki GitHub Actions çalıştırmasını aç.")
    elif kind == "candidates" and report:
        lines.append("İleriye dönük kronolojik test — deneysel yöntemler:")
        forward = report.get("forward_walk_forward", {})
        lines.extend(metric_lines(forward.get("baselines") if isinstance(forward, dict) else None))
        lines.append("Durum: Yalnızca deneysel; geçmişteki isabetler tahmin gücünü kanıtlamaz.")
        lines.append("Ters kronolojik sonuçlar yalnızca geriye dönük stres testidir; tahmin kanıtı değildir.")
    elif kind == "walkforward" and report:
        izolasyon = (
            report.get("current_target_excluded_from_scoring") is True
            and report.get("current_target_numbers_used_for_scoring") is False
            and report.get("current_target_numbers_exposed") is False
        )
        lines.append("Hedef çekiliş izolasyonu: " + ("BAŞARILI" if izolasyon else "DOĞRULANAMADI"))
        count = report.get("pre_target_history_records")
        if isinstance(count, int):
            lines.append(f"Hedef öncesi geçmiş kayıt sayısı: {count}")
        regimes = report.get("regimes", {})
        if not isinstance(regimes, dict):
            regimes = {}
        for regime in ("R60",):
            details = regimes.get(regime, {})
            lines.append(regime + " rejimi:")
            if not isinstance(details, dict):
                lines.append("- Rapor bilgisi yok.")
                continue
            pool_size = details.get("number_pool_size")
            random_expected = details.get("random_uniform_expected_hits_out_of_6")
            if (
                isinstance(pool_size, int)
                and not isinstance(pool_size, bool)
                and isinstance(random_expected, (int, float))
                and not isinstance(random_expected, bool)
            ):
                lines.append(
                    f"- Teorik rastgele referans: {random_expected:.3f}/6 "
                    f"(1–{pool_size} sayı havuzu; 36/{pool_size})."
                )
            if details.get("status") == "INSUFFICIENT_PRETARGET_HISTORY":
                lines.append(
                    "- Yetersiz hedef-öncesi geçmiş: "
                    + str(details.get("pre_target_history_records", 0))
                    + " kayıt; gerekli başlangıç penceresi "
                    + str(details.get("minimum_training_draws", "bilinmiyor"))
                    + "."
                )
                continue
            if details.get("status") != "EVALUATED":
                lines.append("- Değerlendirme durumu doğrulanamadı.")
                continue
            lines.append("- İleriye dönük temel yöntemler:")
            forward = details.get("forward_walk_forward", {})
            lines.extend(metric_lines(forward.get("baselines") if isinstance(forward, dict) else None))
            lines.append("- Zaman sıralı çapraz doğrulama:")
            cv = details.get("time_ordered_cross_validation", {})
            lines.extend(metric_lines(cv.get("baselines") if isinstance(cv, dict) else None))
        lines.append("Yalnızca 2 Ağustos 2020 ve sonrası çekilişleri değerlendirildi.")
        lines.append("A->B->C, A->T ve MOD5->T bu temel değerlendirme motorunda uygulanmış değil.")
        lines.append("Ters kronolojik sonuçlar geriye dönük incelemedir; tahmin kanıtı değildir.")
    if run_url:
        lines.extend(["", f"GitHub Actions ayrıntıları: {run_url}"])
    return "\n".join(lines)[:3800]


def _send_message(token, chat_id, message):
    data = urllib.parse.urlencode({
        "chat_id": chat_id,
        "text": message,
        "disable_web_page_preview": "true",
    }).encode()
    request = urllib.request.Request(
        "https://api.telegram.org/bot" + token + "/sendMessage",
        data=data,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            result = json.loads(response.read().decode("utf-8"))
    except Exception:
        raise SystemExit("Telegram raporu gönderilemedi: gönderim isteği tamamlanmadı.") from None
    if (
        not isinstance(result, dict)
        or result.get("ok") is not True
        or not isinstance(result.get("result"), dict)
        or not isinstance(result["result"].get("message_id"), int)
    ):
        raise SystemExit("Telegram raporu gönderilemedi: Telegram teslimatı doğrulamadı.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--title", required=True)
    parser.add_argument("--status", required=True)
    parser.add_argument("--run-url", default="")
    parser.add_argument("--branch", default="")
    parser.add_argument("--kind", choices=["status", "candidates", "walkforward", "research", "offline", "chronological", "forward-tracking", "target-independent"], default="status")
    parser.add_argument("--report-log")
    parser.add_argument(
        "--non-blocking-delivery",
        action="store_true",
        help=(
            "Keep a validated research workflow moving when Telegram delivery fails; "
            "report parsing and safety validation remain fail-closed."
        ),
    )
    args = parser.parse_args()
    if args.non_blocking_delivery and not (
        args.kind in {"offline", "chronological", "forward-tracking", "target-independent"} and args.status.lower() == "success"
    ):
        parser.error(
            "--non-blocking-delivery is only valid for successful offline, chronological, forward-tracking, or target-independent reports."
        )
    report = read_report(args.report_log)
    if args.status.lower() == "success" and args.kind in ("candidates", "walkforward", "research", "offline", "chronological", "forward-tracking", "target-independent") and report is None:
        raise SystemExit("Telegram raporu gönderilemedi: toplu değerlendirme raporu okunamadı.")
    if args.kind == "research" and args.status.lower() == "success":
        messages = format_research_messages(report, args.run_url, args.branch, args.title)
    elif args.kind == "offline" and args.status.lower() == "success":
        messages = format_offline_research_messages(report, args.run_url, args.branch, args.title)
    elif args.kind == "chronological" and args.status.lower() == "success":
        messages = format_chronological_walkforward_messages(report, args.run_url, args.branch, args.title)
    elif args.kind == "forward-tracking" and args.status.lower() == "success":
        messages = format_forward_formula_tracking_messages(report, args.run_url, args.branch, args.title)
    elif args.kind == "target-independent" and args.status.lower() == "success":
        messages = format_target_independent_research_messages(report, args.run_url, args.branch, args.title)
    else:
        messages = [format_message(args.title, args.status, args.run_url, args.branch, args.kind, report)]
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id or not chat_id.lstrip("-").isdigit():
        error = "Telegram raporu gönderilemedi: gerekli secret eksik veya geçersiz."
        if args.non_blocking_delivery:
            print("TELEGRAM DELIVERY WARNING: 0/" + str(len(messages)) + " mesaj gönderildi; " + error)
            return 0
        raise SystemExit(error)
    for index, message in enumerate(messages):
        try:
            _send_message(token, chat_id, message)
        except SystemExit as exc:
            if args.non_blocking_delivery:
                print(
                    "TELEGRAM DELIVERY WARNING: "
                    + str(index) + "/" + str(len(messages))
                    + " mesaj gönderildi; teslimat tamamlanamadı ("
                    + str(exc) + "). Araştırma güvenlik kontrolleri doğrulandığı için devam edebilir."
                )
                return 0
            raise
        if args.kind in {"offline", "forward-tracking"} and index + 1 < len(messages):
            time.sleep(1.1)
    print("TELEGRAM RAPOR TESLİMİ: BAŞARILI (" + str(len(messages)) + " mesaj)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
