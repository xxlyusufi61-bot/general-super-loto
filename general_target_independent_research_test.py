import json
import random
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import general_research_memory as research_memory
import general_target_independent_research as research


def synthetic_archive(count=80):
    start = date(2020, 8, 2)
    rng = random.Random(20261210)
    return [
        {
            "date": (start + timedelta(days=3 * index)).isoformat(),
            "numbers": sorted(rng.sample(range(1, 61), 6)),
        }
        for index in range(count)
    ]


class TargetIndependentResearchTests(unittest.TestCase):
    def test_catalogue_is_deterministic_and_does_not_depend_on_archive_values(self):
        first = research.candidate_at(0)
        same = research.candidate_at(0)
        changed = research.candidate_at(0)
        self.assertEqual(first, same)
        self.assertEqual(first, changed)
        self.assertEqual(first["family"], "distance_kernel")
        self.assertEqual(research.candidate_at(1)["family"], "recency_distance_kernel")
        self.assertEqual(research.candidate_at(0)["parameters"]["distance_weight"], 1)
        self.assertEqual(research.candidate_at(1)["parameters"]["age_weight"], 1)
        self.assertEqual(research.candidate_at(2)["parameters"]["age_weight"], 1)
        self.assertEqual(research.candidate_at(2)["family"], "age_additive_distance_kernel")
        self.assertEqual(research.candidate_at(3)["family"], "distance_kernel")
        # Preserve the v4 row-major parameter mapping: weight changes at
        # each adjacent parameter pair, while scale advances after a full
        # LEGACY_PARAMETER_SCALE-sized weight row.
        self.assertEqual(
            research.candidate_at(3)["parameters"]["scale"],
            research._legacy_parameter_value(0),
        )
        self.assertEqual(
            research.candidate_at(3)["parameters"]["distance_weight"],
            research._legacy_parameter_value(1),
        )
        self.assertEqual(
            research.candidate_at(6)["parameters"]["distance_weight"],
            research._legacy_parameter_value(2),
        )
        scale_row_start = (
            research.CATALOGUE_PER_PARAMETER_PAIR
            * research.LEGACY_PARAMETER_SCALE
        )
        self.assertEqual(
            research.candidate_at(scale_row_start)["parameters"]["scale"],
            research._legacy_parameter_value(1),
        )
        self.assertEqual(
            research.candidate_at(scale_row_start)["parameters"]["distance_weight"],
            research._legacy_parameter_value(0),
        )
        self.assertNotEqual(
            research.candidate_at(research.LEGACY_CANDIDATE_PREFIX_COUNT - 1),
            research.candidate_at(research.LEGACY_CANDIDATE_PREFIX_COUNT),
        )
        extension = research.candidate_at(research.LEGACY_CANDIDATE_PREFIX_COUNT)
        self.assertGreater(int(extension["parameters"]["scale"]), 100_000)
        self.assertTrue(extension["candidate_id"].startswith("TIR-"))
        self.assertEqual(research._unpair_catalogue_coordinate(0), (0, 0))
        self.assertEqual(research._unpair_catalogue_coordinate(1), (1, 0))
        self.assertEqual(research._unpair_catalogue_coordinate(2), (0, 1))
        self.assertTrue(research.catalogue_available(research.empty_memory()))
        legacy_memory = research.empty_memory()
        legacy_memory["runner_version"] = "0.4.0"
        self.assertIs(research.validate_memory_document(legacy_memory), legacy_memory)
        distant = research.candidate_at(10 ** 100)
        self.assertEqual(distant["catalogue_index"], 10 ** 100)
        self.assertGreater(int(distant["parameters"]["scale"]), 0)
        self.assertTrue(distant["candidate_id"].startswith("TIR-"))
        self.assertEqual(
            len({
                research.candidate_at(index)["specification_sha256"]
                for index in (0, 1, 2, 3, 4, 62, 121, 180)
            }),
            8,
        )

    def test_catalogue_does_not_define_any_modular_or_mod5_projection(self):
        self.assertEqual(
            research.FAMILIES,
            (
                "distance_kernel",
                "recency_distance_kernel",
                "age_additive_distance_kernel",
            ),
        )

        def walk(node):
            if isinstance(node, dict):
                self.assertNotEqual(node.get("op"), "mod")
                for value in node.values():
                    walk(value)
            elif isinstance(node, list):
                for value in node:
                    walk(value)

        for index in (0, 1, 2, 3, 62, 121, 10 ** 100):
            candidate = research.candidate_at(index)
            self.assertNotIn("modulus", candidate["parameters"])
            walk(candidate["execution_spec"])

    def test_candidate_provenance_requires_exact_scope_window_and_post_target_utc_time(self):
        rows = synthetic_archive(80)
        pre_target_rows = rows[:-1]
        discovery_target = rows[-1]["date"]
        candidate = research.candidate_at(0)
        metrics, cv_metrics = research._evaluate_candidate(
            pre_target_rows,
            candidate["execution_spec"],
        )
        candidate.update({
            "synthetic_tests": {
                "status": "PASS",
                "synthetic_cases": 3,
                "ranked_values_checked": 60,
            },
            "walk_forward": metrics,
            "time_ordered_cross_validation": cv_metrics,
            "discovery_target_date": discovery_target,
            "discovery_archive_sha256": research._sha(
                research._canonical(pre_target_rows)
            ),
            "discovery_window_start_date": pre_target_rows[0]["date"],
            "discovery_window_end_date": pre_target_rows[-1]["date"],
            "discovery_window_draw_count": len(pre_target_rows),
            "discovered_at_utc": datetime.combine(
                date.fromisoformat(discovery_target),
                datetime.min.time(),
                tzinfo=timezone.utc,
            ).isoformat(),
        })
        research._validate_candidate_record(candidate)

        predating_time = json.loads(json.dumps(candidate))
        predating_time["discovered_at_utc"] = datetime.combine(
            date.fromisoformat(discovery_target) - timedelta(days=1),
            datetime.min.time(),
            tzinfo=timezone.utc,
        ).isoformat()
        with self.assertRaisesRegex(
            research.TargetIndependentResearchError,
            "must be UTC and not predate",
        ):
            research._validate_candidate_record(predating_time)

        wrong_metric_window = json.loads(json.dumps(candidate))
        wrong_metric_window["discovery_window_draw_count"] = 50
        with self.assertRaisesRegex(
            research.TargetIndependentResearchError,
            "does not match its exact discovery window",
        ):
            research._validate_candidate_record(wrong_metric_window)

        wrong_scope_start = json.loads(json.dumps(candidate))
        wrong_scope_start["discovery_window_start_date"] = "2020-08-01"
        with self.assertRaisesRegex(
            research.TargetIndependentResearchError,
            "provenance is inconsistent",
        ):
            research._validate_candidate_record(wrong_scope_start)

    def test_candidate_specs_pass_execution_and_synthetic_contract_validation(self):
        indices = (
            0, 1, 2, 3, 61, 62, 120, 121, 179,
            180, research.CATALOGUE_PER_PARAMETER_PAIR * 99999,
            10 ** 100,
        )
        for index in indices:
            candidate = research.candidate_at(index)
            spec = research.engine.validate_execution_spec(
                candidate["execution_spec"],
                allow_arbitrary_precision=True,
            )
            self.assertEqual(spec, candidate["execution_spec"])
            result = research.engine.run_synthetic_contract_tests(
                spec,
                allow_arbitrary_precision=True,
            )
            self.assertEqual(result["status"], "PASS")

    def test_historical_walk_forward_uses_only_earlier_prefix_and_returns_aggregates(self):
        rows = [
            {**row, "sequence_index": index}
            for index, row in enumerate(synthetic_archive(80))
        ]
        spec = research.candidate_at(0)["execution_spec"]
        metrics, cv_metrics = research._evaluate_candidate(rows, spec)
        self.assertEqual(metrics["validation_draw_count"], 40)
        self.assertGreaterEqual(metrics["mean_hits_out_of_6"], 0)
        self.assertLessEqual(metrics["mean_hits_out_of_6"], 6)
        self.assertEqual(metrics["uniform_random_expected_hits_out_of_6"], 0.6)
        self.assertIs(metrics["predictive_evidence"], False)
        self.assertIs(metrics["independent_confirmation"], False)
        self.assertEqual(cv_metrics["fold_count"], 5)
        self.assertEqual(cv_metrics["validation_draw_count"], 40)
        self.assertIs(cv_metrics["predictive_evidence"], False)
        self.assertIs(cv_metrics["independent_confirmation"], False)
        self.assertNotIn("predicted_numbers", metrics)
        self.assertNotIn("drawn_numbers", metrics)

    def test_run_cycle_appends_one_batch_and_advances_without_new_draws(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive_path = root / "archive.json"
            memory_path = root / "research-memory.json"
            report_path = root / "report.json"
            archive_path.write_text(json.dumps(synthetic_archive()), encoding="utf-8")
            memory_path.write_text(
                json.dumps(research_memory.empty_memory(), ensure_ascii=False),
                encoding="utf-8",
            )

            first = research.run_cycle(
                archive_path=archive_path,
                memory_path=memory_path,
                report_path=report_path,
                batch_size=3,
            )
            self.assertEqual(first["status"], "COMPLETED_TARGET_INDEPENDENT_EXPLORATION")
            self.assertEqual(first["candidate_count"], 3)
            self.assertEqual(first["candidate_index_start"], 0)
            self.assertEqual(first["candidate_index_end_exclusive"], 3)
            self.assertIs(first["candidate_generation_used_archive_values"], False)
            self.assertIs(first["target_values_exposed_to_candidate_generation"], False)
            self.assertIs(first["candidate_selection"], "NONE")
            self.assertIs(first["predictive_evidence"], False)
            self.assertIs(first["active_target_excluded_from_scoring"], True)
            self.assertIs(first["active_target_numbers_used_for_scoring"], False)
            self.assertEqual(first["history_end_date"], synthetic_archive()[-2]["date"])
            self.assertEqual(first["test_end_date"], synthetic_archive()[-2]["date"])
            self.assertEqual(first["isolated_target_date"], synthetic_archive()[-1]["date"])

            second = research.run_cycle(
                archive_path=archive_path,
                memory_path=memory_path,
                report_path=report_path,
                batch_size=3,
            )
            self.assertEqual(second["candidate_index_start"], 3)
            self.assertEqual(second["candidate_index_end_exclusive"], 6)
            self.assertEqual(second["total_candidates_tested"], 6)

            saved = research_memory.load_memory(memory_path)
            state = saved["target_independent_research"]
            self.assertEqual(state["next_candidate_index"], 6)
            self.assertEqual(state["total_candidates_tested"], 6)
            self.assertEqual(state["total_batches"], 2)
            self.assertEqual(sum(state["family_test_counts"].values()), 6)
            self.assertEqual(len(state["promising_candidates"]), 6)
            self.assertEqual(
                [item["catalogue_index"] for item in state["promising_candidates"]],
                list(range(6)),
            )
            report = json.loads(report_path.read_text(encoding="utf-8"))
            serialized = json.dumps(report, ensure_ascii=False)
            self.assertNotIn("predicted_numbers", serialized)
            self.assertNotIn("drawn_numbers", serialized)
            self.assertNotIn('"numbers"', serialized)

    def test_latest_isolated_target_values_do_not_change_candidate_or_historical_scores(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            original_rows = synthetic_archive()
            changed_rows = json.loads(json.dumps(original_rows))
            changed_rows[-1]["numbers"] = [55, 56, 57, 58, 59, 60]
            original_archive = root / "archive-original.json"
            changed_archive = root / "archive-changed-target.json"
            original_archive.write_text(json.dumps(original_rows), encoding="utf-8")
            changed_archive.write_text(json.dumps(changed_rows), encoding="utf-8")
            original_memory = root / "memory-original.json"
            changed_memory = root / "memory-changed.json"
            original_memory.write_text(json.dumps(research_memory.empty_memory()), encoding="utf-8")
            changed_memory.write_text(json.dumps(research_memory.empty_memory()), encoding="utf-8")

            original = research.run_cycle(
                archive_path=original_archive,
                memory_path=original_memory,
                report_path=root / "original-report.json",
                batch_size=2,
            )
            changed = research.run_cycle(
                archive_path=changed_archive,
                memory_path=changed_memory,
                report_path=root / "changed-report.json",
                batch_size=2,
            )
            self.assertNotEqual(original["archive_sha256"], changed["archive_sha256"])
            self.assertEqual(original["isolated_target_date"], changed["isolated_target_date"])
            self.assertIs(original["active_target_excluded_from_scoring"], True)
            self.assertIs(changed["active_target_excluded_from_scoring"], True)
            self.assertEqual(len(original["candidates"]), len(changed["candidates"]))
            for original_candidate, changed_candidate in zip(
                original["candidates"], changed["candidates"]
            ):
                # Full-archive hashes and discovery timestamps are deliberately
                # excluded from candidate records; definitions, pre-target
                # provenance, and historical metrics must remain target-blind.
                self.assertEqual(
                    original_candidate["candidate_id"],
                    changed_candidate["candidate_id"],
                )
                self.assertEqual(
                    original_candidate["execution_spec"],
                    changed_candidate["execution_spec"],
                )
                self.assertEqual(
                    original_candidate["specification_sha256"],
                    changed_candidate["specification_sha256"],
                )
                self.assertEqual(
                    original_candidate["discovery_archive_sha256"],
                    changed_candidate["discovery_archive_sha256"],
                )
                self.assertEqual(
                    original_candidate["walk_forward"],
                    changed_candidate["walk_forward"],
                )
                self.assertEqual(
                    original_candidate["time_ordered_cross_validation"],
                    changed_candidate["time_ordered_cross_validation"],
                )
            self.assertEqual(
                original["test_end_date"],
                original_rows[-2]["date"],
            )
            self.assertLess(original["test_end_date"], original["isolated_target_date"])

    def test_append_rejects_cursor_rewind_or_mutation_of_promising_prefix(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "research-memory.json"
            path.write_text(json.dumps(research_memory.empty_memory()), encoding="utf-8")
            initial = research_memory.load_memory(path)["target_independent_research"]
            updated = json.loads(json.dumps(initial))
            updated["next_candidate_index"] = 1
            updated["total_candidates_tested"] = 1
            updated["total_batches"] = 1
            updated["family_test_counts"]["distance_kernel"] = 1
            history_rows = synthetic_archive(100)
            isolated_target_date = (
                date.fromisoformat(history_rows[-1]["date"]) + timedelta(days=3)
            ).isoformat()
            updated["last_batch"] = {
                "start_index": 0,
                "end_index": 1,
                "candidate_count": 1,
                "archive_sha256": "a" * 64,
                "discovery_archive_sha256": "b" * 64,
                "discovery_window_draw_count": len(history_rows),
                "family_test_counts": {
                    family: 1 if family == "distance_kernel" else 0
                    for family in research.FAMILIES
                },
                "history_start_date": "2020-08-02",
                "history_end_date": history_rows[-1]["date"],
                "test_start_date": history_rows[-30]["date"],
                "test_end_date": history_rows[-1]["date"],
                "isolated_target_date": isolated_target_date,
                "test_draw_count": 30,
                "mean_hits_out_of_6": 0.6,
                "random_baseline": 0.6,
                "created_at_utc": isolated_target_date + "T00:00:00+00:00",
                "candidate_generation_used_archive_values": False,
                "active_target_excluded_from_scoring": True,
                "active_target_numbers_used_for_scoring": False,
                "candidate_selection": "NONE",
                "predictive_evidence": False,
            }
            retained = research.candidate_at(0)
            retained.update({
                "discovery_target_date": isolated_target_date,
                "discovery_archive_sha256": "b" * 64,
                "discovery_window_start_date": history_rows[0]["date"],
                "discovery_window_end_date": history_rows[-1]["date"],
                "discovery_window_draw_count": len(history_rows),
                "discovered_at_utc": updated["last_batch"]["created_at_utc"],
                "synthetic_tests": {
                    "status": "PASS",
                    "synthetic_cases": 1,
                    "ranked_values_checked": 60,
                },
                "walk_forward": {
                    "validation_draw_count": 30,
                    "mean_hits_out_of_6": 0.6,
                    "standard_error_of_mean_hits": 0.1,
                    "uniform_random_expected_hits_out_of_6": 0.6,
                    "zero_hit_count": 0,
                    "six_hit_count": 0,
                    "predictive_evidence": False,
                    "independent_confirmation": False,
                },
                "time_ordered_cross_validation": {
                    "fold_count": 5,
                    "validation_draw_count": 30,
                    "mean_hits_out_of_6": 0.6,
                    "uniform_random_expected_hits_out_of_6": 0.6,
                    "predictive_evidence": False,
                    "independent_confirmation": False,
                },
            })
            updated["promising_candidates"].append(retained)
            research_memory.append_target_independent_research_memory(updated, path=path)
            saved = research_memory.load_memory(path)["target_independent_research"]

            wrong_total_family_counts = json.loads(json.dumps(saved))
            wrong_total_family_counts["family_test_counts"]["distance_kernel"] = 0
            wrong_total_family_counts["family_test_counts"]["recency_distance_kernel"] = 1
            with self.assertRaisesRegex(
                research.TargetIndependentResearchError,
                "family counters do not match the deterministic catalogue cursor",
            ):
                research.validate_memory_document(wrong_total_family_counts)

            wrong_batch_family_counts = json.loads(json.dumps(saved))
            wrong_batch_family_counts["last_batch"]["family_test_counts"]["distance_kernel"] = 0
            wrong_batch_family_counts["last_batch"]["family_test_counts"]["recency_distance_kernel"] = 1
            with self.assertRaisesRegex(
                research.TargetIndependentResearchError,
                "batch receipt failed its invariants",
            ):
                research.validate_memory_document(wrong_batch_family_counts)

            tampered = json.loads(json.dumps(saved))
            tampered["next_candidate_index"] = 0
            tampered["total_candidates_tested"] = 0
            tampered["family_test_counts"] = {family: 0 for family in research.FAMILIES}
            tampered["last_batch"] = None
            with self.assertRaisesRegex(research_memory.ResearchMemoryError, "advance exactly one"):
                research_memory.append_target_independent_research_memory(tampered, path=path)


if __name__ == "__main__":
    unittest.main(verbosity=2)
