import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

import general_archive_fetch as fetcher



class SafeFetchDiagnosticsTests(unittest.TestCase):
    def test_retries_transient_network_error_then_succeeds(self):
        with patch.object(
            fetcher, "urlopen",
            side_effect=[URLError("temporary private detail"), io.BytesIO(b"ok")],
        ) as mock_open, patch.object(fetcher.time, "sleep") as mock_sleep:
            self.assertEqual(fetcher.fetch_html("https://example.invalid", "fixture"), "ok")
        self.assertEqual(mock_open.call_count, 2)
        mock_sleep.assert_called_once_with(1)

    def test_fetch_failure_category_does_not_expose_source_details(self):
        exc = RuntimeError(
            "Primary source 2026 download failed after 4 attempt(s); "
            "private page contents and draw numbers suppressed"
        )
        category = fetcher.safe_failure_category(exc)
        self.assertEqual(category, "PRIMARY_SOURCE_FETCH_FAILED")
        self.assertNotIn("2026", category)
        self.assertNotIn("private", category)

    def test_fetch_failure_category_distinguishes_http_rejection_safely(self):
        exc = RuntimeError(
            "Primary source 2026 download failed after 1 attempt(s); archive not saved"
        )
        exc.__cause__ = fetcher.HTTPError(
            "https://private.invalid/path", 403, "Forbidden", None, None
        )
        category = fetcher.safe_failure_category(exc)
        self.assertEqual(category, "PRIMARY_SOURCE_HTTP_REJECTED")
        self.assertNotIn("2026", category)
        self.assertNotIn("private.invalid", category)
        self.assertNotIn("403", category)

    def test_fetch_failure_category_marks_exhausted_transient_http_safely(self):
        exc = RuntimeError(
            "Independent 2025 source download failed after 4 attempt(s); archive not saved"
        )
        exc.__cause__ = fetcher.HTTPError(
            "https://private.invalid/path", 429, "Too Many Requests", None, None
        )
        category = fetcher.safe_failure_category(exc)
        self.assertEqual(category, "INDEPENDENT_SOURCE_HTTP_RETRY_EXHAUSTED")
        self.assertNotIn("2025", category)
        self.assertNotIn("private.invalid", category)
        self.assertNotIn("429", category)

    def test_retries_four_times_with_exponential_backoff(self):
        with patch.object(
            fetcher, "urlopen",
            side_effect=[
                URLError("temporary detail"),
                URLError("temporary detail"),
                URLError("temporary detail"),
                io.BytesIO(b"ok"),
            ],
        ) as mock_open, patch.object(fetcher.time, "sleep") as mock_sleep:
            self.assertEqual(
                fetcher.fetch_html("https://example.invalid", "fixture"),
                "ok",
            )
        self.assertEqual(mock_open.call_count, 4)
        self.assertEqual([call.args[0] for call in mock_sleep.call_args_list], [1, 2, 4])

    def test_cross_source_failure_has_safe_category(self):
        self.assertEqual(
            fetcher.safe_failure_category(
                RuntimeError("independent-source verification failed (2 mismatches)")
            ),
            "CROSS_SOURCE_MISMATCH",
        )

class MultiYearReconciliationTests(unittest.TestCase):
    def test_adds_only_independently_verified_missing_draws(self):
        primary = [
            {"date": "2021-01-03", "numbers": [1, 2, 3, 4, 5, 6]},
        ]
        independent = {
            "2021-01-03": (1, 2, 3, 4, 5, 6),
            "2021-01-07": (7, 8, 9, 10, 11, 12),
        }
        merged, report = fetcher.reconcile_year_with_loto_gen(
            2021, primary, independent
        )
        self.assertEqual(
            [row["date"] for row in merged],
            ["2021-01-03", "2021-01-07"],
        )
        self.assertEqual(report["result"], "PASS")
        self.assertEqual(report["records_added_from_independent_source"], 1)
        self.assertFalse(report["draw_numbers_in_report"])

    def test_rejects_number_mismatch_without_saving(self):
        primary = [
            {"date": "2021-01-03", "numbers": [1, 2, 3, 4, 5, 6]},
        ]
        independent = {"2021-01-03": (1, 2, 3, 4, 5, 7)}
        with self.assertRaisesRegex(RuntimeError, "verification failed"):
            fetcher.reconcile_year_with_loto_gen(2021, primary, independent)

    def test_rejects_primary_only_dates_without_saving(self):
        primary = [
            {"date": "2021-01-03", "numbers": [1, 2, 3, 4, 5, 6]},
            {"date": "2021-01-07", "numbers": [7, 8, 9, 10, 11, 12]},
        ]
        independent = {"2021-01-03": (1, 2, 3, 4, 5, 6)}
        with self.assertRaisesRegex(RuntimeError, "verification failed"):
            fetcher.reconcile_year_with_loto_gen(2021, primary, independent)

    def test_rejects_source_parse_errors_without_saving(self):
        primary = [
            {"date": "2021-01-03", "numbers": [1, 2, 3, 4, 5, 6]},
        ]
        independent = {"2021-01-03": (1, 2, 3, 4, 5, 6)}
        with self.assertRaisesRegex(RuntimeError, "unparsed row"):
            fetcher.reconcile_year_with_loto_gen(
                2021, primary, independent, ["2021-01-07"]
            )

    def test_2020_reconciliation_is_scoped_to_r60_for_cross_check(self):
        primary = [
            {"date": "2020-01-02", "numbers": [1, 2, 3, 4, 5, 6]},
            {"date": "2020-08-02", "numbers": [7, 8, 9, 10, 11, 12]},
        ]
        independent = {"2020-08-02": (7, 8, 9, 10, 11, 12)}
        merged, report = fetcher.reconcile_year_with_loto_gen(
            2020, primary, independent
        )
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["date"], "2020-08-02")
        self.assertEqual(report["result"], "PASS")
        self.assertEqual(report["independent_source_count"], 1)



class ActiveScopeArchiveParserTests(unittest.TestCase):
    def test_primary_parser_skips_pre_scope_rows_before_number_parsing(self):
        html = """
        <table>
          <tr><td>30.07.2020</td><td>1 2 3 4 5</td></tr>
          <tr><td>02.08.2020</td><td>7 8 9 10 11 12</td></tr>
        </table>
        """
        rows = fetcher.parse_primary_year(2020, html=html)
        self.assertEqual(
            rows,
            [{"date": "2020-08-02", "numbers": [7, 8, 9, 10, 11, 12]}],
        )
        self.assertEqual(fetcher.EXPECTED[2020], 66)


class SafeArchiveRefreshSummaryTests(unittest.TestCase):
    def test_extracts_only_an_allowlisted_failure_category(self):
        from general_archive_refresh_diagnostics import (
            extract_safe_failure_category,
        )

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
        from general_archive_refresh_diagnostics import (
            UNKNOWN_SAFE_FAILURE,
            extract_safe_failure_category,
        )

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
        from general_archive_refresh_diagnostics import write_safe_diagnostics

        private_text = "https://source.invalid/secret 02.12.2026 1 2 3 4 5 6"
        from general_archive_refresh_diagnostics import extract_safe_failure_category

        log_text = (
            private_text
            + "\\nARCHIVE FETCH FAILED [CROSS_SOURCE_MISMATCH]; details suppressed.\\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "github-output.txt"
            summary = root / "step-summary.md"
            category = write_safe_diagnostics(
                extract_safe_failure_category(log_text),
                github_output=output,
                step_summary=summary,
            )

            self.assertEqual(category, "CROSS_SOURCE_MISMATCH")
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
        from general_archive_refresh_diagnostics import (
            UNKNOWN_SAFE_FAILURE,
            write_safe_diagnostics,
        )

        with tempfile.TemporaryDirectory() as directory:
            summary = Path(directory) / "step-summary.md"
            result = write_safe_diagnostics(
                "PRIVATE_URL_https://source.invalid",
                step_summary=summary,
            )
            self.assertEqual(result, UNKNOWN_SAFE_FAILURE)
            self.assertIn(UNKNOWN_SAFE_FAILURE, summary.read_text(encoding="utf-8"))
            self.assertNotIn("source.invalid", summary.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
