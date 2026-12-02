import tempfile
import unittest
from pathlib import Path

from general_archive_refresh_diagnostics import (
    UNKNOWN_SAFE_FAILURE,
    extract_safe_failure_category,
    main,
    write_safe_diagnostics,
)


class SafeArchiveRefreshSummaryTests(unittest.TestCase):
    def test_extracts_only_allowlisted_failure_category(self):
        log_text = (
            "private URL https://source.invalid/path; raw detail 123456\n"
            "ARCHIVE FETCH FAILED [PRIMARY_SOURCE_HTTP_RETRY_EXHAUSTED]; "
            "details suppressed.\n"
        )
        self.assertEqual(
            extract_safe_failure_category(log_text),
            "PRIMARY_SOURCE_HTTP_RETRY_EXHAUSTED",
        )

    def test_unknown_or_malformed_categories_fail_closed(self):
        self.assertEqual(
            extract_safe_failure_category(
                "ARCHIVE FETCH FAILED [RAW_PRIVATE_ERROR_123]; details suppressed."
            ),
            UNKNOWN_SAFE_FAILURE,
        )
        self.assertEqual(
            extract_safe_failure_category(
                "Primary fetch failed: private source response"
            ),
            UNKNOWN_SAFE_FAILURE,
        )

    def test_github_summary_and_outputs_never_copy_raw_log_content(self):
        private_text = "https://source.invalid/secret 02.12.2026 1 2 3 4 5 6"
        log_text = (
            private_text
            + "\nARCHIVE FETCH FAILED [CROSS_SOURCE_MISMATCH]; details suppressed.\n"
        )
        category = extract_safe_failure_category(log_text)

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "github-output.txt"
            summary = root / "step-summary.md"
            written_category = write_safe_diagnostics(
                category,
                github_output=output,
                step_summary=summary,
            )

            self.assertEqual(written_category, "CROSS_SOURCE_MISMATCH")
            output_text = output.read_text(encoding="utf-8")
            summary_text = summary.read_text(encoding="utf-8")
            self.assertIn("archive_refresh_status=failure", output_text)
            self.assertIn(
                "archive_refresh_failure_category=CROSS_SOURCE_MISMATCH",
                output_text,
            )
            self.assertIn("archive_refresh_details_exposed=false", output_text)
            self.assertIn("CROSS_SOURCE_MISMATCH", summary_text)
            self.assertNotIn(private_text, output_text + summary_text)
            self.assertNotIn("source.invalid", output_text + summary_text)
            self.assertNotIn("02.12.2026", output_text + summary_text)
            self.assertNotIn("1 2 3 4 5 6", output_text + summary_text)

    def test_invalid_category_is_replaced_before_writing(self):
        with tempfile.TemporaryDirectory() as directory:
            summary = Path(directory) / "step-summary.md"
            result = write_safe_diagnostics(
                "PRIVATE_URL_https://source.invalid",
                step_summary=summary,
            )
            written = summary.read_text(encoding="utf-8")
            self.assertEqual(result, UNKNOWN_SAFE_FAILURE)
            self.assertIn(UNKNOWN_SAFE_FAILURE, written)
            self.assertNotIn("source.invalid", written)

    def test_cli_writes_category_and_summary_from_private_log(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            log = root / "fetch.log"
            output = root / "github-output.txt"
            summary = root / "step-summary.md"
            log.write_text(
                "private URL https://source.invalid/secret\n"
                "ARCHIVE FETCH FAILED [PRIMARY_SOURCE_HTTP_REJECTED]; "
                "details suppressed.\n",
                encoding="utf-8",
            )

            result = main([
                "--log", str(log),
                "--github-output", str(output),
                "--step-summary", str(summary),
            ])

            self.assertEqual(result, 0)
            output_text = output.read_text(encoding="utf-8")
            summary_text = summary.read_text(encoding="utf-8")
            self.assertIn(
                "archive_refresh_failure_category=PRIMARY_SOURCE_HTTP_REJECTED",
                output_text,
            )
            self.assertIn("PRIMARY_SOURCE_HTTP_REJECTED", summary_text)
            self.assertNotIn("source.invalid", output_text + summary_text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
