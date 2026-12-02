"""Emit sanitized diagnostics for a failed canonical archive refresh.

Only the stable category emitted by general_archive_fetch.py is surfaced.
Raw source responses, exception messages, dates, and draw values are omitted.
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path


UNKNOWN_SAFE_FAILURE = "UNCLASSIFIED_SAFE_FAILURE"

SAFE_FAILURE_CATEGORIES = frozenset({
    "PRIMARY_SOURCE_HTTP_RETRY_EXHAUSTED",
    "PRIMARY_SOURCE_HTTP_REJECTED",
    "PRIMARY_SOURCE_NETWORK_RETRY_EXHAUSTED",
    "PRIMARY_SOURCE_EMPTY_RESPONSE",
    "PRIMARY_SOURCE_FETCH_FAILED",
    "INDEPENDENT_SOURCE_HTTP_RETRY_EXHAUSTED",
    "INDEPENDENT_SOURCE_HTTP_REJECTED",
    "INDEPENDENT_SOURCE_NETWORK_RETRY_EXHAUSTED",
    "INDEPENDENT_SOURCE_EMPTY_RESPONSE",
    "INDEPENDENT_SOURCE_FETCH_FAILED",
    "SOURCE_HTTP_RETRY_EXHAUSTED",
    "SOURCE_HTTP_REJECTED",
    "SOURCE_NETWORK_RETRY_EXHAUSTED",
    "SOURCE_EMPTY_RESPONSE",
    "SOURCE_FETCH_FAILED",
    "CURRENT_YEAR_COVERAGE_FAILED",
    "SOURCE_PARSE_FAILED",
    "CROSS_SOURCE_MISMATCH",
    "ARCHIVE_COUNT_MISMATCH",
    "PRIMARY_SOURCE_PARSE_FAILED",
    "ARCHIVE_VALIDATION_FAILED",
})

_FAILURE_LINE = re.compile(
    r"^ARCHIVE FETCH FAILED \[([A-Z][A-Z0-9_]{1,79})\]; details suppressed\.$"
)


def extract_safe_failure_category(log_text: str) -> str:
    """Extract only an explicitly allow-listed safe category from fetch logs."""
    if not isinstance(log_text, str):
        return UNKNOWN_SAFE_FAILURE
    for line in reversed(log_text.splitlines()):
        match = _FAILURE_LINE.fullmatch(line.strip())
        if match and match.group(1) in SAFE_FAILURE_CATEGORIES:
            return match.group(1)
    return UNKNOWN_SAFE_FAILURE


def build_safe_summary(category: str) -> str:
    """Return a compact summary that never includes source-specific payloads."""
    safe_category = (
        category if category in SAFE_FAILURE_CATEGORIES else UNKNOWN_SAFE_FAILURE
    )
    return (
        "### Canonical archive refresh failed\n"
        f"- Safe failure category: `{safe_category}`\n"
        "- Raw source responses, exception details, draw dates, and draw numbers "
        "were not included.\n"
        "- Research did not start because canonical archive refresh is a prerequisite.\n"
    )


def write_safe_diagnostics(
    category: str,
    *,
    github_output: str | Path | None = None,
    step_summary: str | Path | None = None,
) -> str:
    """Append safe machine-readable output and a safe GitHub Actions summary."""
    safe_category = (
        category if category in SAFE_FAILURE_CATEGORIES else UNKNOWN_SAFE_FAILURE
    )
    if github_output:
        with Path(github_output).open("a", encoding="utf-8") as handle:
            handle.write("archive_refresh_status=failure\n")
            handle.write(
                f"archive_refresh_failure_category={safe_category}\n"
            )
            handle.write("archive_refresh_details_exposed=false\n")
    if step_summary:
        with Path(step_summary).open("a", encoding="utf-8") as handle:
            handle.write(build_safe_summary(safe_category))
    return safe_category


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", type=Path, required=True)
    parser.add_argument("--github-output", type=Path)
    parser.add_argument("--step-summary", type=Path)
    args = parser.parse_args(argv)

    try:
        log_text = args.log.read_text(encoding="utf-8", errors="replace")
    except OSError:
        log_text = ""

    category = extract_safe_failure_category(log_text)
    write_safe_diagnostics(
        category,
        github_output=args.github_output,
        step_summary=args.step_summary,
    )
    print("ARCHIVE REFRESH DIAGNOSTIC: " + category)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
