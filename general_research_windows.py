"""Leakage-free V3 planner with reusable training history and protected holdouts."""
from __future__ import annotations

import hashlib
import json
from datetime import date
from typing import Any

PARTITION_VERSION = 3
RESEARCH_SCOPE_START = "2020-08-02"
MIN_DISCOVERY_DRAWS = 40
MIN_VALIDATION_DRAWS = 2
MAX_VALIDATION_DRAWS = 30
MIN_PACKAGE_DRAWS = 44


class ResearchWindowError(ValueError):
    pass


def canonical(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def day(value: Any) -> str:
    if not isinstance(value, str):
        raise ResearchWindowError("Date is not text.")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ResearchWindowError("Date is not ISO canonical.") from None
    if parsed.isoformat() != value:
        raise ResearchWindowError("Date is not ISO canonical.")
    return value


def archive_dates(rows):
    if not isinstance(rows, list) or len(rows) < 2:
        raise ResearchWindowError(
            "Archive must contain historical rows and one isolated target."
        )
    values = [day(row.get("date")) for row in rows]
    if any(value < RESEARCH_SCOPE_START for value in values):
        raise ResearchWindowError(
            "Archive contains a pre-2020-08-02 record outside active scope."
        )
    if values != sorted(values) or len(values) != len(set(values)):
        raise ResearchWindowError(
            "Archive chronology is not strictly increasing and unique."
        )
    return values


def legacy_discovery_dates(rows, memory):
    """Recover historical GENERAL discovery dates; these are reusable as training."""
    dates = archive_dates(rows)
    exposed = set()
    if memory is None:
        return exposed
    if not isinstance(memory, dict) or not isinstance(memory.get("entries"), list):
        raise ResearchWindowError("GENERAL memory schema is invalid.")
    for index, entry in enumerate(memory["entries"]):
        if not isinstance(entry, dict):
            raise ResearchWindowError(f"GENERAL memory entry {index + 1} is malformed.")
        # Earlier active targets become historical discovery data on later targets.
        prior_target = entry.get("target_date")
        if prior_target is not None:
            prior_target = day(prior_target)
            if prior_target in dates[:-1]:
                exposed.add(prior_target)
        window = entry.get("discovery_window")
        if not isinstance(window, dict):
            raise ResearchWindowError(
                f"GENERAL memory entry {index + 1} lacks exposure provenance."
            )
        start, end = day(window.get("start_date")), day(window.get("end_date"))
        count = window.get("draw_count")
        if start > end or type(count) is not int or count < 0:
            raise ResearchWindowError("Legacy discovery-window metadata is malformed.")
        matched = {value for value in dates[:-1] if start <= value <= end}
        if len(matched) < count:
            raise ResearchWindowError(
                "A legacy discovery window cannot be reconstructed from the archive."
            )
        exposed.update(matched)

    offline = memory.get("offline_research", {})
    if not isinstance(offline, dict) or not isinstance(offline.get("entries", []), list):
        raise ResearchWindowError("Offline research-memory entries are malformed.")
    for index, entry in enumerate(offline.get("entries", [])):
        if not isinstance(entry, dict):
            raise ResearchWindowError("Offline research-memory entry is malformed.")
        prior_target = entry.get("target_date")
        if prior_target is not None:
            prior_target = day(prior_target)
            if prior_target in dates[:-1]:
                exposed.add(prior_target)
        window = entry.get("discovery_window")
        target = day(entry.get("target_date"))
        if not isinstance(window, dict):
            raise ResearchWindowError(
                f"Offline memory entry {index + 1} lacks discovery provenance."
            )
        start, end = day(window.get("start_date")), day(window.get("end_date"))
        count = window.get("draw_count")
        if start > end or end >= target or type(count) is not int or count < 0:
            raise ResearchWindowError("Offline discovery-window metadata is malformed.")
        matched = {value for value in dates[:-1] if start <= value <= end}
        if len(matched) < count:
            raise ResearchWindowError(
                "An offline discovery window cannot be reconstructed from the archive."
            )
        exposed.update(matched)
    return exposed


def legacy_ledger_discovery_dates(rows, ledger):
    """Recover pre-V3 discovery intervals for reuse, without reclassifying them as holdouts."""
    dates = archive_dates(rows)
    if not isinstance(ledger, dict) or not isinstance(ledger.get("entries"), list):
        raise ResearchWindowError("Evaluation ledger entries are malformed.")
    exposed = set()
    for index, entry in enumerate(ledger["entries"]):
        if not isinstance(entry, dict):
            raise ResearchWindowError("Evaluation ledger entry is malformed.")
        version = entry.get("partition_version", 1)
        if type(version) is not int or version not in {1, 2, 3, 4}:
            raise ResearchWindowError("Evaluation ledger partition version is invalid.")
        target_value = entry.get("target_date")
        if target_value is not None:
            target = day(target_value)
            if target not in dates:
                raise ResearchWindowError(
                    "A sealed-claim target is absent from the canonical archive."
                )
            if target in dates[:-1]:
                # A previous target is ordinary historical data for later targets,
                # but it must never be promoted to a fresh independent HOLDOUT.
                exposed.add(target)
        if version == 3:
            continue
        start_value = entry.get("discovery_start_date")
        end_value = entry.get("discovery_end_date")
        count = entry.get("r60_discovery_count", entry.get("discovery_count"))
        if start_value is None and end_value is None and count is None:
            # Some older V1/V2 ledger entries recorded only directional
            # validation dates. They carry no discovery-range provenance.
            # Their former target/holdout dates are still discovery-only history
            # for later V4 targets, which needs no reconstructed range here.
            continue
        if start_value is None or end_value is None or count is None:
            raise ResearchWindowError("Legacy discovery provenance is incomplete.")
        start = day(start_value)
        end = day(end_value)
        minimum_count = 2 if version == 4 else MIN_DISCOVERY_DRAWS
        if (
            start < RESEARCH_SCOPE_START or start > end or end >= target
            or type(count) is not int or count < minimum_count
        ):
            raise ResearchWindowError(
                f"Legacy sealed claim {index + 1} has incomplete discovery provenance."
            )
        matched = {value for value in dates[:-1] if start <= value <= end}
        if len(matched) < count:
            raise ResearchWindowError(
                "A legacy sealed-claim discovery interval cannot be reconstructed from the archive."
            )
        exposed.update(matched)
    return exposed


def offline_dates(memory):
    if memory is None:
        return set()
    offline = memory.get("offline_research", {})
    if not isinstance(offline, dict):
        raise ResearchWindowError("Offline development ledger is malformed.")
    consumed = offline.get("consumed_development_windows", [])
    if not isinstance(consumed, list):
        raise ResearchWindowError("Offline development ledger is malformed.")
    result = set()
    for item in consumed:
        if not isinstance(item, dict) or not isinstance(item.get("dates", []), list):
            raise ResearchWindowError("Offline development consumption entry is malformed.")
        result.update(day(value) for value in item.get("dates", []))
    return result


def package_status(ledger, exposure):
    states = [
        event["state"] for event in ledger.get("discovery_exposures", [])
        if event.get("kind") == "RESEARCH_PACKAGE_STATUS"
        and event.get("exposure_id") == exposure.get("exposure_id")
    ]
    return states[-1] if states else exposure.get("state", "RESERVED")


def _exposure_records(ledger):
    exposures = ledger.get("discovery_exposures", [])
    if not isinstance(exposures, list):
        raise ResearchWindowError("Exposure ledger malformed.")
    for item in exposures:
        if not isinstance(item, dict):
            raise ResearchWindowError("Exposure item malformed.")
        if item.get("kind") == "RESEARCH_PACKAGE_STATUS":
            continue
        if item.get("kind") not in {"LEGACY_DISCOVERY_RANGES", "RESEARCH_PACKAGE"}:
            raise ResearchWindowError("Unknown exposure type.")
        if item.get("kind") == "RESEARCH_PACKAGE":
            status = package_status(ledger, item)
            if status not in {"RESERVED", "EXPOSED", "CLAIMED", "EVALUATED", "RELEASED"}:
                raise ResearchWindowError("Unknown research-package lifecycle state.")
        else:
            status = "EXPOSED"
        yield item, status


def exposure_dates(ledger):
    """Return every currently locked/exposed package date (audit compatibility)."""
    result = set()
    for item, status in _exposure_records(ledger):
        if status == "RELEASED":
            continue
        if item.get("kind") == "LEGACY_DISCOVERY_RANGES":
            result.update(day(value) for value in item.get("dates", []))
            continue
        result.update(day(value) for value in item.get("discovery_dates", []))
        if status in {"RESERVED", "CLAIMED", "EVALUATED"}:
            result.update(day(value) for value in (
                item.get("validation_dates", []) + item.get("reverse_validation_dates", [])
            ))
    return result


def discovery_exposure_dates(ledger):
    """Dates previously sent as V3 discovery; reusable only in future discovery roles."""
    result = set()
    for item, status in _exposure_records(ledger):
        if item.get("kind") == "LEGACY_DISCOVERY_RANGES":
            result.update(day(value) for value in item.get("dates", []))
        elif status in {"EXPOSED", "CLAIMED", "EVALUATED"}:
            result.update(day(value) for value in item.get("discovery_dates", []))
    return result


def reserved_package_dates(ledger):
    """A RESERVED package is temporarily locked in full until exposure or release."""
    result = set()
    for item, status in _exposure_records(ledger):
        if item.get("kind") == "RESEARCH_PACKAGE" and status == "RESERVED":
            result.update(day(value) for value in item.get("dates", []))
    return result


def protected_package_holdout_dates(ledger):
    """Claimed/evaluated V3 holdouts remain protected; exposed-but-unclaimed holds are released."""
    result = set()
    for item, status in _exposure_records(ledger):
        if item.get("kind") == "RESEARCH_PACKAGE" and status in {"CLAIMED", "EVALUATED"}:
            result.update(day(value) for value in (
                item.get("validation_dates", []) + item.get("reverse_validation_dates", [])
            ))
    return result


def holdout_dates(ledger):
    return {
        day(value)
        for entry in ledger.get("entries", [])
        for field in ("validation_dates", "reverse_validation_dates")
        for value in entry.get(field, [])
    }


def discovery_only_dates(rows, *, ledger, memory):
    """Prior TRAIN/DISCOVERY dates: valid for discovery, forbidden as fresh holdouts."""
    archive = set(archive_dates(rows)[:-1])
    result = (
        legacy_discovery_dates(rows, memory)
        | legacy_ledger_discovery_dates(rows, ledger)
        | discovery_exposure_dates(ledger)
    )
    if not result.issubset(archive):
        raise ResearchWindowError(
            "A previously exposed discovery date is absent from the canonical archive."
        )
    return result


def unavailable_dates(rows, *, ledger, memory, attempts):
    """Return dates that cannot enter either a new discovery or a new holdout."""
    archive = set(archive_dates(rows)[:-1])
    # Reconstruct both historical discovery sources for integrity, but do not
    # classify TRAIN/DISCOVERY rows as permanently consumed.
    discovery_only_dates(rows, ledger=ledger, memory=memory)
    prior = (
        offline_dates(memory)
        | holdout_dates(ledger)
        | reserved_package_dates(ledger)
        | protected_package_holdout_dates(ledger)
    )
    if not prior.issubset(archive):
        raise ResearchWindowError(
            "A previously protected or consumed date is absent from the canonical archive."
        )
    for attempt in attempts:
        package = attempt.get("research_package") if isinstance(attempt, dict) else None
        if isinstance(package, dict):
            for field in ("discovery_dates", "validation_dates", "reverse_validation_dates"):
                prior.update(day(value) for value in package.get(field, []))
    if not prior.issubset(archive):
        raise ResearchWindowError("A scheduler package refers to a missing or target date.")
    return prior


def _blocks(rows, unavailable):
    blocks, current = [], []
    for row in rows:
        if row["date"] in unavailable:
            if current:
                blocks.append(current)
                current = []
        else:
            current.append(row)
    if current:
        blocks.append(current)
    return blocks


def _package(
    segment, *, target, archive_sha256, archive_count, sequence,
    prior, discovery_only, offline_sha,
):
    n = min(MAX_VALIDATION_DRAWS, (len(segment) - MIN_DISCOVERY_DRAWS) // 2)
    if len(segment) < MIN_PACKAGE_DRAWS or n < MIN_VALIDATION_DRAWS:
        raise ResearchWindowError("Package does not meet fixed validation minima.")
    reverse, discovery, forward = segment[:n], segment[n:-n], segment[-n:]
    if len(discovery) < MIN_DISCOVERY_DRAWS:
        raise ResearchWindowError("Discovery minimum not met.")
    dates = {
        "discovery_dates": [row["date"] for row in discovery],
        "validation_dates": [row["date"] for row in forward],
        "reverse_validation_dates": [row["date"] for row in reverse],
    }
    holdouts = set(dates["validation_dates"]) | set(dates["reverse_validation_dates"])
    if holdouts.intersection(discovery_only):
        raise ResearchWindowError(
            "A previously exposed TRAIN/DISCOVERY date cannot be promoted to a fresh holdout."
        )
    all_dates = (
        dates["discovery_dates"] + dates["validation_dates"]
        + dates["reverse_validation_dates"]
    )
    if len(all_dates) != len(set(all_dates)) or set(all_dates) & prior:
        raise ResearchWindowError("Package roles overlap or reuse protected dates.")
    item = {
        "schema_version": 1,
        "partition_version": 3,
        "target_date": target,
        "archive_sha256": archive_sha256,
        "archive_record_count": archive_count,
        "package_sequence": sequence,
        "package_start_date": segment[0]["date"],
        "package_end_date": segment[-1]["date"],
        "discovery_start_date": discovery[0]["date"],
        "discovery_end_date": discovery[-1]["date"],
        "discovery_count": len(discovery),
        "validation_start_date": forward[0]["date"],
        "validation_end_date": forward[-1]["date"],
        "validation_count": len(forward),
        "reverse_validation_start_date": reverse[0]["date"],
        "reverse_validation_end_date": reverse[-1]["date"],
        "reverse_validation_count": len(reverse),
        **dates,
        "dates": sorted(all_dates),
        "previously_unavailable_dates": sorted(prior),
        "previously_unavailable_date_count": len(prior),
        "previously_unavailable_dates_sha256": digest(sorted(prior)),
        "previously_discovery_only_date_count": len(discovery_only),
        "previously_discovery_only_dates_sha256": digest(sorted(discovery_only)),
        "offline_development_memory_sha256": offline_sha,
        "target_numbers_exposed": False,
        "target_in_discovery": False,
        "target_in_validation": False,
        "target_in_reverse_validation": False,
        "directional_validation_windows_disjoint": True,
    }
    item["package_id"] = digest(item)
    return item


def build_research_packages(
    rows, *, archive_sha256, unavailable, discovery_only=None,
    sequence_start=1, offline_memory_sha256=None,
):
    dates = archive_dates(rows)
    if not isinstance(archive_sha256, str) or len(archive_sha256) != 64:
        raise ResearchWindowError("Archive hash is invalid.")
    prior = {day(value) for value in unavailable}
    discovery_only = {day(value) for value in (discovery_only or set())}
    pre_target = set(dates[:-1])
    if not prior.issubset(pre_target) or not discovery_only.issubset(pre_target):
        raise ResearchWindowError("Protected/discovery dates must be pre-target archive dates.")
    if type(sequence_start) is not int or sequence_start < 1:
        raise ResearchWindowError("Package sequence invalid.")
    offline_memory_sha256 = offline_memory_sha256 or digest([])
    if (
        not isinstance(offline_memory_sha256, str)
        or len(offline_memory_sha256) != 64
        or any(ch not in "0123456789abcdef" for ch in offline_memory_sha256)
    ):
        raise ResearchWindowError("Offline memory hash invalid.")

    result, sequence, prior_snapshot = [], sequence_start, set(prior)
    for block in _blocks(rows[:-1], prior):
        count = len(block) // MIN_PACKAGE_DRAWS
        if not count:
            continue
        size, extra = divmod(len(block), count)
        cursor = 0
        for index in range(count):
            width = size + (1 if index < extra else 0)
            segment = block[cursor:cursor + width]
            cursor += width
            if len(segment) > 100:
                raise ResearchWindowError("Package exceeds 100-row bound.")
            n = min(MAX_VALIDATION_DRAWS, (len(segment) - MIN_DISCOVERY_DRAWS) // 2)
            if n < MIN_VALIDATION_DRAWS:
                continue
            holdout_dates = (
                {row["date"] for row in segment[:n]}
                | {row["date"] for row in segment[-n:]}
            )
            # Discovery rows may be reused as training; holdout rows may not.
            if holdout_dates.intersection(discovery_only):
                continue
            item = _package(
                segment,
                target=dates[-1],
                archive_sha256=archive_sha256,
                archive_count=len(rows),
                sequence=sequence,
                prior=prior_snapshot,
                discovery_only=discovery_only,
                offline_sha=offline_memory_sha256,
            )
            result.append(item)
            # Keep packages within one active target disjoint. On later targets,
            # their discovery rows become reusable TRAIN history; only their
            # sealed holdouts remain protected by the append-only ledger.
            prior_snapshot.update(item["dates"])
            sequence += 1
    return result


def validate_package(
    package, rows, *, archive_sha256, unavailable, discovery_only=None,
):
    dates = archive_dates(rows)
    if package.get("partition_version") != 3 or package.get("target_date") != dates[-1]:
        raise ResearchWindowError("V3 package target/version mismatch.")
    if package.get("archive_sha256") != archive_sha256 or package.get("archive_record_count") != len(rows):
        raise ResearchWindowError("V3 package archive binding mismatch.")
    if any(package.get(flag) is not False for flag in (
        "target_numbers_exposed", "target_in_discovery",
        "target_in_validation", "target_in_reverse_validation",
    )):
        raise ResearchWindowError("V3 target isolation failed.")
    prior = {day(value) for value in unavailable}
    discovery_only = {day(value) for value in (discovery_only or set())}
    start, end = day(package.get("package_start_date")), day(package.get("package_end_date"))
    starts = [index for index, row in enumerate(rows[:-1]) if row["date"] == start]
    if len(starts) != 1:
        raise ResearchWindowError("Package start not canonical.")
    segment = [row for row in rows[starts[0]:-1] if row["date"] <= end]
    if (
        not segment or segment[-1]["date"] != end
        or [row["date"] for row in segment] != package.get("dates")
    ):
        raise ResearchWindowError("Package is not one exact contiguous interval.")
    if set(package["dates"]) & prior:
        raise ResearchWindowError("Package reuses a protected date.")
    holdouts = set(package.get("validation_dates", [])) | set(package.get("reverse_validation_dates", []))
    if holdouts.intersection(discovery_only):
        raise ResearchWindowError("Package holdout overlaps prior TRAIN/DISCOVERY exposure.")
    has_discovery_snapshot = (
        "previously_discovery_only_date_count" in package
        and "previously_discovery_only_dates_sha256" in package
    )
    if has_discovery_snapshot and (
        package.get("previously_discovery_only_date_count") != len(discovery_only)
        or package.get("previously_discovery_only_dates_sha256") != digest(sorted(discovery_only))
    ):
        raise ResearchWindowError("Package prior-discovery snapshot changed.")
    expected = _package(
        segment,
        target=dates[-1],
        archive_sha256=archive_sha256,
        archive_count=len(rows),
        sequence=package["package_sequence"],
        prior=prior,
        discovery_only=discovery_only,
        offline_sha=package["offline_development_memory_sha256"],
    )
    if not has_discovery_snapshot:
        # V3 packages created before the full-archive-reuse correction remain
        # verifiable, but the current holdout-disjointness rule still applies.
        expected.pop("previously_discovery_only_date_count", None)
        expected.pop("previously_discovery_only_dates_sha256", None)
        expected["package_id"] = digest({key: value for key, value in expected.items() if key != "package_id"})
    if expected != package:
        raise ResearchWindowError("Package metadata/hash mismatch.")
    return expected


def make_package_exposure(package, *, attempt_id, created_at_utc):
    if (
        not isinstance(attempt_id, str) or len(attempt_id) != 64
        or any(character not in "0123456789abcdef" for character in attempt_id)
    ):
        raise ResearchWindowError("Attempt ID invalid.")
    if not isinstance(created_at_utc, str) or not created_at_utc.endswith("+00:00"):
        raise ResearchWindowError("Package reservation timestamp must be explicit UTC.")
    try:
        date.fromisoformat(created_at_utc[:10])
    except ValueError:
        raise ResearchWindowError("Package reservation timestamp date invalid.") from None
    item = {
        "kind": "RESEARCH_PACKAGE",
        "schema_version": 1,
        "exposure_id": "",
        "attempt_id": attempt_id,
        "package_id": package["package_id"],
        "package": package,
        "target_date": package["target_date"],
        "archive_sha256": package["archive_sha256"],
        "archive_record_count": package["archive_record_count"],
        "partition_version": 3,
        "package_sequence": package["package_sequence"],
        "package_start_date": package["package_start_date"],
        "package_end_date": package["package_end_date"],
        "discovery_dates": package["discovery_dates"],
        "validation_dates": package["validation_dates"],
        "reverse_validation_dates": package["reverse_validation_dates"],
        "dates": package["dates"],
        "previously_unavailable_dates_sha256": package["previously_unavailable_dates_sha256"],
        "created_at_utc": created_at_utc,
        "target_numbers_exposed": False,
        "state": "RESERVED",
    }
    item["exposure_id"] = digest(item)
    return item


def legacy_exposure_record(dates, memory_sha256, created_at_utc):
    if not dates:
        return None
    if (
        not isinstance(memory_sha256, str) or len(memory_sha256) != 64
        or any(character not in "0123456789abcdef" for character in memory_sha256)
    ):
        raise ResearchWindowError("Legacy research-memory hash invalid.")
    item = {
        "kind": "LEGACY_DISCOVERY_RANGES",
        "schema_version": 1,
        "exposure_id": "",
        "memory_sha256": memory_sha256,
        "dates": sorted(dates),
        "created_at_utc": created_at_utc,
    }
    item["exposure_id"] = digest(item)
    return item


def ensure_legacy_exposure(ledger, rows, memory, *, memory_sha256, created_at_utc):
    entries = ledger.setdefault("discovery_exposures", [])
    legacy = legacy_discovery_dates(rows, memory)
    already = exposure_dates(ledger) | holdout_dates(ledger)
    record = legacy_exposure_record(legacy - already, memory_sha256, created_at_utc)
    if record is not None:
        entries.append(record)
    return record


def package_exposure_status(ledger, exposure):
    events = [
        event for event in ledger.get("discovery_exposures", [])
        if event.get("kind") == "RESEARCH_PACKAGE_STATUS"
        and event.get("exposure_id") == exposure.get("exposure_id")
    ]
    return events[-1]["state"] if events else exposure.get("state", "RESERVED")


def append_package_status(ledger, exposure, *, state, recorded_at_utc, reason):
    current = package_exposure_status(ledger, exposure)
    allowed = {
        "RESERVED": {"EXPOSED", "CLAIMED", "RELEASED"},
        "EXPOSED": {"CLAIMED", "EVALUATED"},
        "CLAIMED": {"EVALUATED"},
        "EVALUATED": set(),
        "RELEASED": set(),
    }
    if state == current or state not in allowed.get(current, set()):
        raise ResearchWindowError(
            f"Invalid or duplicate package lifecycle transition {current}->{state}."
        )
    event = {
        "kind": "RESEARCH_PACKAGE_STATUS",
        "schema_version": 1,
        "exposure_id": exposure["exposure_id"],
        "package_id": exposure["package_id"],
        "attempt_id": exposure["attempt_id"],
        "prior_state": current,
        "state": state,
        "recorded_at_utc": recorded_at_utc,
        "reason": str(reason)[:120],
    }
    event["event_id"] = digest(event)
    ledger.setdefault("discovery_exposures", []).append(event)
    return event


def reserve_research_package(
    ledger, package, *, attempt_id, created_at_utc, unavailable, discovery_only=None,
):
    unavailable_dates = {day(value) for value in unavailable}
    discovery_only_dates_set = {day(value) for value in (discovery_only or set())}
    if sorted(unavailable_dates) != package.get("previously_unavailable_dates"):
        raise ResearchWindowError(
            "Package prior-unavailable snapshot changed before reservation."
        )
    if package.get("previously_discovery_only_date_count") is not None and (
        package.get("previously_discovery_only_date_count") != len(discovery_only_dates_set)
        or package.get("previously_discovery_only_dates_sha256")
        != digest(sorted(discovery_only_dates_set))
    ):
        raise ResearchWindowError(
            "Package prior-discovery snapshot changed before reservation."
        )
    package_dates = set(package["dates"])
    if package_dates.intersection(unavailable_dates):
        raise ResearchWindowError("A package includes a previously protected date.")
    holdouts = set(package["validation_dates"]) | set(package["reverse_validation_dates"])
    if holdouts.intersection(discovery_only_dates_set):
        raise ResearchWindowError(
            "A package holdout includes a previously exposed TRAIN/DISCOVERY date."
        )
    already_protected = (
        holdout_dates(ledger)
        | reserved_package_dates(ledger)
        | protected_package_holdout_dates(ledger)
    )
    if package_dates.intersection(already_protected):
        raise ResearchWindowError("Package overlaps a protected holdout or active reservation.")
    previous = [
        item for item in ledger.get("discovery_exposures", [])
        if isinstance(item, dict) and item.get("kind") == "RESEARCH_PACKAGE"
        and item.get("package_id") == package.get("package_id")
    ]
    if previous:
        raise ResearchWindowError("A new reservation cannot duplicate an existing package ID.")
    exposure = make_package_exposure(
        package, attempt_id=attempt_id, created_at_utc=created_at_utc
    )
    if any(
        item.get("attempt_id") == attempt_id and item.get("package_id") == package.get("package_id")
        for item in ledger.get("discovery_exposures", [])
        if isinstance(item, dict)
    ):
        raise ResearchWindowError("This attempt already reserved the package.")
    ledger.setdefault("discovery_exposures", []).append(exposure)
    return exposure


def package_from_exposure(exposure):
    if (
        exposure.get("kind") != "RESEARCH_PACKAGE"
        or exposure.get("package", {}).get("package_id") != exposure.get("package_id")
    ):
        raise ResearchWindowError("Package exposure reservation malformed.")
    return exposure["package"]


def package_exposure_for_attempt(ledger, *, package_id=None, attempt_id=None):
    matches = [
        exposure for exposure in ledger.get("discovery_exposures", [])
        if exposure.get("kind") == "RESEARCH_PACKAGE"
        and (package_id is None or exposure.get("package_id") == package_id)
        and (attempt_id is None or exposure.get("attempt_id") == attempt_id)
    ]
    if len(matches) > 1:
        raise ResearchWindowError("Package reservation ambiguous.")
    return matches[0] if matches else None


def split_from_package(rows, package, *, archive_sha256, discovery_only=None):
    validate_package(
        package,
        rows,
        archive_sha256=archive_sha256,
        unavailable=set(package["previously_unavailable_dates"]),
        discovery_only=discovery_only,
    )
    by_date = {
        row["date"]: {"date": row["date"], "numbers": list(row["numbers"])}
        for row in rows
    }
    role = {
        "regime": "R60",
        "number_pool_size": 60,
        "status": "READY",
        "reason": None,
        "pre_target_draw_count": len([
            row for row in rows if row["date"] < package["target_date"]
        ]),
        "available_pre_target_draw_count": len(package["dates"]),
        "previously_consumed_draw_count": 0,
        "previously_unavailable_draw_count": package["previously_unavailable_date_count"],
        "discovery_rows": [by_date[value] for value in package["discovery_dates"]],
        "validation_rows": [by_date[value] for value in package["validation_dates"]],
        "reverse_validation_rows": [
            by_date[value] for value in package["reverse_validation_dates"]
        ],
        "discovery_count": package["discovery_count"],
        "validation_count": package["validation_count"],
        "reverse_validation_count": package["reverse_validation_count"],
        "discovery_start_date": package["discovery_start_date"],
        "discovery_end_date": package["discovery_end_date"],
        "validation_start_date": package["validation_start_date"],
        "validation_end_date": package["validation_end_date"],
        "reverse_validation_start_date": package["reverse_validation_start_date"],
        "reverse_validation_end_date": package["reverse_validation_end_date"],
    }
    return {
        "schema_version": 1,
        "partition_version": 3,
        "orchestrator_version": "0.6.0",
        "engine_version": "V3_REUSABLE_TRAIN_FRESH_HOLDOUTS",
        "target_date": package["target_date"],
        "archive_sha256": archive_sha256,
        "archive_record_count": len(rows),
        "pre_target_draw_count": role["pre_target_draw_count"],
        "previously_consumed_validation_draw_count": package["previously_unavailable_date_count"],
        "previously_consumed_offline_development_draw_count": 0,
        "offline_development_memory_sha256": package["offline_development_memory_sha256"],
        "target_numbers_exposed": False,
        "target_in_discovery": False,
        "target_in_validation": False,
        "target_in_reverse_validation": False,
        "directional_validation_windows_disjoint": True,
        "discovery_rows": role["discovery_rows"],
        "discovery_count": len(role["discovery_rows"]),
        "regimes": {"R60": role},
        "research_package": package,
    }
