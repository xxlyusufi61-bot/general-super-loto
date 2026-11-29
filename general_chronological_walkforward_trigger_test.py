import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

import general_chronological_walkforward as walkforward
import general_chronological_walkforward_trigger as trigger


def synthetic_rows(count=46):
    first = date(2020, 8, 2)
    rows = []
    for index in range(count):
        day = (first + timedelta(days=index * 3)).isoformat()
        base = (index * 7) % 60
        numbers = sorted(((base + offset * 10) % 60) + 1 for offset in range(6))
        rows.append({"date": day, "numbers": numbers})
    return rows


def write_archive(path, rows):
    path.write_text(
        json.dumps({"draws": rows}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


class ChronologicalNewDrawTriggerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.previous = self.root / "previous.json"
        self.current = self.root / "current.json"

    def tearDown(self):
        self.temp.cleanup()

    def test_identical_archive_does_not_trigger_a_duplicate_walkforward(self):
        rows = synthetic_rows(46)
        write_archive(self.previous, rows)
        write_archive(self.current, rows)

        result = trigger.detect_new_verified_draw(self.previous, self.current)

        self.assertFalse(result["new_verified_draw"])
        self.assertEqual(result["reason_code"], "NO_NEW_DRAW")
        self.assertEqual(result["added_draw_count"], 0)
        self.assertEqual(result["target_date"], rows[-1]["date"])

    def test_append_only_verified_draw_triggers_once_with_exact_archive_identity(self):
        previous_rows = synthetic_rows(46)
        current_rows = synthetic_rows(47)
        write_archive(self.previous, previous_rows)
        write_archive(self.current, current_rows)

        result = trigger.detect_new_verified_draw(self.previous, self.current)

        self.assertTrue(result["new_verified_draw"])
        self.assertEqual(result["reason_code"], "APPEND_ONLY_VERIFIED_DRAW")
        self.assertEqual(result["previous_target_date"], previous_rows[-1]["date"])
        self.assertEqual(result["target_date"], current_rows[-1]["date"])
        self.assertEqual(result["archive_record_count"], len(current_rows))
        self.assertEqual(result["added_draw_count"], 1)
        self.assertEqual(len(result["archive_sha256"]), 64)

    def test_multiple_new_draws_are_accounted_for_without_skipping_intermediate_rows(self):
        previous_rows = synthetic_rows(46)
        current_rows = synthetic_rows(49)
        write_archive(self.previous, previous_rows)
        write_archive(self.current, current_rows)

        result = trigger.detect_new_verified_draw(self.previous, self.current)

        self.assertTrue(result["new_verified_draw"])
        self.assertEqual(result["added_draw_count"], 3)
        self.assertEqual(result["target_date"], current_rows[-1]["date"])

    def test_changed_historical_draw_fails_closed(self):
        previous_rows = synthetic_rows(46)
        current_rows = synthetic_rows(47)
        current_rows[10]["numbers"] = [1, 2, 3, 4, 5, 6]
        write_archive(self.previous, previous_rows)
        write_archive(self.current, current_rows)

        with self.assertRaisesRegex(trigger.ChronologicalTriggerError, "changed or reordered"):
            trigger.detect_new_verified_draw(self.previous, self.current)

    def test_shorter_refreshed_archive_fails_closed(self):
        previous_rows = synthetic_rows(46)
        write_archive(self.previous, previous_rows)
        write_archive(self.current, previous_rows[:-1])

        with self.assertRaisesRegex(trigger.ChronologicalTriggerError, "shorter"):
            trigger.detect_new_verified_draw(self.previous, self.current)

    def test_report_verification_binds_target_to_archive_and_checks_chronology(self):
        rows = synthetic_rows(46)
        target_date = rows[-1]["date"]
        history = rows[:-1]
        test_rows = history[walkforward.MIN_TRAIN_DRAWS:]
        schedule = []
        for offset, row in enumerate(test_rows):
            index = walkforward.MIN_TRAIN_DRAWS + offset
            schedule.append({
                "test_date": row["date"],
                "training_draw_count": index,
                "training_end_date": history[index - 1]["date"],
            })
        fold_sizes = [2, 2, len(schedule) - 4]
        report = {
            "status": "COMPLETED_FULL_HISTORY_CHRONOLOGICAL_WALK_FORWARD",
            "active_target_date": target_date,
            "archive_sha256": "a" * 64,
            "archive_record_count": len(rows),
            "pre_target_history_records": len(history),
            "all_pre_target_dates_accounted_for": True,
            "candidate_selection": "NONE",
            "automatic_candidate_selection": False,
            "current_target_excluded_from_scoring": True,
            "current_target_numbers_used_for_scoring": False,
            "current_target_numbers_exposed": False,
            "target_or_future_rows_used": False,
            "evaluated_historical_draws": len(schedule),
            "test_schedule": schedule,
            "first_test_date": schedule[0]["test_date"],
            "last_test_date": schedule[-1]["test_date"],
            "candidate_count": 1,
            "active_target_discovery": {
                "training_draw_count": len(history),
                "target_numbers_used": False,
                "target_or_future_rows_used": False,
                "candidate_selection": "NONE",
                "automatic_candidate_selection": False,
            },
            "time_ordered_cross_validation": {
                "evaluated_draw_count": len(schedule),
                "independent_confirmation": False,
                "folds": [
                    {"validation_draw_count": size} for size in fold_sizes
                ],
            },
            "baseline_walk_forward": {"evaluated_draws": len(schedule)},
            "baseline_time_ordered_cross_validation": {
                "evaluated_draws": len(schedule)
            },
            "candidate_summaries": [{"candidate_promoted": False}],
        }
        path = self.root / "report.json"
        path.write_text(json.dumps(report), encoding="utf-8")

        result = trigger.verify_walkforward_report(
            path,
            expected_target_date=target_date,
            expected_archive_sha256="a" * 64,
            expected_archive_record_count=len(rows),
        )

        self.assertEqual(result["status"], "COMPLETED_FULL_HISTORY_CHRONOLOGICAL_WALK_FORWARD")
        self.assertEqual(result["pre_target_history_records"], len(history))
        self.assertEqual(result["evaluated_historical_draws"], len(schedule))
        self.assertFalse(result["target_numbers_exposed"])

    def test_report_for_wrong_target_is_rejected(self):
        rows = synthetic_rows(46)
        report = {
            "status": "COMPLETED_FULL_HISTORY_CHRONOLOGICAL_WALK_FORWARD",
            "active_target_date": rows[-2]["date"],
        }
        path = self.root / "report.json"
        path.write_text(json.dumps(report), encoding="utf-8")

        with self.assertRaisesRegex(trigger.ChronologicalTriggerError, "active_target_date"):
            trigger.verify_walkforward_report(
                path,
                expected_target_date=rows[-1]["date"],
                expected_archive_sha256="a" * 64,
                expected_archive_record_count=len(rows),
            )

    def test_report_with_target_number_payload_is_rejected(self):
        rows = synthetic_rows(46)
        report = {
            "status": "COMPLETED_FULL_HISTORY_CHRONOLOGICAL_WALK_FORWARD",
            "active_target_date": rows[-1]["date"],
            "archive_sha256": "a" * 64,
            "archive_record_count": len(rows),
            "pre_target_history_records": len(rows) - 1,
            "all_pre_target_dates_accounted_for": True,
            "candidate_selection": "NONE",
            "automatic_candidate_selection": False,
            "current_target_excluded_from_scoring": True,
            "current_target_numbers_used_for_scoring": False,
            "current_target_numbers_exposed": False,
            "target_or_future_rows_used": False,
            "numbers": [1, 2, 3, 4, 5, 6],
        }
        path = self.root / "report.json"
        path.write_text(json.dumps(report), encoding="utf-8")

        with self.assertRaisesRegex(trigger.ChronologicalTriggerError, "raw target"):
            trigger.verify_walkforward_report(
                path,
                expected_target_date=rows[-1]["date"],
                expected_archive_sha256="a" * 64,
                expected_archive_record_count=len(rows),
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
