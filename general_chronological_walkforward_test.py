import json
import random
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

import general_chronological_walkforward as wf
import general_hypothesis_execution as engine
import general_offline_hypothesis_discovery as discovery
from telegram_report import format_chronological_walkforward_messages


def synthetic_rows(count=58):
    start = date(2020, 8, 2)
    rng = random.Random(20261129)
    return [
        {
            "date": (start + timedelta(days=index * 3)).isoformat(),
            "numbers": sorted(rng.sample(range(1, 61), 6)),
        }
        for index in range(count)
    ]


class FullHistoryChronologicalWalkForwardTests(unittest.TestCase):
    def test_every_eligible_historical_draw_is_tested_and_then_enters_later_history(self):
        rows = synthetic_rows()
        active_target_date = (date.fromisoformat(rows[-1]["date"]) + timedelta(days=3)).isoformat()
        report = wf.evaluate_full_history(rows, active_target_date=active_target_date, folds=5)

        self.assertEqual(report["status"], "COMPLETED_FULL_HISTORY_CHRONOLOGICAL_WALK_FORWARD")
        self.assertEqual(report["pre_target_history_records"], len(rows))
        self.assertEqual(report["evaluated_historical_draws"], len(rows) - wf.MIN_TRAIN_DRAWS)
        self.assertEqual(report["first_test_date"], rows[wf.MIN_TRAIN_DRAWS]["date"])
        self.assertEqual(report["last_test_date"], rows[-1]["date"])
        self.assertTrue(report["all_pre_target_dates_accounted_for"])
        self.assertEqual(report["candidate_selection"], "NONE")
        self.assertFalse(report["automatic_candidate_selection"])
        self.assertFalse(report["current_target_numbers_used_for_scoring"])
        self.assertFalse(report["current_target_numbers_exposed"])
        self.assertTrue(report["current_target_excluded_from_scoring"])

        schedule = report["test_schedule"]
        self.assertEqual(len(schedule), len(rows) - wf.MIN_TRAIN_DRAWS)
        for index, item in enumerate(schedule, start=wf.MIN_TRAIN_DRAWS):
            self.assertEqual(item["test_date"], rows[index]["date"])
            self.assertEqual(item["training_draw_count"], index)
            self.assertEqual(item["training_start_date"], rows[0]["date"])
            self.assertEqual(item["training_end_date"], rows[index - 1]["date"])
            self.assertLess(item["training_end_date"], item["test_date"])
        self.assertEqual(
            sum(item["validation_draw_count"] for item in report["time_ordered_cross_validation"]["folds"]),
            report["evaluated_historical_draws"],
        )
        self.assertFalse(report["time_ordered_cross_validation"]["independent_confirmation"])
        self.assertTrue(report["candidate_summaries"])
        folds = report["time_ordered_cross_validation"]["folds"]
        self.assertEqual(len(folds), 5)
        self.assertEqual(
            sum(item["validation_draw_count"] for item in folds),
            report["evaluated_historical_draws"],
        )
        self.assertTrue(all(item["candidate_count"] >= 0 for item in folds))
        for candidate in report["candidate_summaries"]:
            self.assertEqual(
                len(candidate["time_ordered_cross_validation"]), len(folds)
            )

        self.assertEqual(report["active_target_discovery"]["training_draw_count"], len(rows))
        self.assertEqual(report["active_target_discovery"]["training_start_date"], rows[0]["date"])
        self.assertEqual(report["active_target_discovery"]["training_end_date"], rows[-1]["date"])
        self.assertFalse(report["active_target_discovery"]["target_numbers_used"])
        self.assertEqual(
            report["baseline_walk_forward"]["evaluated_draws"],
            report["evaluated_historical_draws"],
        )
        self.assertEqual(
            report["baseline_walk_forward"]["random_uniform_expected_hits_out_of_6"],
            0.6,
        )
        self.assertEqual(
            report["baseline_time_ordered_cross_validation"]["evaluated_draws"],
            report["evaluated_historical_draws"],
        )


    def test_full_history_must_begin_at_the_canonical_scope_start(self):
        rows = synthetic_rows()
        target_date = (date.fromisoformat(rows[-1]["date"]) + timedelta(days=3)).isoformat()
        with self.assertRaisesRegex(wf.ChronologicalWalkForwardError, "2020-08-02"):
            wf.evaluate_full_history(rows[1:], active_target_date=target_date)



    def test_fast_scores_match_the_existing_safe_dsl_for_every_template(self):
        rows = [
            {**row, "sequence_index": index}
            for index, row in enumerate(synthetic_rows(57))
        ]
        checked = engine._validate_rows(
            rows,
            pool_size=60,
            field="optimized_walkforward_test",
            maximum=engine.MAX_INPUT_HISTORY_DRAWS,
        )
        actual = wf._training_rankings(checked)
        templates = discovery._candidate_templates()
        self.assertEqual(set(actual), {item[1] for item in templates})
        for family, template_id, rationale, raw_spec in templates:
            spec = engine.validate_execution_spec(raw_spec)
            expected = engine._rank_checked_history(
                checked, number_pool_size=60, spec=spec, direction="forward"
            )
            self.assertEqual(actual[template_id], expected, template_id)


    def test_active_target_row_is_excluded_by_archive_runner(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rows = synthetic_rows()
            target_date = (date.fromisoformat(rows[-1]["date"]) + timedelta(days=3)).isoformat()
            first_rows = rows + [{"date": target_date, "numbers": [1, 2, 3, 4, 5, 6]}]
            second_rows = rows + [{"date": target_date, "numbers": [10, 20, 30, 40, 50, 60]}]
            first_archive = root / "first-archive.json"
            second_archive = root / "second-archive.json"
            first_report_path = root / "first-report.json"
            second_report_path = root / "second-report.json"
            first_archive.write_text(json.dumps({"draws": first_rows}), encoding="utf-8")
            second_archive.write_text(json.dumps({"draws": second_rows}), encoding="utf-8")
            first = wf.run_archive(first_archive, first_report_path)
            second = wf.run_archive(second_archive, second_report_path)
            saved = json.loads(first_report_path.read_text(encoding="utf-8"))
            self.assertEqual(first, saved)
            self.assertEqual(first["active_target_date"], target_date)
            self.assertEqual(first["pre_target_history_records"], len(first_rows) - 1)
            self.assertNotIn(target_date, [item["test_date"] for item in first["test_schedule"]])
            self.assertEqual(first["candidate_summaries"], second["candidate_summaries"])
            self.assertEqual(first["test_schedule"], second["test_schedule"])

            self.assertEqual(first["active_target_discovery"], second["active_target_discovery"])
            self.assertFalse(first["current_target_numbers_exposed"])
            self.assertFalse(second["current_target_numbers_exposed"])

    def test_telegram_report_is_safe_and_short(self):
        rows = synthetic_rows()
        target_date = (date.fromisoformat(rows[-1]["date"]) + timedelta(days=3)).isoformat()
        report = wf.evaluate_full_history(rows, active_target_date=target_date)
        messages = format_chronological_walkforward_messages(
            report, "https://github.com/example/run", "main", "Tam arşiv Walk-Forward"
        )
        self.assertEqual(len(messages), 1)
        rendered = "\n".join(messages)
        self.assertIn("Hedef izolasyonu: BAŞARILI", rendered)
        self.assertIn("Tarih bazlı test sayısı:", rendered)
        self.assertIn("Aktif hedef için son keşif:", rendered)
        self.assertIn("mod5_same_residue_frequency", rendered)
        self.assertIn("mod5_recent_same_residue_frequency_20", rendered)
        self.assertIn("frequency_top6", rendered)
        self.assertIn("Bloklu kronolojik CV baselineleri:", rendered)
        self.assertIn("CV=", rendered)
        self.assertNotIn("predicted number", rendered.lower())
        self.assertNotIn('"numbers"', json.dumps(report))



if __name__ == "__main__":
    unittest.main(verbosity=2)
