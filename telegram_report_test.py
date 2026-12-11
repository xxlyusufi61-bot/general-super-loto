import copy
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import telegram_report
import general_target_independent_research as target_independent
from telegram_report import (
    format_message,
    format_forward_formula_tracking_messages,
    format_offline_research_messages,
    format_target_independent_research_messages,
    format_research_messages,
    read_report,
)
from general_hypothesis_proposals import _render_expression


class TelegramReportTests(unittest.TestCase):
    def _target_independent_report_fixture(self):
        candidate = target_independent.candidate_at(0)
        candidate.update({
            "synthetic_tests": {
                "status": "PASS",
                "synthetic_cases": 8,
                "ranked_values_checked": 60,
            },
            "walk_forward": {
                "validation_draw_count": 30,
                "mean_hits_out_of_6": 0.7,
                "standard_error_of_mean_hits": 0.1,
                "uniform_random_expected_hits_out_of_6": 0.6,
                "zero_hit_count": 10,
                "six_hit_count": 0,
                "predictive_evidence": False,
                "independent_confirmation": False,
            },
            "time_ordered_cross_validation": {
                "fold_count": 5,
                "validation_draw_count": 30,
                "mean_hits_out_of_6": 0.65,
                "uniform_random_expected_hits_out_of_6": 0.6,
                "predictive_evidence": False,
                "independent_confirmation": False,
            },
            "discovery_target_date": "2026-12-01",
            "discovery_archive_sha256": "a" * 64,
            "discovery_window_start_date": "2020-08-02",
            "discovery_window_end_date": "2026-11-28",
            "discovery_window_draw_count": 1000,
            "discovered_at_utc": "2026-12-10T21:00:00+00:00",
        })
        return {
            "schema_version": 1,
            "runner_version": target_independent.VERSION,
            "catalogue_version": target_independent.CATALOGUE_VERSION,
            "status": "COMPLETED_TARGET_INDEPENDENT_EXPLORATION",
            "candidate_index_start": 0,
            "candidate_index_end_exclusive": 1,
            "candidate_count": 1,
            "total_candidates_tested": 1,
            "catalogue_capacity": "UNBOUNDED",
            "archive_sha256": "a" * 64,
            "history_draw_count": 1000,
            "history_start_date": "2020-08-02",
            "history_end_date": "2026-11-28",
            "test_start_date": "2026-10-01",
            "test_end_date": "2026-11-28",
            "isolated_target_date": "2026-12-01",
            "active_target_excluded_from_scoring": True,
            "active_target_numbers_used_for_scoring": False,
            "active_target_numbers_exposed_to_candidate_generation": False,
            "test_draw_count": 30,
            "random_baseline": 0.6,
            "candidate_generation_used_archive_values": False,
            "target_values_exposed_to_candidate_generation": False,
            "target_or_future_rows_used_for_candidate_generation": False,
            "candidate_selection": "NONE",
            "automatic_candidate_selection": False,
            "method_registry_modified": False,
            "sealed_holdout_used": False,
            "predictive_evidence": False,
            "independent_confirmation": False,
            "future_draw_validation_performed": False,
            "prospective_tracking_candidate_count": 1,
            "candidates": [candidate],
            "interpretation": "Historical metrics are exploratory only; future validation remains required.",
        }

    def test_target_independent_report_is_number_safe_and_exploratory(self):
        messages = format_target_independent_research_messages(
            self._target_independent_report_fixture(),
            "https://github.com/example/run",
            "general-automation-state",
        )
        self.assertEqual(len(messages), 1)
        self.assertIn("HEDEF BAĞIMSIZ", messages[0])
        self.assertIn("Skor(c)=SUM 1/(1*abs(v-c)+1)", messages[0])
        self.assertIn("walk-forward 0.700/6", messages[0])
        self.assertIn("5-kat CV 0.650/6", messages[0])
        self.assertIn("bağımsız holdout değildir", messages[0])
        self.assertIn("Gelecek çekiliş doğrulaması yapılmadı", messages[0])
        self.assertIn("İzole gün 2026-12-01 puanlamaya alınmadı", messages[0])
        self.assertNotIn('"numbers"', messages[0])
        self.assertNotIn('"predicted_numbers"', messages[0])
        self.assertNotIn('"execution_spec"', messages[0])

    def test_target_independent_telegram_formatter_accepts_arbitrary_precision_parameters(self):
        candidate = target_independent.candidate_at(10 ** 100)
        expression = telegram_report._target_independent_formula_description(candidate)
        self.assertIn(candidate["parameters"]["scale"], expression)
        weight_key = (
            "distance_weight"
            if candidate["family"] == "distance_kernel"
            else "age_weight"
        )
        self.assertIn(candidate["parameters"][weight_key], expression)

    def test_target_independent_report_paginates_maximum_sixty_four_candidate_batch(self):
        report = self._target_independent_report_fixture()
        template = report["candidates"][0]
        candidates = []
        for index in range(164, 228):
            candidate = target_independent.candidate_at(index)
            candidate.update({
                "synthetic_tests": copy.deepcopy(template["synthetic_tests"]),
                "walk_forward": copy.deepcopy(template["walk_forward"]),
                "time_ordered_cross_validation": copy.deepcopy(
                    template["time_ordered_cross_validation"]
                ),
                "discovery_target_date": template["discovery_target_date"],
                "discovery_archive_sha256": template["discovery_archive_sha256"],
                "discovery_window_start_date": template["discovery_window_start_date"],
                "discovery_window_end_date": template["discovery_window_end_date"],
                "discovery_window_draw_count": template["discovery_window_draw_count"],
                "discovered_at_utc": template["discovered_at_utc"],
            })
            candidates.append(candidate)
        report.update({
            "candidate_index_start": 164,
            "candidate_index_end_exclusive": 228,
            "candidate_count": 64,
            "total_candidates_tested": 228,
            "prospective_tracking_candidate_count": 64,
            "candidates": candidates,
        })
        messages = format_target_independent_research_messages(report)
        self.assertGreater(len(messages), 1)
        self.assertTrue(all(len(message) <= 3800 for message in messages))
        self.assertIn("devam", messages[1])
        self.assertIn("6/6 kanıtı iddia edilmiyor", messages[0])

    def test_target_independent_report_rejects_scoring_of_the_isolated_target(self):
        report = self._target_independent_report_fixture()
        report["test_end_date"] = report["isolated_target_date"]
        with self.assertRaisesRegex(ValueError, "exclude the isolated target"):
            format_target_independent_research_messages(report)
        report = self._target_independent_report_fixture()
        report["active_target_excluded_from_scoring"] = False
        with self.assertRaisesRegex(ValueError, "exclude the isolated target"):
            format_target_independent_research_messages(report)
    def test_target_independent_report_rejects_any_predictive_claim_or_exposure(self):
        report = self._target_independent_report_fixture()
        report["predictive_evidence"] = True
        with self.assertRaisesRegex(ValueError, "predictive_evidence"):
            format_target_independent_research_messages(report)
        report = self._target_independent_report_fixture()
        report["target_values_exposed_to_candidate_generation"] = True
        with self.assertRaisesRegex(ValueError, "target_values_exposed"):
            format_target_independent_research_messages(report)

    def _forward_tracking_fixture(self):
        return {
            "schema_version": 1,
            "purpose": "APPEND_ONLY_PROSPECTIVE_FORWARD_FORMULA_MONITORING",
            "status": "UPDATED",
            "updated": True,
            "active_target_date": "2026-12-05",
            "activation_target_date": "2026-12-01",
            "registered_formula_count": 1,
            "skipped_out_of_order_candidate_count": 0,
            "tracked_formula_count": 2,
            "new_forward_draw_evaluations": 2,
            "reverse_formulas_tracked": 0,
            "formula_summaries": [
                {
                    "formula_id": "a" * 64,
                    "source": "GENERAL/target-independent-symbolic-discovery",
                    "source_entry_id": 7,
                    "discovery_target_date": "2026-12-05",
                    "registration_date": "2026-12-05",
                    "pre_registration_evaluation_count": 0,
                    "evaluation_count": 0,
                    "newly_registered_this_run": True,
                    "new_evaluations_this_run": 0,
                    "first_evaluated_date": None,
                    "last_evaluated_date": None,
                    "mean_hits_out_of_6": None,
                    "uniform_random_expected_hits_out_of_6": 0.6,
                    "mean_minus_random_baseline": None,
                    "hit_distribution": {
                        "0": 0, "1": 0, "2": 0, "3": 0,
                        "4": 0, "5": 0, "6": 0,
                    },
                },
                {
                    "formula_id": "b" * 64,
                    "source": "GENERAL/open-research",
                    "source_entry_id": 8,
                    "discovery_target_date": "2026-12-01",
                    "registration_date": "2026-12-02",
                    "pre_registration_evaluation_count": 1,
                    "evaluation_count": 2,
                    "newly_registered_this_run": False,
                    "new_evaluations_this_run": 2,
                    "first_evaluated_date": "2026-12-04",
                    "last_evaluated_date": "2026-12-05",
                    "mean_hits_out_of_6": 2.0,
                    "uniform_random_expected_hits_out_of_6": 0.6,
                    "mean_minus_random_baseline": 1.4,
                    "hit_distribution": {
                        "0": 0, "1": 0, "2": 2, "3": 0,
                        "4": 0, "5": 0, "6": 0,
                    },
                },
            ],
            "notification_recommended": True,
            "target_numbers_stored": False,
            "predicted_numbers_stored": False,
            "target_values_sent_to_model": False,
            "tracking_results_added_to_model_context": False,
            "predictive_claim": False,
            "method_registry_modified": False,
        }

    def test_forward_formula_tracking_message_reports_metrics_without_number_sets(self):
        report = self._forward_tracking_fixture()
        messages = format_forward_formula_tracking_messages(
            report,
            "https://github.com/example/run",
            "general-automation-state",
        )
        self.assertEqual(len(messages), 1)
        message = messages[0]
        self.assertIn("İleriye dönük formül ölçümü", message)
        self.assertIn("Ortalama isabet: 2.000/6", message)
        self.assertIn("Rastgele referans: 0.600/6", message)
        self.assertIn("Yeni ileriye dönük test: 2", message)
        self.assertIn("Kaynak: GENERAL/target-independent-symbolic-discovery", message)
        self.assertIn("Kayıt öncesi arşiv tekrarı (prospektif kanıt sayılmadı): 1", message)
        self.assertIn("Ters yön formülleri", message)
        self.assertIn("tahmin üstünlüğü", message)
        self.assertNotIn('"numbers"', message)
        self.assertNotIn('"predicted_numbers"', message)
        self.assertNotIn('"execution_spec"', message)
        self.assertNotIn("a" * 64, message)

    def test_forward_formula_tracking_message_rejects_invalid_skipped_candidate_count(self):
        report = self._forward_tracking_fixture()
        report["skipped_out_of_order_candidate_count"] = -1
        with self.assertRaisesRegex(ValueError, "skipped_out_of_order_candidate_count"):
            format_forward_formula_tracking_messages(report)

    def test_forward_formula_tracking_message_accepts_late_registration_of_frozen_candidate(self):
        report = self._forward_tracking_fixture()
        report["formula_summaries"][0]["discovery_target_date"] = "2026-11-20"
        report["formula_summaries"][0]["registration_date"] = "2026-12-05"
        messages = format_forward_formula_tracking_messages(report)
        self.assertIn("Keşif hedefi: 2026-11-20", messages[0])
        self.assertIn("Kayıt tarihi (UTC): 2026-12-05", messages[0])

    def test_forward_formula_tracking_message_rejects_pre_registration_scoring(self):
        report = self._forward_tracking_fixture()
        report["formula_summaries"][1]["registration_date"] = "2026-12-04"
        with self.assertRaisesRegex(ValueError, "registration chronology"):
            format_forward_formula_tracking_messages(report)

    def test_forward_formula_tracking_message_rejects_unknown_source(self):
        report = self._forward_tracking_fixture()
        report["formula_summaries"][0]["source"] = "user/manual-formula"
        with self.assertRaisesRegex(ValueError, "source provenance"):
            format_forward_formula_tracking_messages(report)

    def test_forward_formula_tracking_message_fails_closed_on_target_exposure(self):
        report = self._forward_tracking_fixture()
        report["target_numbers_stored"] = True
        with self.assertRaisesRegex(ValueError, "safety contract"):
            format_forward_formula_tracking_messages(report)

    def test_forward_formula_tracking_message_rejects_inconsistent_registration_totals(self):
        report = self._forward_tracking_fixture()
        report["formula_summaries"][0]["newly_registered_this_run"] = False
        with self.assertRaisesRegex(ValueError, "new-result totals"):
            format_forward_formula_tracking_messages(report)

    def test_forward_formula_tracking_cli_uses_nonblocking_delivery_after_validation(self):
        with tempfile.TemporaryDirectory() as temp:
            report_path = Path(temp) / "forward-tracking-report.json"
            report_path.write_text(
                json.dumps(self._forward_tracking_fixture()), encoding="utf-8"
            )
            argv = [
                "telegram_report.py", "--title", "Formül takibi",
                "--status", "success", "--branch", "general-automation-state",
                "--run-url", "https://github.com/example/run",
                "--kind", "forward-tracking", "--report-log", str(report_path),
                "--non-blocking-delivery",
            ]
            output = io.StringIO()
            with (
                patch.object(sys, "argv", argv),
                patch.dict(os.environ, {
                    "TELEGRAM_BOT_TOKEN": "test-token",
                    "TELEGRAM_CHAT_ID": "12345",
                }, clear=True),
                patch.object(telegram_report, "_send_message") as send,
                redirect_stdout(output),
            ):
                exit_code = telegram_report.main()
            self.assertEqual(exit_code, 0)
            send.assert_called_once()
            self.assertIn("TELEGRAM RAPOR TESLİMİ: BAŞARILI", output.getvalue())


    def test_candidate_report_is_turkish_and_includes_experimental_caveat(self):
        report = {"forward_walk_forward": {"baselines": {
            "abc_transition_to_c": {"evaluated_draws": 12, "mean_hits_out_of_6": 0.7}
        }}}
        message = format_message("Yöntem Adayı Değerlendirmesi", "success", "https://github.com/example/run", "main", "candidates", report)
        self.assertIn("0.700/6 ortalama isabet", message)
        self.assertIn("Yalnızca deneysel", message)
        self.assertIn("Ters kronolojik sonuçlar", message)
        self.assertNotIn("SUCCESS", message)
        self.assertNotIn("Branch:", message)

    def test_walkforward_report_states_only_active_scope(self):
        report = {
            "current_target_excluded_from_scoring": True,
            "current_target_numbers_used_for_scoring": False,
            "current_target_numbers_exposed": False,
            "pre_target_history_records": 100,
            "regime_counts": {"R60": 99},
            "only_active_scope_evaluated": True,
            "regimes": {"R60": {
                "status": "EVALUATED",
                "pre_target_history_records": 99,
                "number_pool_size": 60,
                "random_uniform_expected_hits_out_of_6": 0.6,
                "forward_walk_forward": {"baselines": {
                    "frequency_top6": {"evaluated_draws": 5, "mean_hits_out_of_6": 0.6}
                }},
                "time_ordered_cross_validation": {"baselines": {}},
            }},
        }
        message = format_message("Kronolojik Değerlendirme", "success", "https://github.com/example/run", "main", "walkforward", report)
        self.assertIn("Hedef çekiliş izolasyonu: BAŞARILI", message)
        self.assertIn("uygulanmış değil", message)
        self.assertIn("R60 rejimi:", message)
        self.assertIn("0.600/6 (1–60 sayı havuzu; 36/60)", message)
        self.assertIn("Yalnızca 2 Ağustos 2020 ve sonrası", message)
        self.assertIn("tahmin kanıtı değildir", message)
        self.assertNotIn("Target isolation", message)
        self.assertNotIn("54", message)

    def test_failure_message_is_turkish_and_links_logs(self):
        message = format_message("Güvenlik Testi", "failure", "https://github.com/example/run", "main")
        self.assertIn("Sonuç: BAŞARISIZ", message)
        self.assertIn("Hata ayrıntıları", message)
        self.assertIn("https://github.com/example/run", message)
        self.assertNotIn("Result:", message)

    def test_skipped_global_lock_message_is_not_success_or_failure(self):
        message = format_message(
            "SKIPPED_GLOBAL_LOCK: Global NVIDIA kilidi etkin",
            "skipped",
            "https://github.com/example/run",
            "main",
        )
        self.assertIn("⏭ ATLANDI", message)
        self.assertIn("Sonuç: ATLANDI", message)
        self.assertIn("Araştırma çalıştırılmadı", message)
        self.assertIn("global NVIDIA güvenlik kilidi etkin", message)
        self.assertIn("https://github.com/example/run", message)
        self.assertNotIn("BAŞARILI", message)
        self.assertNotIn("BAŞARISIZ", message)

    def _offline_report_fixture(self):
        spec = {
            "schema_version": 1,
            "score_expression": {
                "op": "aggregate_history_numbers",
                "aggregate": "count",
                "expression": {
                    "op": "eq",
                    "left": {"op": "var", "name": "value"},
                    "right": {"op": "var", "name": "candidate"},
                },
            },
        }
        encoded = json.dumps(
            spec, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
        proposal = {
            "hypothesis_id": "HYP-001",
            "discovery_direction": "forward",
            "proposed_family": "A→T",
            "formal_execution_spec": spec,
            "exact_definition": (
                "Formal DSL definition: score(candidate) = "
                + _render_expression(spec["score_expression"]) + "."
            ),
            "status": "PROPOSAL_ONLY",
            "execution_ready": False,
            "registry_write_allowed": False,
        }
        candidate = {
            "hypothesis_id": "HYP-001",
            "family": "A→T",
            "template_id": "at_exact_historical_frequency",
            "proposal": proposal,
            "execution_spec": spec,
            "specification_sha256": hashlib.sha256(encoded).hexdigest(),
            "training_signal": {
                "distinct_score_values": 3,
                "score_range": 8,
                "training_draw_count": 50,
                "selection_source": "training_prefix_only",
                "validation_data_used": False,
                "target_data_used": False,
            },
            "synthetic_tests": {
                "status": "PASS",
                "target_values_used": False,
                "real_archive_used": False,
            },
            "forward_walk_forward": {
                "mean_hits_out_of_6": 0.7,
                "uniform_random_expected_hits_out_of_6": 0.6,
                "validation_draw_count": 10,
                "predictive_claim": False,
            },
            "time_ordered_cross_validation": {
                "mean_hits_out_of_6": 0.65,
                "uniform_random_expected_hits_out_of_6": 0.6,
                "validation_draw_count": 10,
                "folds": 5,
                "predictive_claim": False,
            },
            "reverse_retrospective_only": {
                "status": "EVALUATED_RETROSPECTIVE_ONLY",
                "mean_hits_out_of_6": 0.55,
                "uniform_random_expected_hits_out_of_6": 0.6,
                "evaluated_draw_count": 10,
                "predictive_evidence": False,
            },
        }
        return {
            "schema_version": 1,
            "runner_version": "0.1.0",
            "status": "COMPLETED_EXPLORATORY_ONLY",
            "target_date": "2026-11-08",
            "training_draw_count": 50,
            "development_draw_count": 10,
            "candidate_count": 1,
            "candidate_selection": "NONE",
            "automatic_candidate_selection": False,
            "method_registry_modified": False,
            "target_numbers_exposed": False,
            "target_or_future_rows_used": False,
            "sealed_holdout_used": False,
            "development_interval_is_confirmatory": False,
            "candidates": [candidate],
        }

    def test_offline_research_report_shows_formulas_and_metrics_without_draw_values(self):
        messages = format_offline_research_messages(
            self._offline_report_fixture(),
            "https://github.com/example/run",
            "general-automation-state",
            "Çevrimdışı keşif",
        )
        self.assertEqual(len(messages), 2)
        self.assertIn("ÇEVRİMDIŞI MATEMATİKSEL KEŞİF", messages[0])
        self.assertIn("10 yeni çekiliş", messages[0])
        self.assertIn("A→T", messages[1])
        self.assertIn("HYP-001", messages[1])
        self.assertIn("AGGREGATE_HISTORY_NUMBERS", messages[1])
        self.assertIn("0.700/6", messages[1])
        self.assertIn("0.650/6", messages[1])
        self.assertIn("0.550/6", messages[1])
        self.assertIn("YOK", messages[0])
        self.assertNotIn("1, 2, 3, 4, 5, 6", "\n".join(messages))
        self.assertNotIn("predicted number", "\n".join(messages).lower())

    def test_offline_report_accepts_more_than_16_candidates_and_paginates_without_loss(self):
        report = self._offline_report_fixture()
        template = report["candidates"][0]
        candidates = []
        for number in range(1000, 1025):
            item = copy.deepcopy(template)
            hypothesis_id = f"HYP-{number}"
            item["hypothesis_id"] = hypothesis_id
            item["proposal"]["hypothesis_id"] = hypothesis_id
            candidates.append(item)
        report["candidates"] = candidates
        report["candidate_count"] = len(candidates)

        messages = format_offline_research_messages(report)
        self.assertGreater(len(messages), 2)
        self.assertTrue(all(len(message) <= 3800 for message in messages))
        combined = "\\n".join(messages)
        for number in range(1000, 1025):
            self.assertIn(f"HYP-{number}", combined)
        self.assertNotIn("predicted number", combined.lower())

    def test_offline_telegram_report_rejects_target_values_and_noncanonical_candidates(self):
        report = self._offline_report_fixture()
        report["target_numbers_exposed"] = True
        with self.assertRaisesRegex(ValueError, "target_numbers_exposed"):
            format_offline_research_messages(report)
        report = self._offline_report_fixture()
        report["candidates"][0]["proposal"]["execution_ready"] = True
        with self.assertRaisesRegex(ValueError, "non-executable DSL candidate"):
            format_offline_research_messages(report)

    def _run_offline_cli(
        self, root, report, *, non_blocking=True, kind="offline", status="success"
    ):
        report_path = Path(root) / "offline-report.json"
        report_path.write_text(json.dumps(report), encoding="utf-8")
        argv = [
            "telegram_report.py",
            "--title", "GENERAL çevrimdışı matematiksel keşif",
            "--status", status,
            "--branch", "general-automation-state",
            "--run-url", "https://github.com/example/run",
            "--kind", kind,
            "--report-log", str(report_path),
        ]
        if non_blocking:
            argv.append("--non-blocking-delivery")
        return argv

    def test_nonblocking_delivery_failure_does_not_fail_a_validated_report(self):
        with tempfile.TemporaryDirectory() as temp:
            argv = self._run_offline_cli(temp, self._offline_report_fixture())
            output = io.StringIO()
            with (
                patch.object(sys, "argv", argv),
                patch.dict(os.environ, {
                    "TELEGRAM_BOT_TOKEN": "test-token",
                    "TELEGRAM_CHAT_ID": "12345",
                }, clear=True),
                patch.object(telegram_report, "_send_message", side_effect=SystemExit("simulated delivery failure")),
                redirect_stdout(output),
            ):
                exit_code = telegram_report.main()
            self.assertEqual(exit_code, 0)
            self.assertIn("TELEGRAM DELIVERY WARNING: 0/2", output.getvalue())
            self.assertIn("Araştırma güvenlik kontrolleri doğrulandığı için devam edebilir", output.getvalue())

    def test_nonblocking_mode_does_not_bypass_offline_report_safety_validation(self):
        with tempfile.TemporaryDirectory() as temp:
            report = self._offline_report_fixture()
            report.pop("automatic_candidate_selection")
            argv = self._run_offline_cli(temp, report)
            with (
                patch.object(sys, "argv", argv),
                patch.dict(os.environ, {
                    "TELEGRAM_BOT_TOKEN": "test-token",
                    "TELEGRAM_CHAT_ID": "12345",
                }, clear=True),
                patch.object(telegram_report, "_send_message") as send,
            ):
                with self.assertRaisesRegex(ValueError, "automatic_candidate_selection"):
                    telegram_report.main()
            send.assert_not_called()

    def test_nonblocking_mode_treats_missing_delivery_secrets_as_notification_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            argv = self._run_offline_cli(temp, self._offline_report_fixture())
            output = io.StringIO()
            with (
                patch.object(sys, "argv", argv),
                patch.dict(os.environ, {}, clear=True),
                patch.object(telegram_report, "_send_message") as send,
                redirect_stdout(output),
            ):
                exit_code = telegram_report.main()
            self.assertEqual(exit_code, 0)
            self.assertIn("TELEGRAM DELIVERY WARNING: 0/2", output.getvalue())
            send.assert_not_called()

    def test_delivery_remains_fail_closed_without_nonblocking_flag(self):
        with tempfile.TemporaryDirectory() as temp:
            argv = self._run_offline_cli(temp, self._offline_report_fixture(), non_blocking=False)
            with (
                patch.object(sys, "argv", argv),
                patch.dict(os.environ, {
                    "TELEGRAM_BOT_TOKEN": "test-token",
                    "TELEGRAM_CHAT_ID": "12345",
                }, clear=True),
                patch.object(telegram_report, "_send_message", side_effect=SystemExit("simulated delivery failure")),
            ):
                with self.assertRaisesRegex(SystemExit, "simulated delivery failure"):
                    telegram_report.main()

    def test_nonblocking_flag_is_rejected_for_other_report_kinds_and_statuses(self):
        invalid_combinations = (
            ("status", "success"),
            ("candidates", "success"),
            ("walkforward", "success"),
            ("research", "success"),
            ("offline", "failure"),
            ("offline", "cancelled"),
            ("forward-tracking", "failure"),
            ("forward-tracking", "cancelled"),
            ("target-independent", "failure"),
            ("target-independent", "cancelled"),
        )
        for kind, status in invalid_combinations:
            with self.subTest(kind=kind, status=status):
                with tempfile.TemporaryDirectory() as temp:
                    argv = self._run_offline_cli(
                        temp,
                        self._offline_report_fixture(),
                        kind=kind,
                        status=status,
                    )
                    stderr = io.StringIO()
                    with (
                        patch.object(sys, "argv", argv),
                        patch.dict(os.environ, {}, clear=True),
                        patch.object(telegram_report, "_send_message") as send,
                        redirect_stderr(stderr),
                    ):
                        with self.assertRaises(SystemExit) as raised:
                            telegram_report.main()
                    self.assertEqual(raised.exception.code, 2)
                    self.assertIn(
                        "--non-blocking-delivery is only valid for successful offline, chronological, forward-tracking, or target-independent reports.",
                        stderr.getvalue(),
                    )
                    send.assert_not_called()

    def test_research_reports_are_separate_and_hide_all_draw_values(self):
        spec_a = "a" * 64
        spec_b = "b" * 64
        report = {
            "status": "EVALUATED_EXPLORATORY_FIXED_SPEC",
            "target_date": "2026-10-29",
            "current_isolated_target_included": False,
            "current_target_numbers_exposed": False,
            "target_or_future_rows_used": False,
            "per_draw_target_numbers_reported": False,
            "candidate_rankings_reported": False,
            "validation_start_date": "2021-01-01",
            "validation_end_date": "2021-01-03",
            "candidate_selection": {
                "forward_hypothesis_id": "FWD-001",
                "forward_spec_sha256": spec_a,
                "reverse_hypothesis_id": "REV-001",
                "reverse_spec_sha256": spec_b,
            },
            "forward_walk_forward": {
                "validation_draw_count": 2,
                "mean_hits_out_of_6": 0.7,
                "uniform_random_expected_hits_out_of_6": 0.6,
                "per_draw": [{
                    "test_date": "2021-01-01", "direction": "forward",
                    "hypothesis_id": "FWD-001", "spec_sha256": spec_a,
                    "training_draw_count": 40, "hit_column_positions_1_to_6": [1, 4],
                    "hit_count": 2, "target_numbers_reported": False,
                    "predicted_number_values_reported": False,
                }, {
                    "test_date": "2021-01-03", "direction": "forward",
                    "hypothesis_id": "FWD-001", "spec_sha256": spec_a,
                    "training_draw_count": 41, "hit_column_positions_1_to_6": [],
                    "hit_count": 0, "target_numbers_reported": False,
                    "predicted_number_values_reported": False,
                }],
            },
            "time_ordered_cross_validation": {"folds": 2, "mean_hits_out_of_6": 0.65},
            "reverse_discovered_candidate_holdout": {
                "predictive_evidence": False, "test_draw_count": 2,
                "first_test_date": "2021-01-05", "last_test_date": "2021-01-02",
                "mean_hits_out_of_6": 0.5, "uniform_random_expected_hits_out_of_6": 0.6,
                "per_draw": [{
                    "test_date": "2021-01-05", "direction": "reverse_retrospective",
                    "hypothesis_id": "REV-001", "spec_sha256": spec_b,
                    "later_training_draw_count": 45, "hit_column_positions_1_to_6": [2],
                    "hit_count": 1, "target_numbers_reported": False,
                    "predicted_number_values_reported": False,
                }, {
                    "test_date": "2021-01-02", "direction": "reverse_retrospective",
                    "hypothesis_id": "REV-001", "spec_sha256": spec_b,
                    "later_training_draw_count": 46, "hit_column_positions_1_to_6": [3],
                    "hit_count": 1, "target_numbers_reported": False,
                    "predicted_number_values_reported": False,
                }],
            },
            "reverse_time_ordered_cross_validation": {"folds": 2, "mean_hits_out_of_6": 0.48, "predictive_evidence": False},
        }
        forward, reverse = format_research_messages(
            report, "https://github.com/example/run", "main", "Otonom araştırma"
        )
        self.assertIn("İLERİ YÖN", forward)
        self.assertIn("2021-01-01: 2/6", forward)
        self.assertIn("sütunlar: 1, 4", forward)
        self.assertIn("referans geçmiş: 40", forward)
        self.assertIn("TERS YÖN / RETROSPEKTİF", reverse)
        self.assertIn("yalnızca retrospektif stres testidir", reverse)
        self.assertIn("referans geçmiş: 45", reverse)
        self.assertNotIn("numbers", forward.lower())
        self.assertNotIn("numbers", reverse.lower())
        self.assertNotIn("[1, 2, 3, 4, 5, 6]", forward + reverse)
        self.assertNotIn("Predicted", forward + reverse)

    def test_research_report_fails_closed_if_reverse_is_not_retrospective(self):
        report = {
            "status": "EVALUATED_EXPLORATORY_FIXED_SPEC",
            "target_date": "2026-10-29",
            "current_isolated_target_included": False,
            "current_target_numbers_exposed": False,
            "target_or_future_rows_used": False,
            "per_draw_target_numbers_reported": False,
            "candidate_rankings_reported": False,
            "candidate_selection": {
                "forward_hypothesis_id": "FWD-001",
                "forward_spec_sha256": "a" * 64,
                "reverse_hypothesis_id": "REV-001",
                "reverse_spec_sha256": "b" * 64,
            },
            "forward_walk_forward": {},
            "reverse_discovered_candidate_holdout": {"predictive_evidence": True},
            "time_ordered_cross_validation": {},
            "reverse_time_ordered_cross_validation": {},
        }
        with self.assertRaisesRegex(ValueError, "retrospective-only"):
            format_research_messages(report)

    def test_research_report_rejects_predictive_reverse_cv(self):
        report = self._valid_research_fixture()
        report["reverse_time_ordered_cross_validation"]["predictive_evidence"] = True
        with self.assertRaisesRegex(ValueError, "Reverse cross-validation"):
            format_research_messages(report)

    def test_research_report_rejects_non_finite_hit_metrics(self):
        report = self._valid_research_fixture()
        report["forward_walk_forward"]["mean_hits_out_of_6"] = float("nan")
        with self.assertRaisesRegex(ValueError, "finite hit metric"):
            format_research_messages(report)

    def test_research_report_rejects_target_or_pre_scope_dates(self):
        report = self._valid_research_fixture()
        report["forward_walk_forward"]["per_draw"][0]["test_date"] = report["target_date"]
        with self.assertRaisesRegex(ValueError, "pre-target 6-of-60 scope"):
            format_research_messages(report)

    def test_research_report_rejects_overlapping_or_unordered_holdouts(self):
        report = self._valid_research_fixture()
        report["reverse_discovered_candidate_holdout"]["per_draw"][1]["test_date"] = "2021-01-03"
        with self.assertRaisesRegex(ValueError, "overlapping holdout dates"):
            format_research_messages(report)

    @staticmethod
    def _valid_research_fixture():
        spec_a = "a" * 64
        spec_b = "b" * 64
        return {
            "status": "EVALUATED_EXPLORATORY_FIXED_SPEC",
            "target_date": "2026-10-29",
            "current_isolated_target_included": False,
            "current_target_numbers_exposed": False,
            "target_or_future_rows_used": False,
            "per_draw_target_numbers_reported": False,
            "candidate_rankings_reported": False,
            "validation_start_date": "2021-01-01",
            "validation_end_date": "2021-01-03",
            "candidate_selection": {
                "forward_hypothesis_id": "FWD-001",
                "forward_spec_sha256": spec_a,
                "reverse_hypothesis_id": "REV-001",
                "reverse_spec_sha256": spec_b,
            },
            "forward_walk_forward": {
                "validation_draw_count": 2,
                "mean_hits_out_of_6": 0.7,
                "uniform_random_expected_hits_out_of_6": 0.6,
                "per_draw": [{
                    "test_date": "2021-01-01", "direction": "forward",
                    "hypothesis_id": "FWD-001", "spec_sha256": spec_a,
                    "training_draw_count": 40, "hit_column_positions_1_to_6": [1],
                    "hit_count": 1, "target_numbers_reported": False,
                    "predicted_number_values_reported": False,
                }, {
                    "test_date": "2021-01-03", "direction": "forward",
                    "hypothesis_id": "FWD-001", "spec_sha256": spec_a,
                    "training_draw_count": 41, "hit_column_positions_1_to_6": [],
                    "hit_count": 0, "target_numbers_reported": False,
                    "predicted_number_values_reported": False,
                }],
            },
            "time_ordered_cross_validation": {"folds": 2, "mean_hits_out_of_6": 0.65},
            "reverse_discovered_candidate_holdout": {
                "predictive_evidence": False, "test_draw_count": 2,
                "first_test_date": "2021-02-02", "last_test_date": "2021-02-01",
                "mean_hits_out_of_6": 0.5, "uniform_random_expected_hits_out_of_6": 0.6,
                "per_draw": [{
                    "test_date": "2021-02-02", "direction": "reverse_retrospective",
                    "hypothesis_id": "REV-001", "spec_sha256": spec_b,
                    "later_training_draw_count": 45, "hit_column_positions_1_to_6": [2],
                    "hit_count": 1, "target_numbers_reported": False,
                    "predicted_number_values_reported": False,
                }, {
                    "test_date": "2021-02-01", "direction": "reverse_retrospective",
                    "hypothesis_id": "REV-001", "spec_sha256": spec_b,
                    "later_training_draw_count": 46, "hit_column_positions_1_to_6": [3],
                    "hit_count": 1, "target_numbers_reported": False,
                    "predicted_number_values_reported": False,
                }],
            },
            "reverse_time_ordered_cross_validation": {
                "folds": 2, "mean_hits_out_of_6": 0.48, "predictive_evidence": False,
            },
        }

    def test_pretty_printed_evaluation_json_is_read_as_one_document(self):
        payload = {"status": "EVALUATED_EXPLORATORY_FIXED_SPEC", "detail": {"folds": 5}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.json"
            path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            self.assertEqual(read_report(path), payload)


if __name__ == "__main__":
    unittest.main()
