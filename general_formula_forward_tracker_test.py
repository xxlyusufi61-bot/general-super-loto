import copy
import hashlib
import json
import tempfile
import unittest
from datetime import date, timedelta, datetime, timezone
from pathlib import Path
from unittest.mock import patch

import general_formula_forward_tracker as tracker
import general_offline_hypothesis_discovery as offline
import general_sealed_evaluation as sealed
import general_research_memory as research_memory
import general_execution_spec_dispatch as execution_dispatch


def synthetic_rows(count=43):
    start = date(2020, 8, 2)
    rows = []
    for index in range(count):
        values = sorted({
            ((index * 7 + offset * 11) % 60) + 1
            for offset in range(6)
        })
        # The arithmetic fixture must always provide six unique values.
        while len(values) < 6:
            values.append(max(values) + 1)
            values.sort()
        rows.append({
            "date": (start + timedelta(days=index * 3)).isoformat(),
            "numbers": values,
        })
    return rows


def cycle_id(run_id, attempt, target, archive_sha, direction="forward"):
    return hashlib.sha256(
        (run_id + "|" + attempt + "|" + target + "|" + archive_sha + "|" + direction).encode()
    ).hexdigest()


def memory_source_entry(rows, archive_sha, run_id, *, run_attempt="1", spec=None, direction="forward"):
    family, template_id, rationale, raw_spec = offline._candidate_templates()[4]
    spec = spec or raw_spec
    spec = research_memory.validate_execution_spec(spec)
    target = rows[-1]["date"]
    return {
        "entry_id": 1,
        "source": research_memory.SOURCE,
        "direction": direction,
        "cycle_id": cycle_id(run_id, run_attempt, target, archive_sha, direction),
        "target_date": target,
        "archive_sha256": archive_sha,
        "proposal_status": "VALID_PROPOSALS",
        "execution_spec_status": "VALIDATED_SPECS",
        "execution_spec": spec,
        "execution_spec_sha256": hashlib.sha256(
            json.dumps(spec, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest(),
        "discovery_window": {
            "start_date": rows[0]["date"],
            "end_date": rows[-2]["date"],
            "draw_count": len(rows) - 1,
        },
    }


class ForwardFormulaTrackingTests(unittest.TestCase):
    def test_tracker_has_no_fixed_formula_or_per_formula_receipt_ceiling(self):
        self.assertFalse(hasattr(tracker, "MAX_FORMULAS"))
        self.assertFalse(hasattr(tracker, "MAX_EVALUATIONS_PER_FORMULA"))

    def _archive(self, path, rows):
        path.write_text(json.dumps({"draws": rows}, ensure_ascii=False), encoding="utf-8")
        return sealed.load_archive(path)

    def test_only_future_draws_are_scored_and_each_uses_its_exact_earlier_prefix(self):
        rows = synthetic_rows(43)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive_path = root / "archive.json"
            archive = self._archive(archive_path, rows)
            old_entry = memory_source_entry(
                rows[:41], archive["archive_sha256"], "old-run"
            )
            # The formula was discovered after row 40; rows 41 and 42 are future tests.
            old_entry["target_date"] = rows[39]["date"]
            old_entry["discovery_window"] = {
                "start_date": rows[0]["date"],
                "end_date": rows[39]["date"],
                "draw_count": 40,
            }
            old_entry["cycle_id"] = hashlib.sha256(b"previous-cycle").hexdigest()
            registration_day = date.fromisoformat(rows[39]["date"]) + timedelta(days=1)
            registered_at = datetime.combine(
                registration_day,
                datetime.min.time(),
                tzinfo=timezone.utc,
            ).replace(hour=10).isoformat()
            formula = tracker._new_formula_entry(
                old_entry,
                registered_at_utc=registered_at,
            )
            tracking_doc = tracker.empty_tracking_document()
            tracking_doc["activated_at_utc"] = registered_at
            tracking_doc["activation_target_date"] = rows[40]["date"]
            tracking_doc["entries"] = [formula]
            memory_doc = research_memory.empty_memory()
            memory_doc["entries"] = [old_entry]
            memory_doc["forward_formula_tracking"] = tracking_doc
            saved = {}

            with patch.object(research_memory, "load_memory", return_value=memory_doc), \
                 patch.object(research_memory, "update_forward_formula_tracking",
                              side_effect=lambda value, path: saved.setdefault("tracking", copy.deepcopy(value))):
                result = tracker.process_tracking(
                    archive_path, root / "unused-memory.json", run_id="new-run",
                    now=datetime.combine(
                        date.fromisoformat(rows[-1]["date"]) + timedelta(days=1),
                        datetime.min.time(),
                        tzinfo=timezone.utc,
                    ).replace(hour=10, minute=5),
                )

            updated = saved["tracking"]
            evaluations = updated["entries"][0]["evaluations"]
            self.assertEqual([item["target_date"] for item in evaluations],
                             [rows[40]["date"], rows[41]["date"], rows[42]["date"]])
            self.assertEqual(
                [item["reference_draw_count"] for item in evaluations],
                [40, 41, 42],
            )
            self.assertTrue(all(0 <= item["hit_count"] <= 6 for item in evaluations))
            self.assertTrue(all(item["uniform_random_expected_hits_out_of_6"] == 0.6 for item in evaluations))
            serialized = json.dumps(updated)
            self.assertNotIn('"numbers"', serialized)
            self.assertNotIn('"predicted_numbers"', serialized)
            self.assertEqual(result["new_forward_draw_evaluations"], 3)
            self.assertEqual(result["reverse_formulas_tracked"], 0)
            self.assertTrue(result["notification_recommended"])
            summary = result["formula_summaries"][0]
            self.assertEqual(summary["evaluation_count"], 3)
            self.assertEqual(summary["pre_registration_evaluation_count"], 0)
            self.assertEqual(summary["registration_date"], registered_at[:10])
            self.assertEqual(summary["new_evaluations_this_run"], 3)
            self.assertIsInstance(summary["mean_hits_out_of_6"], float)
            self.assertEqual(sum(summary["hit_distribution"].values()), 3)
            self.assertFalse(result["predictive_claim"])
            tracker.validate_tracking_archive_bindings(updated, rows)
            changed_archive = copy.deepcopy(rows)
            changed_archive[0]["numbers"] = [1, 2, 3, 4, 5, 7]
            with self.assertRaisesRegex(
                tracker.ForwardFormulaTrackingError, "prefix no longer matches"
            ):
                tracker.validate_tracking_archive_bindings(updated, changed_archive)

    def test_pre_registration_archive_replays_do_not_count_as_prospective_formula_evidence(self):
        rows = synthetic_rows(43)
        discovery_target = rows[39]["date"]
        entry = memory_source_entry(rows[:41], "a" * 64, "pre-registration")
        entry["target_date"] = discovery_target
        entry["discovery_window"] = {
            "start_date": rows[0]["date"],
            "end_date": rows[39]["date"],
            "draw_count": 40,
        }
        entry["cycle_id"] = hashlib.sha256(b"pre-registration-cycle").hexdigest()
        formula = tracker._new_formula_entry(
            entry,
            registered_at_utc="2026-12-04T10:00:00+00:00",
        )
        formula["evaluations"] = [
            {"target_date": "2026-12-03", "hit_count": 6},
            {"target_date": "2026-12-05", "hit_count": 2},
        ]
        summary = tracker._formula_summary(
            formula,
            newly_registered_this_run=False,
            new_evaluations_this_run=1,
        )
        self.assertEqual(summary["pre_registration_evaluation_count"], 1)
        self.assertEqual(summary["evaluation_count"], 1)
        self.assertEqual(summary["first_evaluated_date"], "2026-12-05")
        self.assertEqual(summary["last_evaluated_date"], "2026-12-05")
        self.assertAlmostEqual(summary["mean_hits_out_of_6"], 2.0)

    def test_new_formula_rejects_evaluation_at_or_before_its_registration_target(self):
        rows = synthetic_rows(43)
        entry = memory_source_entry(rows, "a" * 64, "registration-watermark")
        entry["target_date"] = rows[39]["date"]
        entry["discovery_window"] = {
            "start_date": rows[0]["date"],
            "end_date": rows[39]["date"],
            "draw_count": 40,
        }
        entry["cycle_id"] = hashlib.sha256(b"registration-watermark-cycle").hexdigest()
        registration_target = rows[40]["date"]
        registered_at = datetime.combine(
            date.fromisoformat(registration_target) + timedelta(days=1),
            datetime.min.time(),
            tzinfo=timezone.utc,
        ).isoformat()
        formula = tracker._new_formula_entry(
            entry,
            registered_at_utc=registered_at,
            registered_target_date=registration_target,
        )
        formula["evaluations"] = [{
            "target_date": registration_target,
            "prefix_sha256": tracker._prefix_hash(rows[:41]),
            "reference_prefix_sha256": tracker._prefix_hash(rows[:40]),
            "available_prior_draw_count": 40,
            "reference_draw_count": 40,
            "hit_count": 1,
            "uniform_random_expected_hits_out_of_6": 0.6,
            "evaluated_at_utc": registered_at,
        }]
        formula["content_sha256"] = tracker._formula_hash(formula)
        with self.assertRaisesRegex(
            tracker.ForwardFormulaTrackingError,
            "at or before its registration target",
        ):
            tracker._validate_formula_entry(formula)

    def test_new_formula_is_registered_but_never_backtested_on_its_discovery_target(self):
        rows = synthetic_rows(43)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive_path = root / "archive.json"
            archive = self._archive(archive_path, rows)
            current_entry = memory_source_entry(rows, archive["archive_sha256"], "run-44")
            memory_doc = research_memory.empty_memory()
            memory_doc["entries"] = [current_entry]
            saved = {}
            with patch.object(research_memory, "load_memory", return_value=memory_doc), \
                 patch.object(research_memory, "update_forward_formula_tracking",
                              side_effect=lambda value, path: saved.setdefault("tracking", copy.deepcopy(value))):
                result = tracker.process_tracking(
                    archive_path, root / "unused-memory.json", run_id="run-44",
                    now=datetime(2026, 12, 4, 10, 5, tzinfo=timezone.utc),
                )
            updated = saved["tracking"]
            self.assertEqual(result["registered_formula_count"], 1)
            self.assertEqual(len(updated["entries"]), 1)
            self.assertEqual(updated["entries"][0]["discovery_target_date"], rows[-1]["date"])
            self.assertEqual(updated["entries"][0]["evaluations"], [])
            self.assertEqual(result["new_forward_draw_evaluations"], 0)
            self.assertTrue(result["notification_recommended"])
            self.assertEqual(result["formula_summaries"][0]["evaluation_count"], 0)
            self.assertIsNone(result["formula_summaries"][0]["mean_hits_out_of_6"])

    def test_target_independent_candidate_is_frozen_and_scored_only_after_registration(self):
        import general_target_independent_research as target_independent

        discovery_rows = synthetic_rows(80)
        discovery_target = discovery_rows[-1]["date"]
        history_end = discovery_rows[-2]["date"]
        discovered_at = datetime.combine(
            date.fromisoformat(discovery_target),
            datetime.min.time(),
            tzinfo=timezone.utc,
        ).isoformat()
        candidate = target_independent.candidate_at(0)
        candidate.update({
            "synthetic_tests": {
                "status": "PASS",
                "synthetic_cases": 3,
                "ranked_values_checked": 60,
            },
            "walk_forward": {
                "validation_draw_count": 30,
                "mean_hits_out_of_6": 1.2,
                "standard_error_of_mean_hits": 0.1,
                "uniform_random_expected_hits_out_of_6": 0.6,
                "zero_hit_count": 1,
                "six_hit_count": 0,
                "predictive_evidence": False,
                "independent_confirmation": False,
            },
            "time_ordered_cross_validation": {
                "fold_count": 5,
                "validation_draw_count": 30,
                "mean_hits_out_of_6": 1.2,
                "uniform_random_expected_hits_out_of_6": 0.6,
                "predictive_evidence": False,
                "independent_confirmation": False,
            },
            "discovery_target_date": discovery_target,
            "discovery_archive_sha256": tracker._prefix_hash(discovery_rows[:-1]),
            "discovery_window_start_date": discovery_rows[0]["date"],
            "discovery_window_end_date": history_end,
            "discovery_window_draw_count": len(discovery_rows) - 1,
            "discovered_at_utc": discovered_at,
        })
        target_independent._validate_candidate_record(candidate)

        # The open-ended catalogue can produce parameters larger than ordinary
        # JSON numeric literals. Verify that the exact target-independent source
        # can be frozen, validated and forward-ranked without enabling this path
        # for unrelated GENERAL formulas.
        huge_candidate = target_independent.candidate_at(10 ** 100)
        for field in (
            "synthetic_tests",
            "walk_forward",
            "time_ordered_cross_validation",
            "discovery_target_date",
            "discovery_archive_sha256",
            "discovery_window_start_date",
            "discovery_window_end_date",
            "discovery_window_draw_count",
            "discovered_at_utc",
        ):
            huge_candidate[field] = copy.deepcopy(candidate[field])
        target_independent._validate_candidate_record(huge_candidate)
        huge_formula = tracker._new_formula_entry_from_target_independent(
            huge_candidate,
            registered_at_utc="2026-12-02T10:00:00+00:00",
            registered_target_date="2026-12-01",
        )
        self.assertEqual(
            huge_formula["execution_spec"],
            huge_candidate["execution_spec"],
        )
        from general_target_evaluator import _rank_frozen_forward_candidate
        huge_ranking = _rank_frozen_forward_candidate(
            {
                "execution_spec": huge_formula["execution_spec"],
                "source": huge_formula["source"],
            },
            discovery_rows,
            "2026-12-03",
        )
        self.assertEqual(len(huge_ranking), 60)
        self.assertEqual(
            len({item["number"] for item in huge_ranking}),
            60,
        )

        memory_doc = research_memory.empty_memory()
        namespace = memory_doc["target_independent_research"]
        namespace["next_candidate_index"] = 1
        namespace["total_candidates_tested"] = 1
        namespace["total_batches"] = 1
        namespace["family_test_counts"][candidate["family"]] = 1
        namespace["promising_candidates"] = [candidate]
        namespace["last_batch"] = {
            "start_index": 0,
            "end_index": 1,
            "candidate_count": 1,
            "archive_sha256": "a" * 64,
            "discovery_archive_sha256": candidate["discovery_archive_sha256"],
            "discovery_window_draw_count": len(discovery_rows) - 1,
            "family_test_counts": {
                family: 1 if family == candidate["family"] else 0
                for family in target_independent.FAMILIES
            },
            "history_start_date": discovery_rows[0]["date"],
            "history_end_date": history_end,
            "test_start_date": discovery_rows[-31]["date"],
            "test_end_date": history_end,
            "isolated_target_date": discovery_target,
            "test_draw_count": 30,
            "mean_hits_out_of_6": 1.2,
            "random_baseline": 0.6,
            "created_at_utc": discovered_at,
            "candidate_generation_used_archive_values": False,
            "active_target_excluded_from_scoring": True,
            "active_target_numbers_used_for_scoring": False,
            "candidate_selection": "NONE",
            "predictive_evidence": False,
        }

        # A newer draw is already in the archive when GENERAL first registers
        # this older frozen candidate. That draw must not be backfilled.
        registration_visible_target = {
            "date": "2026-12-01",
            "numbers": [2, 10, 18, 26, 34, 42],
        }
        rows_at_registration = discovery_rows + [registration_visible_target]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive_path = root / "archive.json"
            self._archive(archive_path, rows_at_registration)
            saved = {}

            def persist_tracking(value, path):
                memory_doc["forward_formula_tracking"] = copy.deepcopy(value)
                saved["tracking"] = copy.deepcopy(value)
                return {"status": "UPDATED"}

            with patch.object(
                research_memory,
                "load_memory",
                side_effect=lambda path: memory_doc,
            ), patch.object(
                research_memory,
                "update_forward_formula_tracking",
                side_effect=persist_tracking,
            ):
                first = tracker.process_tracking(
                    archive_path,
                    root / "unused-memory.json",
                    run_id="target-independent-register",
                    now=datetime(2026, 12, 2, 10, 5, tzinfo=timezone.utc),
                )

                self.assertEqual(first["registered_formula_count"], 1)
                self.assertEqual(first["new_forward_draw_evaluations"], 0)
                self.assertEqual(
                    saved["tracking"]["entries"][0]["registered_target_date"],
                    "2026-12-01",
                )
                self.assertEqual(saved["tracking"]["entries"][0]["evaluations"], [])

                future_target = {
                    "date": "2026-12-05",
                    "numbers": [3, 11, 19, 27, 35, 43],
                }
                rows_after_future_draw = rows_at_registration + [future_target]
                self._archive(archive_path, rows_after_future_draw)
                with patch.object(
                    tracker,
                    "_new_formula_entry_from_target_independent",
                    side_effect=AssertionError(
                        "An already-registered symbolic candidate must not be revalidated for registration."
                    ),
                ):
                    second = tracker.process_tracking(
                        archive_path,
                        root / "unused-memory.json",
                        run_id="target-independent-future",
                        now=datetime(2026, 12, 6, 10, 5, tzinfo=timezone.utc),
                    )

            updated = saved["tracking"]
            self.assertEqual(second["registered_formula_count"], 0)
            self.assertEqual(second["new_forward_draw_evaluations"], 1)
            self.assertEqual(len(updated["entries"]), 1)
            formula = updated["entries"][0]
            self.assertEqual(
                formula["source"],
                "GENERAL/target-independent-symbolic-discovery",
            )
            self.assertEqual(formula["discovery_target_date"], discovery_target)
            self.assertEqual(formula["registered_target_date"], "2026-12-01")
            self.assertEqual(
                second["formula_summaries"][0]["registration_date"],
                "2026-12-02",
            )
            self.assertEqual(
                second["formula_summaries"][0]["pre_registration_evaluation_count"],
                0,
            )
            self.assertEqual(
                [item["target_date"] for item in formula["evaluations"]],
                ["2026-12-05"],
            )
            self.assertEqual(second["formula_summaries"][0]["source"], formula["source"])
            serialized = json.dumps(updated)
            self.assertNotIn('"numbers"', serialized)
            self.assertNotIn('"predicted_numbers"', serialized)
            with patch.object(
                tracker,
                "_target_independent_source_cycle_id",
                wraps=tracker._target_independent_source_cycle_id,
            ) as source_key_builder:
                tracker.validate_tracking_sources(
                    updated,
                    [],
                    memory_doc["target_independent_research"],
                )
            self.assertEqual(
                source_key_builder.call_count,
                len(memory_doc["target_independent_research"]["promising_candidates"]),
                "Symbolic source provenance should be indexed once, not linearly rescanned per formula.",
            )
            tracker.validate_tracking_archive_bindings(updated, rows_after_future_draw)

    def test_two_draw_discovery_registers_formula_without_backfill(self):
        rows = synthetic_rows(3)
        spec = execution_dispatch.validate_execution_spec({
            "schema_version": 2,
            "direction": "forward",
            "score_expression": {"op": "const", "value": 1},
        })
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive_path = root / "archive.json"
            archive = self._archive(archive_path, rows)
            current_entry = memory_source_entry(
                rows, archive["archive_sha256"], "two-draw-discovery",
                spec=spec,
            )
            memory_doc = research_memory.empty_memory()
            memory_doc["entries"] = [current_entry]
            saved = {}
            with patch.object(research_memory, "load_memory", return_value=memory_doc), patch.object(
                research_memory,
                "update_forward_formula_tracking",
                side_effect=lambda value, path: saved.setdefault("tracking", copy.deepcopy(value)),
            ):
                result = tracker.process_tracking(
                    archive_path,
                    root / "unused-memory.json",
                    run_id="two-draw-discovery",
                    now=datetime(2026, 12, 7, 10, 5, tzinfo=timezone.utc),
                )
        tracked = saved["tracking"]["entries"]
        self.assertEqual(result["registered_formula_count"], 1)
        self.assertEqual(len(tracked), 1)
        self.assertEqual(tracked[0]["discovery_window_draw_count"], 2)
        self.assertEqual(tracked[0]["evaluations"], [])
        self.assertEqual(result["new_forward_draw_evaluations"], 0)
        self.assertEqual(tracked[0]["discovery_target_date"], rows[-1]["date"])

    def test_two_prior_draws_are_enough_for_first_prospective_formula_score(self):
        rows = synthetic_rows(3) + [{
            "date": "2026-12-08",
            "numbers": [2, 12, 22, 32, 42, 52],
        }]
        spec = execution_dispatch.validate_execution_spec({
            "schema_version": 2,
            "direction": "forward",
            "score_expression": {"op": "const", "value": 1},
        })
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive_path = root / "archive.json"
            archive = self._archive(archive_path, rows)
            source_entry = memory_source_entry(
                rows[:3], archive["archive_sha256"], "two-prior-prospective",
                spec=spec,
            )
            formula = tracker._new_formula_entry(
                source_entry,
                registered_at_utc="2026-12-07T10:00:00+00:00",
            )
            tracking_doc = tracker.empty_tracking_document()
            tracking_doc["activated_at_utc"] = "2026-12-07T10:00:00+00:00"
            tracking_doc["activation_target_date"] = rows[2]["date"]
            tracking_doc["entries"] = [formula]
            memory_doc = research_memory.empty_memory()
            memory_doc["entries"] = [source_entry]
            memory_doc["forward_formula_tracking"] = tracking_doc
            saved = {}
            with patch.object(research_memory, "load_memory", return_value=memory_doc), patch.object(
                research_memory,
                "update_forward_formula_tracking",
                side_effect=lambda value, path: saved.setdefault("tracking", copy.deepcopy(value)),
            ):
                result = tracker.process_tracking(
                    archive_path,
                    root / "unused-memory.json",
                    run_id="later-target",
                    now=datetime(2026, 12, 7, 10, 5, tzinfo=timezone.utc),
                )
            updated_formula = saved["tracking"]["entries"][0]
            self.assertEqual(result["new_forward_draw_evaluations"], 1)
            self.assertEqual(len(updated_formula["evaluations"]), 1)
            evaluation = updated_formula["evaluations"][0]
            self.assertEqual(evaluation["target_date"], rows[3]["date"])
            self.assertEqual(evaluation["available_prior_draw_count"], 3)
            self.assertEqual(evaluation["reference_draw_count"], 2)
            self.assertGreater(evaluation["target_date"], updated_formula["discovery_target_date"])

    def test_mixed_source_registrations_are_appended_in_discovery_date_order(self):
        tracking_doc = tracker.empty_tracking_document()
        pending = [
            {
                "formula_id": "b" * 64,
                "source": "GENERAL/target-independent-symbolic-discovery",
                "source_entry_id": 21,
                "discovery_target_date": "2026-12-08",
            },
            {
                "formula_id": "a" * 64,
                "source": "GENERAL/open-research",
                "source_entry_id": 9,
                "discovery_target_date": "2026-12-06",
            },
        ]
        registrations, skipped, new_ids = (
            tracker._register_pending_formulas_in_discovery_order(
                tracking_doc,
                pending,
            )
        )
        self.assertEqual(registrations, 2)
        self.assertEqual(skipped, 0)
        self.assertEqual(new_ids, {"a" * 64, "b" * 64})
        self.assertEqual(
            [item["discovery_target_date"] for item in tracking_doc["entries"]],
            ["2026-12-06", "2026-12-08"],
        )

    def test_mixed_source_registration_skips_only_items_behind_append_watermark(self):
        tracking_doc = tracker.empty_tracking_document()
        tracking_doc["entries"] = [{
            "formula_id": "c" * 64,
            "discovery_target_date": "2026-12-07",
        }]
        pending = [
            {
                "formula_id": "a" * 64,
                "source": "GENERAL/open-research",
                "source_entry_id": 8,
                "discovery_target_date": "2026-12-06",
            },
            {
                "formula_id": "b" * 64,
                "source": "GENERAL/target-independent-symbolic-discovery",
                "source_entry_id": 22,
                "discovery_target_date": "2026-12-08",
            },
        ]
        registrations, skipped, new_ids = (
            tracker._register_pending_formulas_in_discovery_order(
                tracking_doc,
                pending,
            )
        )
        self.assertEqual(registrations, 1)
        self.assertEqual(skipped, 1)
        self.assertEqual(new_ids, {"b" * 64})
        self.assertEqual(
            [item["discovery_target_date"] for item in tracking_doc["entries"]],
            ["2026-12-07", "2026-12-08"],
        )

    def test_pinned_source_archive_registers_against_latest_canonical_archive_without_backfill(self):
        canonical_rows = synthetic_rows(80)
        pinned_source_rows = canonical_rows[:70]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            canonical_path = root / "canonical-archive.json"
            source_path = root / "pinned-source-archive.json"
            canonical_archive = self._archive(canonical_path, canonical_rows)
            source_archive = self._archive(source_path, pinned_source_rows)
            source_entry = memory_source_entry(
                pinned_source_rows,
                source_archive["archive_sha256"],
                "pinned-target-run",
            )
            memory_doc = research_memory.empty_memory()
            memory_doc["entries"] = [source_entry]
            saved = {}

            def persist_tracking(value, path):
                memory_doc["forward_formula_tracking"] = copy.deepcopy(value)
                saved["tracking"] = copy.deepcopy(value)
                return {"status": "UPDATED"}

            with patch.object(
                research_memory, "load_memory", return_value=memory_doc
            ), patch.object(
                research_memory, "update_forward_formula_tracking",
                side_effect=persist_tracking,
            ):
                first = tracker.process_tracking(
                    canonical_path,
                    root / "unused-memory.json",
                    source_archive_path=source_path,
                    run_id="pinned-target-run",
                    now=datetime(2026, 12, 2, 10, 5, tzinfo=timezone.utc),
                )

                formula = saved["tracking"]["entries"][0]
                self.assertEqual(first["registered_formula_count"], 1)
                self.assertEqual(formula["discovery_target_date"], pinned_source_rows[-1]["date"])
                self.assertEqual(
                    formula["registered_target_date"],
                    canonical_archive["last_date"],
                )
                self.assertEqual(formula["evaluations"], [])
                tracker.validate_tracking_archive_bindings(
                    saved["tracking"],
                    canonical_rows,
                )

                # The old pinned target remains an exact canonical prefix, but
                # only a draw strictly after both the canonical watermark and
                # the actual UTC registration day may be scored.
                future_row = {
                    "date": "2026-12-05",
                    "numbers": [4, 14, 24, 34, 44, 54],
                }
                updated_rows = canonical_rows + [future_row]
                self._archive(canonical_path, updated_rows)
                second = tracker.process_tracking(
                    canonical_path,
                    root / "unused-memory.json",
                    source_archive_path=source_path,
                    run_id="later-run",
                    now=datetime(2026, 12, 6, 10, 5, tzinfo=timezone.utc),
                )

            formula = saved["tracking"]["entries"][0]
            self.assertEqual(second["new_forward_draw_evaluations"], 1)
            self.assertEqual(
                [item["target_date"] for item in formula["evaluations"]],
                ["2026-12-05"],
            )

    def test_pinned_source_archive_must_be_an_exact_prefix_of_canonical_archive(self):
        canonical_rows = synthetic_rows(80)
        altered_source_rows = copy.deepcopy(canonical_rows[:70])
        altered_source_rows[-1]["numbers"] = sorted(
            {((value + 1) % 60) + 1 for value in altered_source_rows[-1]["numbers"]}
        )
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            canonical_path = root / "canonical-archive.json"
            source_path = root / "pinned-source-archive.json"
            self._archive(canonical_path, canonical_rows)
            self._archive(source_path, altered_source_rows)
            with patch.object(
                research_memory, "load_memory",
                return_value=research_memory.empty_memory(),
            ):
                with self.assertRaisesRegex(
                    tracker.ForwardFormulaTrackingError,
                    "not an exact chronological prefix",
                ):
                    tracker.process_tracking(
                        canonical_path,
                        root / "unused-memory.json",
                        source_archive_path=source_path,
                        run_id="bad-pinned-source",
                        now=datetime(2026, 12, 2, 10, 5, tzinfo=timezone.utc),
                    )

    def test_old_memory_entries_are_not_retroactively_registered_or_backfilled(self):
        rows = synthetic_rows(43)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive_path = root / "archive.json"
            archive = self._archive(archive_path, rows)
            old_entry = memory_source_entry(rows[:41], archive["archive_sha256"], "old-run")
            old_entry["cycle_id"] = hashlib.sha256(b"not-this-run").hexdigest()
            memory_doc = research_memory.empty_memory()
            memory_doc["entries"] = [old_entry]
            saved = {}
            with patch.object(research_memory, "load_memory", return_value=memory_doc), \
                 patch.object(research_memory, "update_forward_formula_tracking",
                              side_effect=lambda value, path: saved.setdefault("tracking", copy.deepcopy(value))):
                result = tracker.process_tracking(
                    archive_path, root / "unused-memory.json", run_id="new-run",
                    now=datetime(2026, 12, 4, 10, 5, tzinfo=timezone.utc),
                )
            self.assertEqual(result["registered_formula_count"], 0)
            self.assertEqual(saved["tracking"]["entries"], [])

    def test_reverse_formula_is_never_registered(self):
        rows = synthetic_rows(43)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive_path = root / "archive.json"
            archive = self._archive(archive_path, rows)
            reverse_entry = memory_source_entry(
                rows, archive["archive_sha256"], "run-reverse", direction="reverse"
            )
            memory_doc = research_memory.empty_memory()
            memory_doc["entries"] = [reverse_entry]
            saved = {}
            with patch.object(research_memory, "load_memory", return_value=memory_doc), \
                 patch.object(research_memory, "update_forward_formula_tracking",
                              side_effect=lambda value, path: saved.setdefault("tracking", copy.deepcopy(value))):
                result = tracker.process_tracking(
                    archive_path, root / "unused-memory.json", run_id="run-reverse",
                    now=datetime(2026, 12, 4, 10, 5, tzinfo=timezone.utc),
                )
            self.assertEqual(result["registered_formula_count"], 0)
            self.assertEqual(saved["tracking"]["entries"], [])

    def test_tracking_document_rejects_evaluation_before_discovery(self):
        rows = synthetic_rows(43)
        archive_sha = "a" * 64
        source = memory_source_entry(rows[:41], archive_sha, "old-run")
        source["target_date"] = rows[39]["date"]
        source["discovery_window"] = {
            "start_date": rows[0]["date"], "end_date": rows[39]["date"], "draw_count": 40
        }
        formula = tracker._new_formula_entry(source, registered_at_utc="2026-12-04T10:00:00+00:00")
        formula["evaluations"] = [{
            "target_date": rows[39]["date"],
            "prefix_sha256": "b" * 64,
            "reference_prefix_sha256": "c" * 64,
            "available_prior_draw_count": 40,
            "reference_draw_count": 40,
            "hit_count": 2,
            "uniform_random_expected_hits_out_of_6": 0.6,
            "evaluated_at_utc": "2026-12-04T10:00:00+00:00",
        }]
        formula["content_sha256"] = tracker._formula_hash(formula)
        doc = tracker.empty_tracking_document()
        doc["activated_at_utc"] = "2026-12-04T10:00:00+00:00"
        doc["activation_target_date"] = rows[-1]["date"]
        doc["entries"] = [formula]
        with self.assertRaisesRegex(tracker.ForwardFormulaTrackingError, "strictly after discovery"):
            tracker.validate_tracking_document(doc)



    def test_dsl_v2_uses_two_state_context_while_retaining_full_prefix_provenance(self):
        spec = {
            "schema_version": 2,
            "direction": "forward",
            "score_expression": {
                "op": "bool_to_number",
                "arg": {
                    "op": "contains_candidate",
                    "state": {"op": "state_ref", "slot": "A"},
                },
            },
        }
        checked = research_memory.validate_execution_spec(spec)
        self.assertEqual(tracker._effective_reference_count(checked, synthetic_rows(90)), 2)
        legacy_spec = offline._candidate_templates()[4][3]
        self.assertEqual(tracker._effective_reference_count(
            legacy_spec, synthetic_rows(90)
        ), 64)

    def test_tracking_source_binding_rejects_changed_source_specification(self):
        rows = synthetic_rows(43)
        archive_sha = "a" * 64
        source = memory_source_entry(rows[:41], archive_sha, "source-run")
        formula = tracker._new_formula_entry(
            source, registered_at_utc="2026-12-04T10:00:00+00:00"
        )
        tracking_doc = tracker.empty_tracking_document()
        tracking_doc["activated_at_utc"] = "2026-12-04T10:00:00+00:00"
        tracking_doc["activation_target_date"] = rows[-1]["date"]
        tracking_doc["entries"] = [formula]
        tracker.validate_tracking_sources(tracking_doc, [source])

        tampered_source = copy.deepcopy(source)
        tampered_source["execution_spec"] = {
            "schema_version": 1,
            "score_expression": {"op": "const", "value": 1},
        }
        with self.assertRaisesRegex(
            tracker.ForwardFormulaTrackingError, "does not match its exact GENERAL source"
        ):
            tracker.validate_tracking_sources(tracking_doc, [tampered_source])

    def test_append_only_guard_allows_only_new_draw_receipts(self):
        rows = synthetic_rows(43)
        archive_sha = "a" * 64
        source = memory_source_entry(rows[:41], archive_sha, "old-run")
        source["target_date"] = rows[39]["date"]
        source["discovery_window"] = {
            "start_date": rows[0]["date"], "end_date": rows[39]["date"], "draw_count": 40
        }
        formula = tracker._new_formula_entry(source, registered_at_utc="2026-12-04T10:00:00+00:00")
        previous = tracker.empty_tracking_document()
        previous["activated_at_utc"] = "2026-12-04T10:00:00+00:00"
        previous["activation_target_date"] = rows[39]["date"]
        previous["entries"] = [formula]
        updated = copy.deepcopy(previous)
        updated["entries"][0]["evaluations"].append({
            "target_date": rows[40]["date"],
            "prefix_sha256": "c" * 64,
            "reference_prefix_sha256": "d" * 64,
            "available_prior_draw_count": 40,
            "reference_draw_count": 40,
            "hit_count": 3,
            "uniform_random_expected_hits_out_of_6": 0.6,
            "evaluated_at_utc": "2026-12-04T10:05:00+00:00",
        })
        updated["entries"][0]["content_sha256"] = tracker._formula_hash(updated["entries"][0])
        self.assertTrue(tracker.is_append_only_update(previous, updated))
        tampered = copy.deepcopy(updated)
        tampered["entries"][0]["execution_spec"] = {"schema_version": 1, "score_expression": {"op": "const", "value": 0}}
        tampered["entries"][0]["execution_spec_sha256"] = tracker._sha(tracker._canonical(tampered["entries"][0]["execution_spec"]))
        tampered["entries"][0]["formula_id"] = tampered["entries"][0]["execution_spec_sha256"]
        tampered["entries"][0]["content_sha256"] = tracker._formula_hash(tampered["entries"][0])
        self.assertFalse(tracker.is_append_only_update(previous, tampered))


if __name__ == "__main__":
    unittest.main()
