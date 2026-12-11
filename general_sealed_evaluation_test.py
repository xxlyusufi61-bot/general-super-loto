import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch
from datetime import date, timedelta
from pathlib import Path

import general_sealed_evaluation as sealed


def make_rows():
    rows = []
    start = date(2020, 8, 2)
    for index in range(80):
        day = (start + timedelta(days=2 * index)).isoformat()
        base = (index * 7) % 60 + 1
        numbers = sorted({((base + offset * 11 - 1) % 60) + 1 for offset in range(6)})
        rows.append({"date": day, "numbers": numbers})
    target_numbers = sorted({((5 + offset * 11 - 1) % 60) + 1 for offset in range(6)})
    rows.append({"date": "2021-01-10", "numbers": target_numbers})
    rows.sort(key=lambda row: row["date"])
    return rows


def count_candidate_matches_spec():
    return {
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


def write_candidate_documents(directory, *, specification_count=2):
    proposal_path = directory / "proposals.json"
    specs_path = directory / "specs.json"
    proposal_path.write_text(json.dumps({
        "schema_version": 2,
        "status": "VALID_PROPOSALS",
        "proposals": [
            {"hypothesis_id": "HYP-001", "discovery_direction": "forward"},
            {"hypothesis_id": "HYP-002", "discovery_direction": "reverse"},
        ],
    }), encoding="utf-8")
    specifications = [
        {
            "hypothesis_id": f"HYP-{index + 1:03d}",
            "execution_spec": count_candidate_matches_spec(),
            "dsl_validated": True,
            "synthetic_tests_passed": True,
        }
        for index in range(specification_count)
    ]
    # HYP-001 is the forward candidate; HYP-002 is the separate reverse candidate.
    specs_path.write_text(json.dumps({
        "schema_version": 1,
        "status": "VALIDATED_SPECS",
        "dsl_validated": True,
        "synthetic_tests_passed": True,
        "specifications": specifications,
    }), encoding="utf-8")
    return proposal_path, specs_path


def assert_no_draw_number_sets(test_case, value):
    if isinstance(value, dict):
        test_case.assertNotIn("numbers", value)
        for nested in value.values():
            assert_no_draw_number_sets(test_case, nested)
    elif isinstance(value, list):
        for nested in value:
            assert_no_draw_number_sets(test_case, nested)


class PendingClaimStateTests(unittest.TestCase):
    def test_any_claimed_ledger_entry_blocks_offline_research_even_without_active_archive_match(self):
        self.assertFalse(sealed.ledger_has_pending_claim({"entries": []}))
        claimed = {
            "entries": [
                {"claim_id": "a" * 64, "state": "CLAIMED"},
            ]
        }
        self.assertTrue(sealed.ledger_has_pending_claim(claimed))

    def test_exposed_v3_package_also_blocks_target_independent_offline_research(self):
        reserved = {
            "entries": [],
            "discovery_exposures": [{
                "kind": "RESEARCH_PACKAGE",
                "exposure_id": "b" * 64,
            }],
        }
        self.assertFalse(sealed.ledger_has_pending_claim(reserved))
        exposed = {
            "entries": [],
            "discovery_exposures": [
                {
                    "kind": "RESEARCH_PACKAGE",
                    "exposure_id": "b" * 64,
                },
                {
                    "kind": "RESEARCH_PACKAGE_STATUS",
                    "exposure_id": "b" * 64,
                    "state": "EXPOSED",
                },
            ],
        }
        self.assertTrue(sealed.ledger_has_pending_claim(exposed))
        evaluated = {
            "entries": [],
            "discovery_exposures": [
                {
                    "kind": "RESEARCH_PACKAGE",
                    "exposure_id": "b" * 64,
                },
                {
                    "kind": "RESEARCH_PACKAGE_STATUS",
                    "exposure_id": "b" * 64,
                    "state": "EXPOSED",
                },
                {
                    "kind": "RESEARCH_PACKAGE_STATUS",
                    "exposure_id": "b" * 64,
                    "state": "EVALUATED",
                },
            ],
        }
        self.assertFalse(sealed.ledger_has_pending_claim(evaluated))

    def test_nonterminal_or_multiple_claimed_entries_fail_closed(self):
        invalid_ledgers = (
            {
                "entries": [
                    {"claim_id": "a" * 64, "state": "CLAIMED"},
                    {"claim_id": "b" * 64, "state": "EVALUATED"},
                ]
            },
            {
                "entries": [
                    {"claim_id": "a" * 64, "state": "CLAIMED"},
                    {"claim_id": "b" * 64, "state": "CLAIMED"},
                ]
            },
        )
        for ledger in invalid_ledgers:
            with self.subTest(ledger=ledger):
                with self.assertRaisesRegex(
                    sealed.SealedEvaluationError,
                    "manual recovery is required",
                ):
                    sealed.ledger_has_pending_claim(ledger)

    def test_pending_claim_cli_writes_real_newline_separated_github_outputs(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "github-output"
            pending = {
                "claim_id": "c" * 64,
                "target_date": "2026-12-10",
            }
            with patch.object(
                sealed,
                "pending_claim_for_archive",
                return_value=pending,
            ), redirect_stdout(io.StringIO()):
                self.assertEqual(
                    sealed.main([
                        "pending-claim",
                        "--archive", "unused-archive.json",
                        "--github-output", str(output),
                    ]),
                    0,
                )
            self.assertEqual(
                output.read_text(encoding="utf-8"),
                "pending_claim=true\npending_claim_id=" + ("c" * 64) + "\n",
            )

    def test_pending_claim_state_cli_writes_a_real_github_output_line(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "github-output"
            with patch.object(
                sealed,
                "load_ledger",
                return_value={"entries": []},
            ), redirect_stdout(io.StringIO()):
                self.assertEqual(
                    sealed.main([
                        "pending-claim-state",
                        "--ledger", "unused-ledger.json",
                        "--github-output", str(output),
                    ]),
                    0,
                )
            self.assertEqual(
                output.read_text(encoding="utf-8"),
                "pending_claim=false\n",
            )


class SealedEvaluationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.archive_path = self.root / "archive.json"
        self.rows = make_rows()
        self.archive_path.write_text(json.dumps({"draws": self.rows}, separators=(",", ":")), encoding="utf-8")
        self.ledger_path = self.root / "ledger.json"
        self.snapshot_directory = self.root / "snapshots"

    def tearDown(self):
        self.temp.cleanup()

    def test_split_has_disjoint_directional_holdouts_and_isolates_latest_target(self):
        archive = sealed.load_archive(self.archive_path)
        split = sealed.split_archive(archive["rows"], archive_sha256=archive["archive_sha256"])
        r60 = split["regimes"]["R60"]
        self.assertEqual(split["target_date"], "2021-01-10")
        self.assertEqual(r60["discovery_count"], 40)
        self.assertEqual(r60["validation_count"], 20)
        self.assertEqual(r60["reverse_validation_count"], 20)
        discovery_dates = {row["date"] for row in r60["discovery_rows"]}
        validation_dates = {row["date"] for row in r60["validation_rows"]}
        reverse_dates = {row["date"] for row in r60["reverse_validation_rows"]}
        self.assertFalse(discovery_dates.intersection(validation_dates))
        self.assertFalse(discovery_dates.intersection(reverse_dates))
        self.assertFalse(validation_dates.intersection(reverse_dates))
        self.assertLess(max(reverse_dates), min(discovery_dates))
        self.assertLess(max(discovery_dates), min(validation_dates))
        self.assertNotIn(split["target_date"], discovery_dates)
        self.assertNotIn(split["target_date"], validation_dates)
        self.assertNotIn(split["target_date"], reverse_dates)
        self.assertNotIn("numbers", split)

    def test_split_rejects_unsorted_number_sets_even_in_isolated_target(self):
        rows = make_rows()
        rows[-1]["numbers"] = list(reversed(rows[-1]["numbers"]))
        with self.assertRaises(sealed.SealedEvaluationError):
            sealed.split_archive(rows)

    def test_pre_scope_archive_is_rejected(self):
        rows = make_rows()
        rows.insert(0, {"date": "2020-07-30", "numbers": [1, 2, 3, 4, 5, 6]})
        with self.assertRaises(sealed.SealedEvaluationError):
            sealed.split_archive(rows)

    def test_public_plan_contains_metadata_not_draw_values(self):
        archive = sealed.load_archive(self.archive_path)
        split = sealed.split_archive(archive["rows"], archive_sha256=archive["archive_sha256"])
        plan = sealed.public_plan(split)
        assert_no_draw_number_sets(self, plan)
        self.assertFalse(plan["target_numbers_exposed"])
        self.assertFalse(plan["target_in_discovery"])
        self.assertFalse(plan["target_in_validation"])
        self.assertFalse(plan["target_in_reverse_validation"])
        self.assertTrue(plan["directional_validation_windows_disjoint"])
        self.assertEqual(plan["regimes"]["R60"]["validation_count"], 20)
        self.assertEqual(plan["regimes"]["R60"]["reverse_validation_count"], 20)

    def test_preflight_is_offline_and_ready_before_model_request(self):
        result = sealed.preflight(self.archive_path, self.ledger_path)
        self.assertEqual(result["status"], "READY")
        self.assertEqual(result["partition_version"], sealed.FULL_HISTORY_PARTITION_VERSION)
        self.assertFalse(result["hosted_model_request_performed"])
        self.assertFalse(result["real_archive_evaluation_performed"])

    def test_claim_persists_snapshot_and_prevents_overlap_reuse(self):
        proposals, specs = write_candidate_documents(self.root)
        result = sealed.create_claim(
            self.archive_path,
            self.ledger_path,
            proposals,
            specs,
            snapshot_directory=self.snapshot_directory,
            partition_version=sealed.PARTITION_VERSION,
        )
        self.assertTrue(result["claim_created"])
        self.assertTrue((self.root / result["archive_snapshot_path"]).is_file())
        with self.ledger_path.open(encoding="utf-8") as stream:
            ledger = json.load(stream)
        self.assertEqual(len(ledger["entries"]), 1)
        self.assertEqual(ledger["entries"][0]["state"], "CLAIMED")
        self.assertEqual(len(ledger["entries"][0]["validation_dates"]), 20)
        self.assertEqual(len(ledger["entries"][0]["reverse_validation_dates"]), 20)
        self.assertFalse(
            set(ledger["entries"][0]["validation_dates"]).intersection(
                ledger["entries"][0]["reverse_validation_dates"]
            )
        )
        self.assertEqual(ledger["entries"][0]["reverse_hypothesis_id"], "HYP-002")
        assert_no_draw_number_sets(self, ledger)
        pending = sealed.preflight(self.archive_path, self.ledger_path)
        self.assertEqual(pending["status"], "READY")
        self.assertTrue(pending["pending_claim_resume_available"])
        self.assertEqual(pending["forward_validation_dates"], ledger["entries"][0]["validation_dates"])
        self.assertEqual(pending["reverse_validation_dates"], ledger["entries"][0]["reverse_validation_dates"])

    def test_incomplete_claim_resumes_same_candidate_archive_and_holdout_without_new_claim(self):
        proposals, specs = write_candidate_documents(self.root)
        first = sealed.create_claim(
            self.archive_path,
            self.ledger_path,
            proposals,
            specs,
            snapshot_directory=self.snapshot_directory,
            partition_version=sealed.PARTITION_VERSION,
        )
        self.assertTrue(first["claim_created"])
        self.assertFalse(first["claim_resumed"])
        original_ledger = sealed.load_ledger(self.ledger_path)
        original_entry = original_ledger["entries"][0]
        original_forward = list(original_entry["validation_dates"])
        original_reverse = list(original_entry["reverse_validation_dates"])
        original_prior_dates = list(original_entry["previously_consumed_validation_dates"])

        # Simulate a workflow crash after the CLAIMED ledger commit but before
        # the evaluation can change the ledger state to EVALUATED.
        resumed_preflight = sealed.preflight(
            self.archive_path,
            self.ledger_path,
            partition_version=sealed.PARTITION_VERSION,
        )
        self.assertTrue(resumed_preflight["pending_claim_resume_available"])
        self.assertEqual(resumed_preflight["pending_claim_id"], first["claim_id"])
        self.assertEqual(resumed_preflight["forward_validation_dates"], original_forward)
        self.assertEqual(resumed_preflight["reverse_validation_dates"], original_reverse)

        sealed_plan_path = self.root / "resumed-sealed-plan.json"
        resumed = sealed.create_claim(
            self.archive_path,
            self.ledger_path,
            proposals,
            specs,
            snapshot_directory=self.snapshot_directory,
            partition_version=sealed.PARTITION_VERSION,
            sealed_plan_path=sealed_plan_path,
        )
        self.assertTrue(resumed["claim_created"])
        self.assertTrue(resumed["claim_resumed"])
        self.assertEqual(resumed["claim_id"], first["claim_id"])
        self.assertEqual(resumed["validation_draw_count"], len(original_forward))
        self.assertEqual(resumed["reverse_validation_draw_count"], len(original_reverse))
        self.assertEqual(
            json.loads(sealed_plan_path.read_text(encoding="utf-8")),
            sealed.public_plan(sealed.split_archive(
                self.rows,
                archive_sha256=sealed.load_archive(self.archive_path)["archive_sha256"],
                used_validation_dates=set(original_prior_dates),
            )),
        )
        after_resume = sealed.load_ledger(self.ledger_path)
        self.assertEqual(len(after_resume["entries"]), 1)
        self.assertEqual(after_resume["entries"][0]["state"], "CLAIMED")
        self.assertEqual(after_resume["entries"][0]["validation_dates"], original_forward)
        self.assertEqual(after_resume["entries"][0]["reverse_validation_dates"], original_reverse)

        evaluated = sealed.evaluate_claim(
            resumed["claim_id"],
            self.ledger_path,
            proposals,
            specs,
            output_path=self.root / "resumed-evaluation.json",
        )
        self.assertEqual(evaluated["status"], "EVALUATED_EXPLORATORY_FIXED_SPEC")
        self.assertIsNone(sealed.pending_claim_for_archive(self.archive_path, self.ledger_path))
        reused = sealed.create_claim(
            self.archive_path,
            self.ledger_path,
            proposals,
            specs,
            snapshot_directory=self.snapshot_directory,
            partition_version=sealed.PARTITION_VERSION,
        )
        self.assertEqual(reused["status"], "ALREADY_EVALUATED_CLAIM")
        self.assertIs(reused["claim_created"], False)
        self.assertIs(reused["claim_reused"], True)
        self.assertEqual(reused["claim_id"], first["claim_id"])
        self.assertIs(reused["duplicate_holdout_scoring_performed"], False)
        self.assertEqual(len(sealed.load_ledger(self.ledger_path)["entries"]), 1)

    def test_legacy_pending_claim_replays_partition_v1_and_rechecks_v2_adjacency(self):
        proposals, specs = write_candidate_documents(self.root)
        first = sealed.create_claim(
            self.archive_path,
            self.ledger_path,
            proposals,
            specs,
            snapshot_directory=self.snapshot_directory,
            partition_version=sealed.LEGACY_PARTITION_VERSION,
        )
        self.assertTrue(first["claim_created"])
        ledger = json.loads(self.ledger_path.read_text(encoding="utf-8"))
        del ledger["entries"][0]["partition_version"]
        self.ledger_path.write_text(json.dumps(ledger), encoding="utf-8")

        plan = sealed.preflight(self.archive_path, self.ledger_path)
        self.assertEqual(plan["partition_version"], 1)
        self.assertTrue(plan["pending_claim_resume_available"])
        self.assertEqual(plan["pending_claim_id"], first["claim_id"])
        self.assertEqual(plan["forward_validation_dates"], ledger["entries"][0]["validation_dates"])
        self.assertEqual(plan["reverse_validation_dates"], ledger["entries"][0]["reverse_validation_dates"])

    def test_pending_claim_rejects_a_changed_directional_specification(self):
        proposals, specs = write_candidate_documents(self.root)
        sealed.create_claim(
            self.archive_path,
            self.ledger_path,
            proposals,
            specs,
            snapshot_directory=self.snapshot_directory,
            partition_version=sealed.PARTITION_VERSION,
        )
        changed = json.loads(specs.read_text(encoding="utf-8"))
        changed["specifications"][0]["execution_spec"]["score_expression"]["expression"]["right"]["name"] = "value"
        specs.write_text(json.dumps(changed), encoding="utf-8")
        with self.assertRaisesRegex(sealed.SealedEvaluationError, "exact original directional candidates"):
            sealed.create_claim(
                self.archive_path,
                self.ledger_path,
                proposals,
                specs,
                snapshot_directory=self.snapshot_directory,
                partition_version=sealed.PARTITION_VERSION,
            )
        self.assertEqual(len(sealed.load_ledger(self.ledger_path)["entries"]), 1)

    def test_more_than_two_or_unmatched_directional_specs_cannot_claim(self):
        proposals, specs = write_candidate_documents(self.root, specification_count=3)
        result = sealed.create_claim(
            self.archive_path,
            self.ledger_path,
            proposals,
            specs,
            snapshot_directory=self.snapshot_directory,
            partition_version=sealed.PARTITION_VERSION,
        )
        self.assertFalse(result["claim_created"])
        self.assertEqual(result["status"], "SKIPPED_NO_SINGLE_FROZEN_CANDIDATE")
        self.assertFalse(self.ledger_path.exists())
        self.assertFalse(self.snapshot_directory.exists())

    def test_evaluation_reports_per_draw_column_hits_and_claim_cannot_be_reused(self):
        proposals, specs = write_candidate_documents(self.root)
        claim = sealed.create_claim(
            self.archive_path,
            self.ledger_path,
            proposals,
            specs,
            snapshot_directory=self.snapshot_directory,
            partition_version=sealed.PARTITION_VERSION,
        )
        output_path = self.root / "evaluation.json"
        report = sealed.evaluate_claim(
            claim["claim_id"], self.ledger_path, proposals, specs,
            output_path=output_path,
        )
        self.assertEqual(report["status"], "EVALUATED_EXPLORATORY_FIXED_SPEC")
        self.assertFalse(report["draw_numbers_reported"])
        payload = json.loads(output_path.read_text(encoding="utf-8"))
        assert_no_draw_number_sets(self, payload)
        self.assertFalse(payload["current_isolated_target_included"])
        self.assertFalse(payload["current_target_numbers_exposed"])
        self.assertEqual(payload["forward_walk_forward"]["validation_draw_count"], 20)
        self.assertEqual(payload["reverse_discovered_candidate_holdout"]["test_draw_count"], 20)
        self.assertFalse(payload["reverse_discovered_candidate_holdout"]["predictive_evidence"])
        self.assertEqual(payload["reverse_discovered_candidate_holdout"]["evaluation_order"], "newest_to_oldest")
        self.assertEqual(len(payload["reverse_discovered_candidate_holdout"]["per_draw"]), 20)
        for draw in payload["reverse_discovered_candidate_holdout"]["per_draw"]:
            self.assertTrue(draw["test_date"] <= payload["reverse_discovered_candidate_holdout"]["first_test_date"])
            self.assertEqual(draw["hit_count"], len(draw["hit_column_positions_1_to_6"]))
            self.assertTrue(all(1 <= position <= 6 for position in draw["hit_column_positions_1_to_6"]))
            self.assertFalse(draw["target_numbers_reported"])
            self.assertFalse(draw["predicted_number_values_reported"])
        self.assertEqual(payload["forward_walk_forward"]["uniform_random_expected_hits_out_of_6"], 0.6)
        self.assertEqual(len(payload["forward_walk_forward"]["per_draw"]), 20)
        for draw in payload["forward_walk_forward"]["per_draw"]:
            self.assertEqual(draw["hit_count"], len(draw["hit_column_positions_1_to_6"]))
            self.assertTrue(all(1 <= position <= 6 for position in draw["hit_column_positions_1_to_6"]))
            self.assertFalse(draw["target_numbers_reported"])
            self.assertFalse(draw["predicted_number_values_reported"])
        self.assertEqual(payload["reverse_time_ordered_cross_validation"]["folds"], 5)
        self.assertFalse(payload["reverse_time_ordered_cross_validation"]["predictive_evidence"])
        self.assertFalse(payload["reverse_time_ordered_cross_validation"]["independent_confirmation"])
        self.assertEqual(payload["candidate_selection"]["evaluated_directional_specification_count"], 2)
        self.assertEqual(payload["candidate_selection"]["forward_hypothesis_id"], "HYP-001")
        self.assertEqual(payload["candidate_selection"]["reverse_hypothesis_id"], "HYP-002")
        self.assertFalse(payload["time_ordered_cross_validation"]["automatic_candidate_selection"])
        self.assertFalse(payload["reverse_retrospective_stress_test_of_forward_candidate"]["predictive_evidence"])
        full_reverse = payload["reverse_retrospective_stress_test_of_forward_candidate"]
        self.assertEqual(full_reverse["evaluated_draw_count"], 40)
        self.assertEqual(full_reverse["last_test_date"], "2020-08-02")
        self.assertEqual(sum(full_reverse["hit_distribution"].values()), 40)
        self.assertEqual(len(full_reverse["per_draw"]), 40)
        self.assertTrue(full_reverse["per_draw_detail_present"])
        self.assertEqual(full_reverse["hypothesis_id"], "HYP-001")
        self.assertTrue(all(row["spec_sha256"] == payload["candidate_selection"]["forward_spec_sha256"] for row in full_reverse["per_draw"]))
        for draw in full_reverse["per_draw"]:
            self.assertEqual(draw["direction"], "reverse_retrospective")
            self.assertEqual(draw["hit_count"], len(draw["hit_column_positions_1_to_6"]))
            self.assertTrue(all(1 <= position <= 6 for position in draw["hit_column_positions_1_to_6"]))
            self.assertFalse(draw["target_numbers_reported"])
            self.assertFalse(draw["predicted_number_values_reported"])
        self.assertIn("correlated summaries", " ".join(payload["interpretation_limits"]))
        with self.ledger_path.open(encoding="utf-8") as stream:
            ledger = json.load(stream)
        self.assertEqual(ledger["entries"][0]["state"], "EVALUATED")
        self.assertIn("evaluation_report_sha256", ledger["entries"][0])
        with self.assertRaises(sealed.SealedEvaluationError):
            sealed.evaluate_claim(
                claim["claim_id"], self.ledger_path, proposals, specs,
                output_path=output_path,
            )


    def test_fresh_directional_windows_advance_after_prior_claim_and_archive_growth(self):
        proposals, specs = write_candidate_documents(self.root)
        first = sealed.create_claim(
            self.archive_path,
            self.ledger_path,
            proposals,
            specs,
            snapshot_directory=self.snapshot_directory,
            partition_version=sealed.PARTITION_VERSION,
        )
        self.assertTrue(first["claim_created"])
        first_forward = set(
            json.loads(self.ledger_path.read_text(encoding="utf-8"))["entries"][0]["validation_dates"]
        )
        first_reverse = set(
            json.loads(self.ledger_path.read_text(encoding="utf-8"))["entries"][0]["reverse_validation_dates"]
        )
        first_used = first_forward | first_reverse

        # One new target makes the previous target historical, but does not yet
        # supply two fresh holdouts plus the required 40-row discovery middle.
        one_new_target = {
            "date": "2021-01-12",
            "numbers": sorted({((11 + offset * 9 - 1) % 60) + 1 for offset in range(6)}),
        }
        self.archive_path.write_text(
            json.dumps({"draws": self.rows + [one_new_target]}),
            encoding="utf-8",
        )
        with self.assertRaisesRegex(sealed.SealedEvaluationError, "fresh forward sealed validation interval"):
            sealed.preflight(
                self.archive_path, self.ledger_path,
                partition_version=sealed.PARTITION_VERSION,
            )

        # After enough additional rows, the next run must select unused dates;
        # old holdouts stay out of both discovery and the new holdouts.
        additions = []
        for index in range(4):
            draw_day = (date(2021, 1, 12) + timedelta(days=2 * index)).isoformat()
            base = (index * 13 + 5) % 60 + 1
            numbers = sorted({((base + offset * 11 - 1) % 60) + 1 for offset in range(6)})
            additions.append({"date": draw_day, "numbers": numbers})
        new_target = {
            "date": "2021-01-20",
            "numbers": sorted({((17 + offset * 7 - 1) % 60) + 1 for offset in range(6)}),
        }
        updated_rows = self.rows + additions + [new_target]
        self.archive_path.write_text(
            json.dumps({"draws": updated_rows}),
            encoding="utf-8",
        )

        plan = sealed.preflight(
            self.archive_path, self.ledger_path,
            partition_version=sealed.PARTITION_VERSION,
        )
        self.assertEqual(plan["status"], "READY")
        self.assertEqual(plan["previously_consumed_validation_draw_count"], len(first_used))
        split = sealed.split_archive(
            updated_rows,
            used_validation_dates=first_used,
        )
        r60 = split["regimes"]["R60"]
        second_forward = {row["date"] for row in r60["validation_rows"]}
        second_reverse = {row["date"] for row in r60["reverse_validation_rows"]}
        discovery_dates = {row["date"] for row in r60["discovery_rows"]}
        self.assertGreaterEqual(r60["discovery_count"], sealed.DEFAULT_MIN_TRAIN_DRAWS)
        self.assertFalse(first_used.intersection(second_forward | second_reverse | discovery_dates))
        self.assertFalse(second_forward.intersection(second_reverse))
        self.assertGreater(min(second_reverse), max(first_reverse))
        self.assertGreater(min(second_forward), max(first_forward))
        self.assertEqual(r60["previously_consumed_draw_count"], len(first_used))

        second = sealed.create_claim(
            self.archive_path,
            self.ledger_path,
            proposals,
            specs,
            snapshot_directory=self.snapshot_directory,
            partition_version=sealed.PARTITION_VERSION,
        )
        self.assertTrue(second["claim_created"])
        ledger = json.loads(self.ledger_path.read_text(encoding="utf-8"))
        self.assertEqual(len(ledger["entries"]), 2)
        self.assertEqual(
            ledger["entries"][1]["previously_consumed_validation_dates"],
            sorted(first_used),
        )
        second_report = self.root / "second-evaluation.json"
        evaluated = sealed.evaluate_claim(
            second["claim_id"],
            self.ledger_path,
            proposals,
            specs,
            output_path=second_report,
        )
        self.assertEqual(evaluated["status"], "EVALUATED_EXPLORATORY_FIXED_SPEC")

    def test_candidate_with_both_direction_label_cannot_bypass_isolation(self):
        proposal_path, specs_path = write_candidate_documents(self.root)
        proposals = json.loads(proposal_path.read_text(encoding="utf-8"))
        proposals["proposals"][0]["discovery_direction"] = "both"
        proposal_path.write_text(json.dumps(proposals), encoding="utf-8")
        selected = sealed._select_one_frozen_candidate(proposal_path, specs_path)
        self.assertIsNone(selected)

    def test_corrupt_offline_consumption_memory_fails_closed_before_partition(self):
        offline_memory = self.root / "offline-memory.json"
        offline_memory.write_text("{invalid", encoding="utf-8")
        with self.assertRaises(sealed.SealedEvaluationError):
            sealed.split_archive(
                self.rows,
                offline_memory_path=offline_memory,
            )

    def test_sealed_claim_pins_offline_memory_and_rejects_post_claim_change(self):
        proposals, specs = write_candidate_documents(self.root)
        offline_memory = self.root / "offline-memory.json"
        claim = sealed.create_claim(
            self.archive_path,
            self.ledger_path,
            proposals,
            specs,
            snapshot_directory=self.snapshot_directory,
            partition_version=sealed.PARTITION_VERSION,
            offline_memory_path=offline_memory,
        )
        self.assertTrue(claim["claim_created"])
        self.assertEqual(claim["previously_consumed_offline_development_draw_count"], 0)
        self.assertEqual(
            claim["offline_development_memory_sha256"],
            sealed._sha256_bytes(sealed._canonical_json([])),
        )
        ledger = sealed.load_ledger(self.ledger_path)
        self.assertEqual(
            ledger["entries"][0]["offline_development_memory_sha256"],
            claim["offline_development_memory_sha256"],
        )
        # A malformed or changed offline namespace after the claim is not
        # treated as empty memory and cannot silently alter the sealed split.
        offline_memory.write_text('{"schema_version":3,"offline_research":"changed"}', encoding="utf-8")
        with self.assertRaises(sealed.SealedEvaluationError):
            sealed.evaluate_claim(
                claim["claim_id"],
                self.ledger_path,
                proposals,
                specs,
                output_path=self.root / "evaluation.json",
                offline_memory_path=offline_memory,
            )


    def test_candidate_cannot_change_after_claim(self):
        proposals, specs = write_candidate_documents(self.root)
        claim = sealed.create_claim(
            self.archive_path,
            self.ledger_path,
            proposals,
            specs,
            snapshot_directory=self.snapshot_directory,
            partition_version=sealed.PARTITION_VERSION,
        )
        changed = json.loads(specs.read_text(encoding="utf-8"))
        changed["specifications"][0]["execution_spec"] = {
            "schema_version": 1,
            "score_expression": {
                "op": "aggregate_history_numbers",
                "aggregate": "sum",
                "expression": {"op": "var", "name": "value"},
            },
        }
        specs.write_text(json.dumps(changed), encoding="utf-8")
        with self.assertRaises(sealed.SealedEvaluationError):
            sealed.evaluate_claim(
                claim["claim_id"], self.ledger_path, proposals, specs,
                output_path=self.root / "evaluation.json",
            )


if __name__ == "__main__":
    unittest.main()
