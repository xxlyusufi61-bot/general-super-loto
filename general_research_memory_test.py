import contextlib
import copy
import hashlib
import io
import json
import tempfile
import unittest
from unittest.mock import patch
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import general_autonomous_research as autonomous
import general_research_memory as memory
import general_offline_hypothesis_discovery as offline
import random
from general_nvidia_guard import initial_lock_state


def _hash_entry(entry):
    body = {key: value for key, value in entry.items() if key != "content_sha256"}
    return hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def sample_entry(direction="forward", entry_id=1, target="2026-10-20", status="HYPOTHESES_CAPTURED"):
    raw_proposal = {
        "hypothesis_id": "HYP-001" if direction == "forward" else "HYP-501",
        "discovery_direction": direction,
        "proposed_family": "bounded transition hypothesis",
        "research_rationale": "A simple historical relation is worth testing against chronological null baselines.",
        "known_risks": ["Multiple testing and nonstationarity."],
        "formal_execution_spec": None,
    }
    validated_proposal = memory._validate_proposal(raw_proposal)
    proposal = {key: validated_proposal[key] for key in memory.PROPOSAL_KEYS}
    entry = {
        "entry_id": entry_id,
        "cycle_id": hashlib.sha256(f"cycle-{entry_id}-{direction}".encode()).hexdigest(),
        "source": memory.SOURCE,
        "research_epoch": memory.RESEARCH_EPOCH,
        "direction": direction,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "target_date": target,
        "archive_sha256": "a" * 64,
        "runner_version": "0.9.0",
        "status": status,
        "research_report_sha256": "b" * 64,
        "research_report_content": "Synthetic report narrative for the " + direction + " direction.",
        "research_report_content_sha256": hashlib.sha256(
            ("Synthetic report narrative for the " + direction + " direction.").encode("utf-8")
        ).hexdigest(),
        "research_report_content_status": "STORED",
        "proposal_status": "VALID_PROPOSALS",
        "proposals": [proposal],
        "execution_spec_status": "VALID_EMPTY",
        "execution_spec": None,
        "execution_spec_sha256": None,
        "learning_notes": {
            "observations": ["The candidate is simple and reproducible."],
            "failed_approaches": [],
            "next_tests": ["Compare against a uniform random baseline."],
        },
        "evaluation_feedback": None,
        "failure": None,
        "discovery_window": {
            "start_date": "2026-09-01",
            "end_date": "2026-10-01",
            "draw_count": 20,
            "holdout_dates_copied": False,
            "archive_rows_copied": False,
        },
    }
    entry["content_sha256"] = _hash_entry(entry)
    return entry

class ResearchMemoryValidationTests(unittest.TestCase):
    def test_empty_memory_is_fresh_and_has_no_legacy_import(self):
        value = memory.empty_memory()
        self.assertEqual(value["entries"], [])
        self.assertEqual(value["research_epoch"], memory.RESEARCH_EPOCH)
        self.assertNotIn("general_memory", json.dumps(value).lower())

    def test_valid_entry_passes_schema_and_hash(self):
        entry = sample_entry()
        self.assertEqual(memory._validate_entry(entry, 1), entry)

    def test_report_content_hash_is_required_and_verified(self):
        entry = sample_entry()
        self.assertEqual(entry["research_report_content_status"], "STORED")
        broken = copy.deepcopy(entry)
        broken["research_report_content"] += " changed"
        broken["content_sha256"] = _hash_entry(broken)
        with self.assertRaisesRegex(memory.ResearchMemoryError, "report content or its hash"):
            memory._validate_entry(broken, 1)

    def test_report_content_cannot_retain_number_sets_or_secret_like_values(self):
        for unsafe in (
            "Candidate values: 1, 7, 13, 22, 34, 48.",
            "Provider credential: nvapi-abcdefghijklmnopqrstuvwxyz123456.",
        ):
            entry = sample_entry()
            entry["research_report_content"] = unsafe
            entry["research_report_content_sha256"] = hashlib.sha256(unsafe.encode("utf-8")).hexdigest()
            entry["content_sha256"] = _hash_entry(entry)
            with self.assertRaises(memory.ResearchMemoryError):
                memory._validate_entry(entry, 1)

    def test_report_sanitizer_extracts_machine_blocks_and_preserves_full_narrative(self):
        report = (
            "Narrative section A.\\n"
            "<HYPOTHESIS_PROPOSALS_JSON>machine block</HYPOTHESIS_PROPOSALS_JSON>\\n"
            "Narrative section B."
        )
        sanitized, status = memory._sanitize_research_report(report)
        self.assertEqual(status, "STORED")
        self.assertIn("Narrative section A.", sanitized)
        self.assertIn("Narrative section B.", sanitized)
        self.assertIn("stored in their structured directional fields", sanitized)
        self.assertNotIn("machine block", sanitized)

    def test_report_sanitizer_omits_consumed_dates_number_sets_and_secrets(self):
        cases = (
            ("The consumed validation date was 2026-10-20.", {"2026-10-20"}),
            ("The consumed validation date was 04.11.2026.", {"2026-11-04"}),
            ("The consumed validation date was 11/04/2026.", {"2026-11-04"}),
            ("A list appeared: 1, 7, 13, 22, 34, 48.", set()),
            ("An echoed credential was nvapi-abcdefghijklmnopqrstuvwxyz123456.", set()),
        )
        for report, forbidden_dates in cases:
            with self.subTest(report=report):
                sanitized, status = memory._sanitize_research_report(
                    report,
                    forbidden_validation_dates=forbidden_dates,
                )
                self.assertIsNone(sanitized)
                self.assertEqual(status, "OMITTED_SENSITIVE_CONTENT")

    def test_report_sanitizer_omits_malformed_structured_blocks(self):
        sanitized, status = memory._sanitize_research_report(
            "Narrative <HYPOTHESIS_PROPOSALS_JSON>missing close marker"
        )
        self.assertIsNone(sanitized)
        self.assertEqual(status, "OMITTED_UNSUPPORTED_FORMAT")

    def test_consumed_validation_dates_are_rejected_from_structured_text_too(self):
        with self.assertRaisesRegex(memory.ResearchMemoryError, "consumed validation date"):
            memory._reject_consumed_validation_dates(
                {"hypothesis": "Do not repeat date 2026-10-20."},
                {"2026-10-20"},
                "Synthetic proposal",
            )

    def test_learning_notes_redact_forbidden_dates_without_weakening_proposal_guards(self):
        forbidden = {"2020-08-02", "2026-11-05"}
        notes = {
            "observations": [
                "The 2020-08-02 scope boundary is also reserved.",
                "The equivalent date 02.08.2020 must not be retained.",
                "The same point was stated as August 2, 2020.",
                "Türkçe tarih biçimi 2 Ağustos 2020 must be redacted.",
            ],
            "failed_approaches": [
                "Ambiguous 11/05/2026 must be redacted when either reading is forbidden."
            ],
            "next_tests": [
                "An unrelated date 2026-10-20 remains unchanged."
            ],
        }
        sanitized = memory._redact_forbidden_validation_dates(notes, forbidden)
        serialized = memory._canonical(sanitized).decode("utf-8")
        self.assertNotIn("2020-08-02", serialized)
        self.assertNotIn("02.08.2020", serialized)
        self.assertNotIn("August 2, 2020", serialized)
        self.assertNotIn("2 Ağustos 2020", serialized)
        self.assertNotIn("11/05/2026", serialized)
        self.assertGreaterEqual(serialized.count("[reserved validation date omitted]"), 5)
        self.assertIn("2026-10-20", serialized)
        memory._reject_consumed_validation_dates(
            sanitized, forbidden, "Redacted learning notes"
        )

        # The same date remains forbidden in proposals and specifications.
        with self.assertRaisesRegex(memory.ResearchMemoryError, "consumed validation date"):
            memory._reject_consumed_validation_dates(
                {"hypothesis": "Use the 2020-08-02 holdout date."},
                forbidden,
                "Synthetic proposal",
            )


    def test_coordinator_synthetic_scope_date_does_not_block_model_spec_capture(self):
        forbidden = {"2020-08-02"}
        with tempfile.TemporaryDirectory() as directory:
            for direction in ("forward", "reverse"):
                report_path = Path(directory) / (direction + ".md")
                report_path.write_text(directional_report(direction), encoding="utf-8")
                _, _, _, proposals, specs, _ = memory._direction_artifacts(
                    direction,
                    report_path,
                    forbidden_validation_dates=forbidden,
                )
                self.assertEqual(proposals["status"], "VALID_PROPOSALS")
                self.assertEqual(specs["status"], "VALIDATED_SPECS")
                self.assertEqual(len(specs["specifications"]), 1)
                synthetic = specs["specifications"][0]["synthetic_test_summary"]
                self.assertEqual(synthetic["research_scope_start_date"], "2020-08-02")

            # The same boundary date remains forbidden when it appears in
            # model-authored proposal text, rather than coordinator metadata.
            unsafe_path = Path(directory) / "unsafe-reverse.md"
            unsafe_report = directional_report("reverse").replace(
                "A simple count baseline is being tested against a chronological null.",
                "The 2020-08-02 scope boundary is part of this hypothesis.",
            )
            unsafe_path.write_text(unsafe_report, encoding="utf-8")
            with self.assertRaisesRegex(
                memory.ResearchMemoryError, "consumed validation date"
            ):
                memory._direction_artifacts(
                    "reverse",
                    unsafe_path,
                    forbidden_validation_dates=forbidden,
                )

    def test_written_month_dates_are_rejected_when_they_match_reserved_holdouts(self):
        for report in (
            "The sealed date is October 21, 2026.",
            "Mühürlü tarih 21 Ekim 2026 olarak not edildi.",
        ):
            with self.subTest(report=report):
                self.assertIsNone(
                    memory._sanitize_research_report(
                        report,
                        forbidden_validation_dates={"2026-10-21"},
                    )[0]
                )
                with self.assertRaisesRegex(memory.ResearchMemoryError, "reserved validation date"):
                    memory._reject_consumed_validation_dates(
                        {"hypothesis": report},
                        {"2026-10-21"},
                        "Synthetic proposal",
                    )

    def test_reserved_validation_windows_expand_forward_and_reverse_ranges(self):
        plan = {
            "regimes": {
                "R60": {
                    "validation_start_date": "2026-10-20",
                    "validation_end_date": "2026-10-22",
                    "reverse_validation_start_date": "2026-10-25",
                    "reverse_validation_end_date": "2026-10-26",
                }
            }
        }
        reserved = memory._reserved_validation_dates(plan)
        self.assertEqual(
            reserved,
            {
                "2026-10-20", "2026-10-21", "2026-10-22",
                "2026-10-25", "2026-10-26",
            },
        )
        sanitized, status = memory._sanitize_research_report(
            "The sealed validation interval includes 2026-10-21.",
            forbidden_validation_dates=reserved,
        )
        self.assertIsNone(sanitized)
        self.assertEqual(status, "OMITTED_SENSITIVE_CONTENT")

    def test_invalid_or_oversized_reserved_validation_windows_fail_closed(self):
        invalid_plans = (
            {},
            {"regimes": {}},
            {"regimes": {"R60": {}}},
            {
                "regimes": {"R60": {
                    "validation_start_date": "2026-10-20",
                    "validation_end_date": None,
                }}
            },
            {
                "regimes": {"R60": {
                    "validation_start_date": "not-a-date",
                    "validation_end_date": "2026-10-22",
                }}
            },
            {
                "regimes": {"R60": {
                    "validation_start_date": "2026-10-23",
                    "validation_end_date": "2026-10-22",
                }}
            },
            {
                "regimes": {"R60": {
                    "validation_start_date": "2020-01-01",
                    "validation_end_date": "2030-02-01",
                }}
            },
        )
        for plan in invalid_plans:
            with self.subTest(plan=plan):
                with self.assertRaises(memory.ResearchMemoryError):
                    memory._reserved_validation_dates(plan)

    def test_numeric_freeform_narrative_is_omitted_even_without_a_six_number_set(self):
        sanitized, status = memory._sanitize_research_report(
            "The exploratory approach was reviewed in 4 separate folds."
        )
        self.assertIsNone(sanitized)
        self.assertEqual(status, "OMITTED_NUMERIC_CONTENT")

    def test_benign_mathematical_class_sizes_are_not_misclassified_as_predictions(self):
        safe_values = (
            "MOD5 residue classes each contain 12 numbers, giving a uniformity baseline.",
            "Each of the five residue classes contains twelve numbers.",
            "The expected count is 1.2 numbers per draw for each class.",
            "The 12-number class size is a combinatorial property, not a prediction.",
            "Twelve values belong to each residue class in the 1-to-60 pool.",
        )
        for value in safe_values:
            with self.subTest(value=value):
                memory._reject_candidate_value_references({"observations": [value]}, "Safe note")

    def test_single_drawn_number_values_are_rejected_without_blocking_math_counts(self):
        unsafe_values = (
            "Drawn number: 17.",
            "17 was drawn.",
            "17 has been drawn.",
            "The drawn number was 17.",
            "Çekilen sayı: 17.",
            "Çekilen sayı on yedi.",
            "17 çekildi.",
            "17 numarası çekildi.",
        )
        for value in unsafe_values:
            with self.subTest(value=value):
                with self.assertRaisesRegex(
                    memory.ResearchMemoryError, "candidate/predicted number value"
                ):
                    memory._reject_candidate_value_references(value, "Unsafe drawn value")

        safe_values = (
            "Each MOD5 class contains 12 numbers.",
            "17 observations were drawn from a synthetic sample.",
            "The experiment drew 17 observations from a synthetic distribution.",
            "Each residue class contains twelve values.",
        )
        for value in safe_values:
            with self.subTest(value=value):
                memory._reject_candidate_value_references(value, "Safe mathematical note")

        for value in ("17 was drawn.", "Çekilen sayı: 17.", "17 çekildi."):
            payload = {
                "schema_version": 1,
                "observations": [value],
                "failed_approaches": [],
                "next_tests": [],
            }
            report = (
                memory.LESSONS_START
                + json.dumps(payload, ensure_ascii=False)
                + memory.LESSONS_END
            )
            with self.subTest(learning_note=value):
                with self.assertRaisesRegex(
                    memory.ResearchMemoryError, "candidate/predicted number value"
                ):
                    memory._parse_learning_notes(report)

            entry = sample_entry()
            entry["learning_notes"]["observations"] = [value]
            entry["content_sha256"] = _hash_entry(entry)
            with self.subTest(stored_learning_note=value):
                with self.assertRaisesRegex(
                    memory.ResearchMemoryError, "candidate/predicted number value"
                ):
                    memory._validate_entry(entry, 1)

    def test_candidate_value_and_partial_ranking_phrases_remain_blocked(self):
        unsafe_values = (
            "Candidate number: 17.",
            "Predicted value 22.",
            "Top-ranked numbers: 17 and 22.",
            "Numbers: 17, 24.",
            "Values: 22.",
            "Numbers are 17 and 24.",
            "Sayılar: on yedi ve yirmi dört.",
            "Values: seventeen and twenty four.",
            "17 is the highest-ranked candidate.",
            "The candidate is 17 and remains unverified.",
            "Aday sayısı: on iki.",
            "Aday değer on yedi olarak seçildi.",
            "Tahmin edilen sayı on yedi.",
            "Kazanan değer: yirmi dört.",
            "On yedi aday olarak belirlendi.",
        )
        for value in unsafe_values:
            with self.subTest(value=value):
                with self.assertRaisesRegex(
                    memory.ResearchMemoryError, "candidate/predicted number value"
                ):
                    memory._reject_candidate_value_references(value, "Unsafe note")

    def test_structured_candidate_values_and_partial_rankings_are_rejected(self):
        unsafe_values = (
            {"hypothesis": "The candidate is 17."},
            {"output_rule": "Top-ranked values: 17, 22 and 31."},
            {"known_risks": ["Predicted number: 22."]},
            {"hypothesis": "17 is the highest-ranked candidate."},
            {"hypothesis": "Number 17 remains only a candidate value."},
            {"output_rule": "Candidate values include 17 and 22."},
        )
        for value in unsafe_values:
            with self.subTest(value=value):
                with self.assertRaisesRegex(
                    memory.ResearchMemoryError, "candidate/predicted number value"
                ):
                    memory._reject_candidate_value_references(value, "Synthetic proposal")

        memory._reject_candidate_value_references(
            {"exact_definition": "Use MOD5 and fixed 5-fold validation in R60."},
            "Synthetic proposal",
        )


    def test_written_number_sets_and_candidate_values_are_rejected(self):
        unsafe_sets = (
            "Candidate values: three, nine, fifteen, twenty-four, thirty-six and fifty.",
            "Aday sayıları: üç, dokuz, on beş, yirmi dört, otuz altı ve elli.",
            "The winning numbers were 3, 9, 15, 24, 36 and 50.",
        )
        for value in unsafe_sets:
            with self.subTest(value=value):
                with self.assertRaisesRegex(memory.ResearchMemoryError, "six-number value set"):
                    memory._reject_number_values({"notes": [value]}, "test")

        unsafe_candidates = (
            {"hypothesis": "The winning number is seventeen."},
            {"hypothesis": "The top-ranked value is twenty-four."},
            {"hypothesis": "17 is the highest-ranked candidate."},
            {"hypothesis": "Aday değer on yedi olarak seçildi."},
            {"hypothesis": "Aday sayıları: on yedi."},
            {"hypothesis": "Kazanan değerleri: yirmi dört."},
            {"hypothesis": "On yedi aday olarak belirlendi."},
            {"output_rule": "Predicted values: three, nine and fifteen."},
        )
        for value in unsafe_candidates:
            with self.subTest(value=value):
                with self.assertRaisesRegex(
                    memory.ResearchMemoryError, "candidate/predicted number value"
                ):
                    memory._reject_candidate_value_references(value, "Synthetic proposal")

        memory._reject_candidate_value_references(
            {"exact_definition": "Use MOD5 with fixed 5-fold validation in R60."},
            "Synthetic proposal",
        )

    def test_stored_proposal_cannot_bypass_candidate_value_guard(self):
        entry = sample_entry()
        entry["proposals"][0]["hypothesis"] = "The candidate is 17."
        entry["content_sha256"] = _hash_entry(entry)
        with self.assertRaisesRegex(
            memory.ResearchMemoryError, "candidate/predicted number value"
        ):
            memory._validate_entry(entry, 1)

        entry = sample_entry()
        entry["learning_notes"]["observations"] = [
            "Predicted value 22 is not permitted in persistent memory."
        ]
        entry["content_sha256"] = _hash_entry(entry)
        with self.assertRaisesRegex(
            memory.ResearchMemoryError, "candidate/predicted number value"
        ):
            memory._validate_entry(entry, 1)

    def test_stored_entries_reject_inflected_turkish_candidate_values(self):
        entry = sample_entry()
        entry["proposals"][0]["hypothesis"] = "Aday sayıları: on yedi."
        entry["content_sha256"] = _hash_entry(entry)
        with self.assertRaisesRegex(
            memory.ResearchMemoryError, "candidate/predicted number value"
        ):
            memory._validate_entry(entry, 1)

        entry = sample_entry()
        entry["learning_notes"]["observations"] = [
            "Kazanan değerleri: yirmi dört."
        ]
        entry["content_sha256"] = _hash_entry(entry)
        with self.assertRaisesRegex(
            memory.ResearchMemoryError, "candidate/predicted number value"
        ):
            memory._validate_entry(entry, 1)

    def test_legacy_source_or_epoch_is_rejected(self):
        entry = sample_entry()
        entry["source"] = "GENERAL/legacy"
        entry["content_sha256"] = _hash_entry(entry)
        with self.assertRaisesRegex(memory.ResearchMemoryError, "GENERAL research engine"):
            memory._validate_entry(entry, 1)

    def test_wrong_direction_proposal_is_rejected(self):
        entry = sample_entry("forward")
        entry["proposals"][0]["discovery_direction"] = "reverse"
        entry["content_sha256"] = _hash_entry(entry)
        with self.assertRaisesRegex(memory.ResearchMemoryError, "another direction"):
            memory._validate_entry(entry, 1)

    def test_six_number_set_is_rejected_from_memory(self):
        entry = sample_entry()
        entry["learning_notes"]["observations"] = ["Example output: 3, 9, 15, 24, 36, 50"]
        entry["content_sha256"] = _hash_entry(entry)
        with self.assertRaisesRegex(memory.ResearchMemoryError, "six-number value set"):
            memory._validate_entry(entry, 1)

    def test_six_number_sets_with_common_delimiters_are_rejected(self):
        for value in (
            "1; 5; 9; 12; 20; 45",
            "1 5 9 12 20 45",
            "1/5/9/12/20/45",
            '"1", "5", "9", "12", "20", "45"',
            "01, 07, 13, 22, 34, 48.",
            "1-7-13-22-34-48",
        ):
            with self.subTest(value=value):
                with self.assertRaisesRegex(memory.ResearchMemoryError, "six-number value set"):
                    memory._reject_number_values({"notes": [value]}, "test")
        memory._reject_number_values(
            {"notes": ["Six independent facts: 6 draws, 60 rows, and 5 folds."]},
            "test",
        )

    def test_consumed_feedback_must_not_be_relabelled_as_independent(self):
        entry = sample_entry()
        entry["evaluation_feedback"] = {
            "holdout_consumed": False,
            "retrospective_only": False,
            "holdout": {},
            "cross_validation": {},
        }
        entry["content_sha256"] = _hash_entry(entry)
        with self.assertRaisesRegex(memory.ResearchMemoryError, "safe summary schema"):
            memory._validate_entry(entry, 1)

    def test_memory_rejects_tampered_content_hash(self):
        entry = sample_entry()
        entry["learning_notes"]["observations"] = ["Changed after hashing."]
        value = memory.empty_memory()
        value["entries"] = [entry]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "memory.json"
            path.write_text(json.dumps(value), encoding="utf-8")
            with self.assertRaisesRegex(memory.ResearchMemoryError, "hash mismatch"):
                memory.load_memory(path)


class PendingCandidateResumeTests(unittest.TestCase):
    @staticmethod
    def _validated_entry(root, direction="forward", target="2026-11-04", archive_sha="a" * 64):
        report_path = root / (direction + ".md")
        report_path.write_text(directional_report(direction), encoding="utf-8")
        return memory._build_entry(
            entry_id=1,
            run_id="900001",
            run_attempt="1",
            target_date=target,
            archive_sha256=archive_sha,
            direction=direction,
            report_path=report_path,
            discovery_window={
                "start_date": "2026-08-01",
                "end_date": "2026-10-01",
                "draw_count": 30,
                "holdout_dates_copied": False,
                "archive_rows_copied": False,
            },
            outcome="RESEARCH_COMPLETE_UNEVALUATED",
            failed_direction=None,
            failed_stage=None,
            error_type=None,
            shared_failure=False,
            evaluation=None,
        )

    def test_pending_candidate_requires_exact_target_archive_and_passing_spec(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            entry = self._validated_entry(root)
            self.assertEqual(entry["proposal_status"], "VALID_PROPOSALS")
            self.assertEqual(entry["execution_spec_status"], "VALIDATED_SPECS")
            self.assertIsNone(entry["evaluation_feedback"])
            self.assertEqual(
                memory.run_synthetic_contract_tests(entry["execution_spec"])["status"],
                "PASS",
            )
            canonical_proposal = memory._validate_proposal(
                entry["proposals"][0], canonical=True
            )
            self.assertEqual(
                {key: canonical_proposal[key] for key in memory.PROPOSAL_KEYS},
                entry["proposals"][0],
            )
            self.assertTrue(
                memory.execution_spec_matches_proposal(
                    entry["proposals"][0], entry["execution_spec"]
                )
            )
            path = root / "memory.json"
            value = memory.empty_memory()
            value["entries"] = [entry]
            write_json(path, value)
            original_memory_bytes = path.read_bytes()

            pending = memory.find_pending_candidate(
                "forward", "2026-11-04", "a" * 64, memory_path=path
            )
            self.assertIsNotNone(pending)
            self.assertEqual(pending["proposal"]["hypothesis_id"], "HYP-001")
            self.assertEqual(pending["direction"], "forward")
            self.assertEqual(pending["source_status"], "HYPOTHESES_CAPTURED")
            self.assertIsNone(memory.find_pending_candidate(
                "forward", "2026-11-05", "a" * 64, memory_path=path
            ))
            self.assertIsNone(memory.find_pending_candidate(
                "forward", "2026-11-04", "b" * 64, memory_path=path
            ))
            self.assertIsNone(memory.find_pending_candidate(
                "reverse", "2026-11-04", "a" * 64, memory_path=path
            ))
            self.assertEqual(path.read_bytes(), original_memory_bytes)

    def test_evaluated_candidate_is_not_resumed_again(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            entry = self._validated_entry(root)
            entry["status"] = "EVALUATED"
            entry["evaluation_feedback"] = {
                "status": "EVALUATED_EXPLORATORY_FIXED_SPEC",
                "claim_id": "c" * 64,
                "candidate_id": entry["proposals"][0]["hypothesis_id"],
                "spec_sha256": entry["execution_spec_sha256"],
                "holdout": {},
                "cross_validation": {},
                "holdout_consumed": True,
                "retrospective_only": False,
                "raw_holdout_dates_stored": False,
                "per_draw_results_stored": False,
                "draw_number_values_stored": False,
                "interpretation": "The fixed candidate completed its sealed evaluation.",
            }
            entry["content_sha256"] = _hash_entry(entry)
            path = root / "memory.json"
            value = memory.empty_memory()
            value["entries"] = [entry]
            write_json(path, value)

            self.assertIsNone(memory.find_pending_candidate(
                "forward", "2026-11-04", "a" * 64, memory_path=path
            ))


class DirectionalMemoryContextTests(unittest.TestCase):
    def test_v3_memory_rejects_invalid_package_scope_and_filters_overlapping_history(self):
        valid = sample_entry(entry_id=1, target="2026-10-20")
        valid["discovery_window"].update({
            "package_id": "c" * 64,
            "partition_version": 3,
            "package_start_date": "2026-08-20",
            "package_end_date": "2026-10-05",
        })
        valid["content_sha256"] = _hash_entry(valid)
        self.assertEqual(memory._validate_entry(valid, 1), valid)

        invalid = copy.deepcopy(valid)
        invalid["discovery_window"]["package_start_date"] = "2026-09-15"
        invalid["content_sha256"] = _hash_entry(invalid)
        with self.assertRaisesRegex(memory.ResearchMemoryError, "outside its immutable package interval"):
            memory._validate_entry(invalid, 1)

        overlapping = sample_entry(entry_id=2, target="2026-10-25")
        overlapping["discovery_window"]["end_date"] = "2026-10-15"
        overlapping["discovery_window"].update({
            "package_id": "d" * 64,
            "partition_version": 3,
            "package_start_date": "2026-08-20",
            "package_end_date": "2026-10-20",
        })
        overlapping["content_sha256"] = _hash_entry(overlapping)
        payload = memory.empty_memory()
        payload["entries"] = [valid, overlapping]
        with tempfile.TemporaryDirectory() as directory:
            import json
            path = Path(directory) / "memory.json"
            path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            context = memory.direction_context(
                "forward", "2026-11-26",
                memory_path=path,
                package_start_date="2026-10-10",
            )
        self.assertEqual(len(context), 1)
        self.assertEqual(context[0]["prior_target_date"], "2026-10-20")

    def test_context_uses_only_same_direction_and_older_target_entries(self):
        value = memory.empty_memory()
        value["entries"] = [
            sample_entry("forward", 1, "2026-10-20"),
            sample_entry("reverse", 2, "2026-10-20"),
            sample_entry("forward", 3, "2026-11-04"),
            sample_entry("forward", 4, "2026-11-05"),
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "memory.json"
            path.write_text(json.dumps(value), encoding="utf-8")
            forward = memory.direction_context("forward", "2026-11-04", memory_path=path)
            reverse = memory.direction_context("reverse", "2026-11-04", memory_path=path)
        self.assertEqual(len(forward), 2)
        self.assertEqual(forward[0]["direction"], "forward")
        self.assertEqual(forward[0]["prior_target_date"], "2026-11-04")
        self.assertEqual(len(reverse), 1)
        self.assertEqual(reverse[0]["direction"], "reverse")
        self.assertNotIn("2026-11-05", [item["prior_target_date"] for item in forward])

    def test_large_memory_entry_and_learning_notes_are_preserved_without_truncation(self):
        entry = sample_entry("forward", 1, "2026-11-04")
        entry["proposals"][0]["proposed_family"] = "A" * 1800
        entry["learning_notes"] = {
            "observations": ["An observation with enough detail. " * 30 for _ in range(8)],
            "failed_approaches": ["A failed approach with enough detail. " * 30 for _ in range(8)],
            "next_tests": ["A next test with enough detail. " * 30 for _ in range(8)],
        }
        entry["content_sha256"] = _hash_entry(entry)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "memory.json"
            value = memory.empty_memory()
            value["entries"] = [entry]
            write_json(path, value)
            context = memory.direction_context("forward", "2026-11-04", memory_path=path)
        self.assertEqual(len(context), 1)
        self.assertEqual(context[0]["proposals_in_memory"], 1)
        self.assertEqual(len(context[0]["hypotheses"]), 1)
        self.assertEqual(len(context[0]["hypotheses"][0]["proposed_family"]), 1800)
        self.assertNotIn("truncated_fields", context[0]["hypotheses"][0])
        self.assertEqual(context[0]["learning_notes"], entry["learning_notes"])
        self.assertLessEqual(len(memory._canonical(context)), memory.MAX_CONTEXT_BYTES)

    def test_offline_context_keeps_every_candidate_and_prior_directional_history(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive_path = root / "archive.json"
            memory_path = root / "research-memory.json"
            report_path = root / "offline-report.json"
            generator = random.Random(20261111)
            start = date(2020, 8, 2)
            archive = [
                {
                    "date": (start + timedelta(days=index * 3)).isoformat(),
                    "numbers": sorted(generator.sample(range(1, 61), 6)),
                }
                for index in range(120)
            ]
            archive_path.write_text(
                json.dumps(archive, separators=(",", ":")),
                encoding="utf-8",
            )
            result = offline.run_cycle(
                archive_path=archive_path,
                sealed_ledger_path=root / "missing-sealed-ledger.json",
                memory_path=memory_path,
                report_path=report_path,
            )
            self.assertEqual(result["candidate_count"], len(result["candidates"]))

            persisted = memory.load_memory(memory_path)
            stored_candidates = persisted["offline_research"]["entries"][0]["candidates"]

            # Future candidate-generation revisions may exceed today's 16-template
            # grammar. The storage validator must not retain the old 16-item ceiling.
            expanded_candidates = copy.deepcopy(stored_candidates)
            while len(expanded_candidates) < 40:
                candidate = copy.deepcopy(
                    stored_candidates[len(expanded_candidates) % len(stored_candidates)]
                )
                new_id = f"HYP-{len(expanded_candidates) + 1:03d}"
                candidate["hypothesis_id"] = new_id
                candidate["proposal"]["hypothesis_id"] = new_id
                expanded_candidates.append(candidate)
            expanded_offline_memory = copy.deepcopy(persisted["offline_research"])
            expanded_entry = copy.deepcopy(expanded_offline_memory["entries"][0])
            expanded_entry["candidates"] = expanded_candidates
            expanded_entry["content_sha256"] = offline._entry_hash(expanded_entry)
            expanded_offline_memory["entries"][0] = expanded_entry
            validated_expanded = offline.validate_memory_document(expanded_offline_memory)
            self.assertEqual(len(validated_expanded["entries"][0]["candidates"]), 40)

            target = result["target_date"]
            target_day = date.fromisoformat(target)
            prior_entries = []
            for entry_id in (1, 2):
                entry = sample_entry("forward", entry_id, target)
                entry["discovery_window"]["start_date"] = (
                    target_day - timedelta(days=60)
                ).isoformat()
                entry["discovery_window"]["end_date"] = (
                    target_day - timedelta(days=3)
                ).isoformat()
                entry["content_sha256"] = _hash_entry(entry)
                prior_entries.append(entry)
            persisted["entries"] = prior_entries
            memory_path.write_bytes(memory._canonical(persisted) + b"\n")
            before_context = memory_path.read_bytes()

            forward_context = memory.direction_context(
                "forward", target, memory_path=memory_path
            )
            reverse_context = memory.direction_context(
                "reverse", target, memory_path=memory_path
            )

            self.assertEqual(memory_path.read_bytes(), before_context)

        offline_context = next(
            item for item in forward_context
            if item.get("source") == "GENERAL/offline-symbolic-discovery"
        )
        self.assertEqual(offline_context["context_schema_version"], 3)
        self.assertEqual(
            offline_context["candidate_transfer_mode"],
            "FULL_VALIDATED_RECORDS",
        )
        self.assertIs(offline_context["candidate_context_truncated"], False)
        self.assertEqual(
            offline_context["candidates_in_context"],
            len(stored_candidates),
        )
        self.assertEqual(
            offline_context["candidates_in_memory"],
            len(stored_candidates),
        )
        self.assertEqual(offline_context["candidates"], stored_candidates)
        self.assertTrue(all(
            "proposal" in candidate
            and "execution_spec" in candidate
            and "synthetic_tests" in candidate
            and "forward_walk_forward" in candidate
            and "time_ordered_cross_validation" in candidate
            and "reverse_retrospective_only" in candidate
            for candidate in offline_context["candidates"]
        ))
        self.assertLessEqual(
            len(memory._canonical([offline_context])),
            memory.MAX_OFFLINE_CONTEXT_BYTES,
        )
        self.assertLessEqual(
            len(memory._canonical(forward_context)),
            memory.MAX_CONTEXT_BYTES,
        )
        prior_forward_entries = [
            item for item in forward_context if item.get("source") == memory.SOURCE
        ]
        self.assertEqual(len(prior_forward_entries), 2)
        self.assertTrue(all(item["direction"] == "forward" for item in prior_forward_entries))
        self.assertEqual(reverse_context, [])
        self.assertNotIn("draw_numbers", json.dumps(forward_context))

    def test_offline_context_keeps_64_candidates_without_a_sixteen_candidate_prompt_cap(self):
        candidates = []
        for index in range(64):
            candidates.append({
                "hypothesis_id": f"HYP-{index + 1:03d}",
                "family": "scalable synthetic family",
                "template_id": f"template-{index + 1:03d}",
                "proposal": {"hypothesis_id": f"HYP-{index + 1:03d}", "exact_definition": f"Exact, independently specified synthetic definition {index + 1}."},
                "execution_spec": {"schema_version": 1, "score_expression": {"op": "const", "value": index + 1}},
                "specification_sha256": "a" * 64,
                "training_signal": {
                    "training_draw_count": 100,
                    "distinct_score_values": 60,
                    "score_range": 12,
                    "selection_source": "training_prefix_only",
                    "validation_data_used": False,
                    "target_data_used": False,
                },
                "synthetic_tests": {
                    "status": "PASS",
                    "synthetic_cases": 8,
                    "ranked_values_checked": 60,
                    "target_values_used": False,
                    "real_archive_used": False,
                },
                "forward_walk_forward": {
                    "mean_hits_out_of_6": 0.6,
                    "uniform_random_expected_hits_out_of_6": 0.6,
                    "validation_draw_count": 10,
                    "standard_error_of_mean_hits": 0.1,
                    "predictive_claim": False,
                },
                "time_ordered_cross_validation": {
                    "mean_hits_out_of_6": 0.6,
                    "uniform_random_expected_hits_out_of_6": 0.6,
                    "validation_draw_count": 10,
                    "standard_error_of_mean_hits": 0.1,
                    "folds": 5,
                    "predictive_claim": False,
                },
                "reverse_retrospective_only": {
                    "status": "RETROSPECTIVE_ONLY",
                    "mean_hits_out_of_6": 0.6,
                    "standard_error_of_mean_hits": 0.1,
                    "evaluated_draw_count": 10,
                    "uniform_random_expected_hits_out_of_6": 0.6,
                    "predictive_evidence": False,
                },
            })
        offline_entry = {
            "target_date": "2026-11-10",
            "created_at_utc": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(),
            "candidates": candidates,
            "development_window": {
                "draw_count": 10,
                "window_sha256": "b" * 64,
            },
        }
        synthetic_memory = {
            "entries": [],
            "offline_research": {"entries": [offline_entry]},
        }
        with patch.object(memory, "load_memory", return_value=synthetic_memory):
            context = memory.direction_context("forward", "2026-11-11")
        offline_context = context[0]
        self.assertEqual(offline_context["candidates_in_memory"], 64)
        self.assertEqual(offline_context["candidates_in_context"], 64)
        self.assertEqual(offline_context["candidate_transfer_mode"], "FULL_VALIDATED_RECORDS")
        self.assertFalse(offline_context["candidate_context_truncated"])
        self.assertEqual(
            [candidate["hypothesis_id"] for candidate in offline_context["candidates"]],
            [f"HYP-{index + 1:03d}" for index in range(64)],
        )
        self.assertTrue(all("execution_spec" in candidate for candidate in offline_context["candidates"]))
        self.assertLessEqual(
            len(memory._canonical([offline_context])),
            memory.MAX_OFFLINE_CONTEXT_BYTES,
        )

    def test_offline_context_over_budget_fails_closed_without_partial_candidate_list(self):
        candidates = [{
            "hypothesis_id": "HYP-001",
            "family": "large synthetic family",
            "template_id": "large-template",
            "proposal": {"exact_definition": "x" * (memory.MAX_OFFLINE_CONTEXT_BYTES + 100)},
            "specification_sha256": "a" * 64,
            "training_signal": {},
            "synthetic_tests": {},
            "forward_walk_forward": {},
            "time_ordered_cross_validation": {},
            "reverse_retrospective_only": {},
        }]
        offline_entry = {
            "target_date": "2026-11-10",
            "created_at_utc": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(),
            "candidates": candidates,
            "development_window": {"draw_count": 10, "window_sha256": "b" * 64},
        }
        synthetic_memory = {"entries": [], "offline_research": {"entries": [offline_entry]}}
        with patch.object(memory, "load_memory", return_value=synthetic_memory):
            with self.assertRaisesRegex(memory.ResearchMemoryError, "byte budget"):
                memory.direction_context("forward", "2026-11-11")

    def test_target_independent_candidates_are_forward_only_and_strictly_pre_target(self):
        import general_target_independent_research as target_independent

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
            "discovery_target_date": "2026-12-03",
            "discovery_archive_sha256": "a" * 64,
            "discovery_window_start_date": "2020-08-02",
            "discovery_window_end_date": "2026-12-01",
            "discovery_window_draw_count": 1000,
            "discovered_at_utc": "2026-12-04T00:00:00+00:00",
        })
        target_independent._validate_candidate_record(candidate)

        payload = memory.empty_memory()
        namespace = payload["target_independent_research"]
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
            "discovery_archive_sha256": "a" * 64,
            "discovery_window_draw_count": 1000,
            "family_test_counts": {
                family: 1 if family == candidate["family"] else 0
                for family in target_independent.FAMILIES
            },
            "history_start_date": "2020-08-02",
            "history_end_date": "2026-12-01",
            "test_start_date": "2026-10-01",
            "test_end_date": "2026-12-01",
            "isolated_target_date": "2026-12-03",
            "test_draw_count": 30,
            "mean_hits_out_of_6": 1.2,
            "random_baseline": 0.6,
            "created_at_utc": datetime.now(timezone.utc).isoformat(),
            "candidate_generation_used_archive_values": False,
            "active_target_excluded_from_scoring": True,
            "active_target_numbers_used_for_scoring": False,
            "candidate_selection": "NONE",
            "predictive_evidence": False,
        }

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "memory.json"
            write_json(path, payload)
            forward = memory.direction_context(
                "forward",
                "2026-12-10",
                memory_path=path,
                package_start_date="2026-12-08",
            )
            reverse = memory.direction_context(
                "reverse",
                "2026-12-10",
                memory_path=path,
                package_start_date="2026-12-08",
            )
            same_target = memory.direction_context(
                "forward",
                "2026-12-03",
                memory_path=path,
            )
            overlapping_package = memory.direction_context(
                "forward",
                "2026-12-10",
                memory_path=path,
                package_start_date="2026-12-03",
            )

        self.assertEqual(len(forward), 1)
        self.assertEqual(
            forward[0]["source"],
            "GENERAL/target-independent-symbolic-discovery",
        )
        self.assertEqual(forward[0]["candidates_in_context"], 1)
        self.assertEqual(forward[0]["candidates"][0]["candidate_id"], candidate["candidate_id"])
        self.assertFalse(forward[0]["predictive_evidence"])
        self.assertEqual(reverse, [])
        self.assertEqual(same_target, [])
        self.assertEqual(overlapping_package, [])

    def test_target_independent_context_has_no_sixty_four_candidate_ceiling(self):
        import general_target_independent_research as target_independent

        candidates = []
        for index in range(65):
            candidate = target_independent.candidate_at(index)
            candidate.update({
                "synthetic_tests": {
                    "status": "PASS",
                    "synthetic_cases": 3,
                    "ranked_values_checked": 60,
                },
                "walk_forward": {
                    "validation_draw_count": 960,
                    "mean_hits_out_of_6": 1.2,
                    "standard_error_of_mean_hits": 0.1,
                    "uniform_random_expected_hits_out_of_6": 0.6,
                    "zero_hit_count": 100,
                    "six_hit_count": 0,
                    "predictive_evidence": False,
                    "independent_confirmation": False,
                },
                "time_ordered_cross_validation": {
                    "fold_count": 5,
                    "validation_draw_count": 960,
                    "mean_hits_out_of_6": 1.2,
                    "uniform_random_expected_hits_out_of_6": 0.6,
                    "predictive_evidence": False,
                    "independent_confirmation": False,
                },
                "discovery_target_date": "2026-12-03",
                "discovery_archive_sha256": "a" * 64,
                "discovery_window_start_date": "2020-08-02",
                "discovery_window_end_date": "2026-12-01",
                "discovery_window_draw_count": 1000,
                "discovered_at_utc": "2026-12-04T00:00:00+00:00",
            })
            candidates.append(candidate)

        state = target_independent.empty_memory()
        state["promising_candidates"] = candidates
        context = memory._target_independent_context_item(
            state,
            date(2026, 12, 10),
            None,
            datetime(2026, 12, 11, tzinfo=timezone.utc),
        )
        self.assertIsNotNone(context)
        self.assertEqual(len(context["candidates"]), 65)
        self.assertEqual(context["candidates_in_memory"], 65)
        self.assertEqual(context["candidates_in_context"], 65)
        self.assertFalse(context["candidate_context_truncated"])
        self.assertEqual(context["candidate_transfer_mode"], "FULL_GENERATION_ORDER")

    def test_target_independent_append_rejects_a_batch_that_drops_tested_candidates(self):
        import general_target_independent_research as target_independent

        payload = memory.empty_memory()
        namespace = copy.deepcopy(payload["target_independent_research"])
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
            "discovery_target_date": "2026-12-03",
            "discovery_archive_sha256": "a" * 64,
            "discovery_window_start_date": "2020-08-02",
            "discovery_window_end_date": "2026-12-01",
            "discovery_window_draw_count": 1000,
            "discovered_at_utc": "2026-12-04T00:00:00+00:00",
        })
        namespace.update({
            "next_candidate_index": 2,
            "total_candidates_tested": 2,
            "total_batches": 1,
            "family_test_counts": {
                "distance_kernel": 1,
                "recency_distance_kernel": 1,
                "age_additive_distance_kernel": 0,
            },
            # Deliberately omit catalogue index 1, although this batch claims
            # that both indices 0 and 1 were successfully tested.
            "promising_candidates": [candidate],
            "last_batch": {
                "start_index": 0,
                "end_index": 2,
                "candidate_count": 2,
                "archive_sha256": "a" * 64,
                "discovery_archive_sha256": "a" * 64,
                "discovery_window_draw_count": 1000,
                "family_test_counts": {
                    "distance_kernel": 1,
                    "recency_distance_kernel": 1,
                    "age_additive_distance_kernel": 0,
                },
                "history_start_date": "2020-08-02",
                "history_end_date": "2026-12-01",
                "test_start_date": "2026-10-01",
                "test_end_date": "2026-12-01",
                "isolated_target_date": "2026-12-03",
                "test_draw_count": 30,
                "mean_hits_out_of_6": 1.2,
                "random_baseline": 0.6,
                "created_at_utc": "2026-12-04T00:00:00+00:00",
                "candidate_generation_used_archive_values": False,
                "active_target_excluded_from_scoring": True,
                "active_target_numbers_used_for_scoring": False,
                "candidate_selection": "NONE",
                "predictive_evidence": False,
            },
        })

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "memory.json"
            write_json(path, payload)
            original = path.read_bytes()
            with self.assertRaisesRegex(
                memory.ResearchMemoryError,
                "Every successfully tested target-independent candidate must be retained",
            ):
                memory.append_target_independent_research_memory(
                    namespace,
                    path=path,
                )
            self.assertEqual(path.read_bytes(), original)

    def test_direction_context_refuses_invalid_direction(self):
        with self.assertRaisesRegex(memory.ResearchMemoryError, "Direction"):
            memory.direction_context("both", "2026-11-04")

    def test_learning_notes_block_is_structured_and_number_safe(self):
        report = (
            memory.LESSONS_START
            + json.dumps({
                "schema_version": 1,
                "observations": ["A fixed tie-break improves reproducibility."],
                "failed_approaches": ["A moving threshold was not reproducible."],
                "next_tests": ["Compare the fixed rule with a null baseline."],
            })
            + memory.LESSONS_END
        )
        notes = memory._parse_learning_notes(report)
        self.assertEqual(len(notes["observations"]), 1)
        bad = report.replace("A fixed tie-break improves reproducibility.", "Prediction: 3, 9, 15, 24, 36, 50")
        with self.assertRaisesRegex(memory.ResearchMemoryError, "six-number value set"):
            memory._parse_learning_notes(bad)
        benign = report.replace(
            "A fixed tie-break improves reproducibility.",
            "MOD5 residue classes each contain 12 numbers.",
        )
        parsed_benign = memory._parse_learning_notes(benign)
        self.assertEqual(
            parsed_benign["observations"],
            ["MOD5 residue classes each contain 12 numbers."],
        )
        partial = report.replace(
            "A fixed tie-break improves reproducibility.",
            "The candidate is 17 and remains unverified.",
        )
        with self.assertRaisesRegex(
            memory.ResearchMemoryError, "candidate/predicted number value"
        ):
            memory._parse_learning_notes(partial)


def directional_report(direction):
    source_id = "HYP-001"
    slot = "A" if direction == "forward" else "C"
    spec = {
        "schema_version": 2,
        "direction": direction,
        "score_expression": {
            "op": "bool_to_number",
            "arg": {
                "op": "contains_candidate",
                "state": {"op": "state_ref", "slot": slot},
            },
        },
    }
    proposal = {
        "hypothesis_id": source_id,
        "discovery_direction": direction,
        "proposed_family": "bounded transition hypothesis",
        "research_rationale": "A simple count baseline is being tested against a chronological null.",
        "known_risks": ["Multiple testing and nonstationarity."],
        "formal_execution_spec": spec,
    }
    return (
        "Complete narrative report for " + direction + " direction.\n\n"
        "<HYPOTHESIS_PROPOSALS_JSON>"
        + json.dumps({"schema_version": 4, "proposal": proposal})
        + "</HYPOTHESIS_PROPOSALS_JSON>"
        + memory.LESSONS_START
        + json.dumps({
            "schema_version": 1,
            "observations": ["The fixed definition is reproducible."],
            "failed_approaches": ["A moving threshold was not reproducible."],
            "next_tests": ["Compare the candidate against a null baseline."],
        })
        + memory.LESSONS_END
    )

def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")



def make_archive_and_plan(root, used_validation_dates=None):
    from general_sealed_evaluation import load_archive, public_plan, split_archive

    start = date(2026, 9, 1)
    rows = []
    for index in range(60):
        draw_day = (start + timedelta(days=index)).isoformat()
        base = (index * 7) % 60 + 1
        numbers = sorted({((base + offset * 11 - 1) % 60) + 1 for offset in range(6)})
        rows.append({"date": draw_day, "numbers": numbers})
    target_base = (60 * 7) % 60 + 1
    rows.append({
        "date": (start + timedelta(days=60)).isoformat(),
        "numbers": sorted({((target_base + offset * 11 - 1) % 60) + 1 for offset in range(6)}),
    })
    archive_path = Path(root) / "archive.json"
    write_json(archive_path, {"draws": rows})
    archive = load_archive(archive_path)
    partition = split_archive(
        rows,
        archive_sha256=archive["archive_sha256"],
        used_validation_dates=set(used_validation_dates or set()),
    )
    return archive_path, archive, partition, public_plan(partition)


class SealedPlanBindingTests(unittest.TestCase):
    def test_plan_must_match_exact_archive_target_and_derived_partition(self):
        with tempfile.TemporaryDirectory() as directory:
            archive_path, archive, partition, plan = make_archive_and_plan(directory)
            ledger = {"entries": []}
            memory._validate_sealed_plan_binding(plan, archive, ledger, None)

            changed_target = copy.deepcopy(plan)
            changed_target["target_date"] = "2026-10-30"
            with self.assertRaisesRegex(memory.ResearchMemoryError, "archive/target isolation"):
                memory._validate_sealed_plan_binding(changed_target, archive, ledger, None)

            changed_hash = copy.deepcopy(plan)
            changed_hash["archive_sha256"] = "f" * 64
            with self.assertRaisesRegex(memory.ResearchMemoryError, "archive/target isolation"):
                memory._validate_sealed_plan_binding(changed_hash, archive, ledger, None)

            changed_window = copy.deepcopy(plan)
            changed_window["regimes"]["R60"]["validation_end_date"] = (
                changed_window["regimes"]["R60"]["validation_start_date"]
            )
            with self.assertRaisesRegex(memory.ResearchMemoryError, "archive-derived chronological partition"):
                memory._validate_sealed_plan_binding(changed_window, archive, ledger, None)

    def test_claimed_plan_uses_immutable_prior_consumption_snapshot(self):
        from general_sealed_evaluation import public_plan, split_archive

        with tempfile.TemporaryDirectory() as directory:
            archive_path, archive, _unused_partition, _unused_plan = make_archive_and_plan(directory)
            rows = archive["rows"]
            prior_date = rows[0]["date"]
            prior_dates = {prior_date}
            partition = split_archive(
                rows,
                archive_sha256=archive["archive_sha256"],
                used_validation_dates=prior_dates,
            )
            plan = public_plan(partition)
            current = partition["regimes"]["R60"]
            claim_id = "c" * 64
            ledger = {
                "entries": [{
                    "claim_id": claim_id,
                    "state": "EVALUATED",
                    "target_date": archive["last_date"],
                    "archive_sha256": archive["archive_sha256"],
                    "previously_consumed_validation_dates": [prior_date],
                    "validation_dates": [row["date"] for row in current["validation_rows"]],
                    "reverse_validation_dates": [row["date"] for row in current["reverse_validation_rows"]],
                }]
            }
            claim = {
                "claim_created": True,
                "claim_id": claim_id,
                "target_date": archive["last_date"],
                "archive_sha256": archive["archive_sha256"],
            }
            memory._validate_sealed_plan_binding(plan, archive, ledger, claim)

            reused_claim = {
                "claim_created": False,
                "claim_reused": True,
                "claim_id": claim_id,
                "target_date": archive["last_date"],
                "archive_sha256": archive["archive_sha256"],
            }
            from general_sealed_evaluation import get_used_validation_dates
            reused_partition = split_archive(
                rows,
                archive_sha256=archive["archive_sha256"],
                used_validation_dates=get_used_validation_dates(ledger),
            )
            reused_plan = public_plan(reused_partition)
            memory._validate_sealed_plan_binding(reused_plan, archive, ledger, reused_claim)

            ledger["entries"][0]["state"] = "CLAIMED"
            with self.assertRaisesRegex(memory.ResearchMemoryError, "exact EVALUATED"):
                memory._validate_sealed_plan_binding(reused_plan, archive, ledger, reused_claim)
            ledger["entries"][0]["state"] = "EVALUATED"
            ledger["entries"][0]["previously_consumed_validation_dates"] = []
            with self.assertRaisesRegex(memory.ResearchMemoryError, "archive-derived chronological partition"):
                memory._validate_sealed_plan_binding(plan, archive, ledger, claim)


class ResearchMemoryPersistenceTests(unittest.TestCase):
    def test_append_only_writer_validates_only_new_entries_and_preserves_chronology(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "memory.json"
            first = sample_entry("forward", 1, "2026-11-03")
            second = sample_entry("forward", 2, "2026-11-05")
            payload = memory.empty_memory()
            payload["entries"] = [first, second]
            write_json(path, payload)

            # Regression for the production state: two existing dates, then a
            # new recovery event for the same latest target date.
            appended = copy.deepcopy(payload)
            appended["entries"].append(sample_entry("forward", 3, "2026-11-05"))
            memory._write_memory(appended, path)
            saved = memory.load_memory(path)
            self.assertEqual(
                [item["target_date"] for item in saved["entries"]],
                ["2026-11-03", "2026-11-05", "2026-11-05"],
            )
            self.assertEqual(saved["entries"][:2], payload["entries"])

            # Existing history remains immutable even when a caller recomputes
            # a modified entry hash.
            tampered = copy.deepcopy(saved)
            tampered["entries"][0]["learning_notes"]["observations"] = ["Old record changed."]
            tampered["entries"][0]["content_sha256"] = _hash_entry(tampered["entries"][0])
            tampered["entries"].append(sample_entry("forward", 4, "2026-11-06"))
            with self.assertRaisesRegex(memory.ResearchMemoryError, "not append-only"):
                memory._write_memory(tampered, path)

            # The suffix check must still reject a target date that moves
            # backwards relative to the final persisted target.
            backdated = copy.deepcopy(saved)
            backdated["entries"].append(sample_entry("reverse", 4, "2026-11-04"))
            with self.assertRaisesRegex(memory.ResearchMemoryError, "chronology backwards"):
                memory._write_memory(backdated, path)

    def test_record_cycle_persists_only_directional_hypotheses_and_evaluation_feedback(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive_path, archive, partition, sealed_plan = make_archive_and_plan(root)
            target = archive["last_date"]
            archive_hash = archive["archive_sha256"]
            r60 = partition["regimes"]["R60"]
            forward_validation_dates = [row["date"] for row in r60["validation_rows"]]
            reverse_validation_dates = [row["date"] for row in r60["reverse_validation_rows"]]
            consumed_date = forward_validation_dates[0]
            reserved_date = forward_validation_dates[1]
            ledger_path = root / "ledger.json"
            claim_id = "d" * 64
            write_json(ledger_path, {
                "schema_version": 1,
                "purpose": "append-only test ledger",
                "entries": [{
                    "claim_id": claim_id,
                    "state": "EVALUATED",
                    "target_date": target,
                    "archive_sha256": archive_hash,
                    "previously_consumed_validation_dates": [],
                    "validation_dates": forward_validation_dates,
                    "reverse_validation_dates": reverse_validation_dates,
                }],
            })
            write_json(root / "run-status.json", {
                "schema_version": 1,
                "status": "RESEARCH_COMPLETE",
                "stage": "research_complete",
                "target_date": target,
                "archive_sha256": archive_hash,
                "failed_direction": None,
                "error_type": None,
                "target_numbers_stored": False,
                "archive_rows_stored": False,
            })
            (root / "forward.md").write_text(directional_report("forward"), encoding="utf-8")
            (root / "reverse.md").write_text(directional_report("reverse"), encoding="utf-8")
            write_json(root / "sealed-plan.json", sealed_plan)
            write_json(root / "claim.json", {"claim_created": True, "claim_id": claim_id})

            forward_spec = json.loads(
                directional_report("forward").split("<HYPOTHESIS_PROPOSALS_JSON>")[1]
                .split("</HYPOTHESIS_PROPOSALS_JSON>")[0]
            )["proposal"]["formal_execution_spec"]
            reverse_spec = json.loads(
                directional_report("reverse").split("<HYPOTHESIS_PROPOSALS_JSON>")[1]
                .split("</HYPOTHESIS_PROPOSALS_JSON>")[0]
            )["proposal"]["formal_execution_spec"]
            forward_spec_hash = hashlib.sha256(
                json.dumps(forward_spec, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
            ).hexdigest()
            reverse_spec_hash = hashlib.sha256(
                json.dumps(reverse_spec, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
            ).hexdigest()
            evaluation = {
                "status": "EVALUATED_EXPLORATORY_FIXED_SPEC",
                "claim_id": claim_id,
                "archive_sha256": archive_hash,
                "target_date": target,
                "current_isolated_target_included": False,
                "current_target_numbers_exposed": False,
                "target_or_future_rows_used": False,
                "per_draw_target_numbers_reported": False,
                "candidate_rankings_reported": False,
                "candidate_selection": {
                    "forward_hypothesis_id": "HYP-001",
                    "forward_spec_sha256": forward_spec_hash,
                    "reverse_hypothesis_id": "HYP-501",
                    "reverse_spec_sha256": reverse_spec_hash,
                    "selection_used_validation_scores": False,
                },
                "forward_walk_forward": {
                    "mean_hits_out_of_6": 0.71,
                    "standard_error_of_mean_hits": 0.08,
                    "uniform_random_expected_hits_out_of_6": 0.6,
                    "validation_draw_count": 10,
                    "hit_distribution": {"0_hits": 1, "1_hit": 3, "2_hits": 4, "3_or_more_hits": 2},
                    "per_draw": [{"test_date": consumed_date, "hit_count": 1}],
                },
                "time_ordered_cross_validation": {
                    "folds": 5,
                    "validation_draw_count": 10,
                    "mean_hits_out_of_6": 0.70,
                    "uniform_random_expected_hits_out_of_6": 0.6,
                },
                "reverse_discovered_candidate_holdout": {
                    "test_draw_count": 10,
                    "mean_hits_out_of_6": 0.62,
                    "uniform_random_expected_hits_out_of_6": 0.6,
                    "retrospective_only": True,
                },
                "reverse_time_ordered_cross_validation": {
                    "folds": 5,
                    "validation_draw_count": 10,
                    "mean_hits_out_of_6": 0.61,
                    "uniform_random_expected_hits_out_of_6": 0.6,
                    "predictive_evidence": False,
                },
            }
            write_json(root / "evaluation.json", evaluation)

            memory_path = root / "general_research_memory.json"
            result = memory.record_cycle(
                memory_path=memory_path,
                archive_path=archive_path,
                ledger_path=ledger_path,
                run_status_path=root / "run-status.json",
                forward_report_path=root / "forward.md",
                reverse_report_path=root / "reverse.md",
                sealed_plan_path=root / "sealed-plan.json",
                claim_path=root / "claim.json",
                evaluation_path=root / "evaluation.json",
                run_id="123456789",
                run_attempt="1",
            )
            saved = memory.load_memory(memory_path)
            serialized = json.dumps(saved, ensure_ascii=False)
            forward_context = memory.direction_context("forward", "2026-11-04", memory_path=memory_path)
            reverse_context = memory.direction_context("reverse", "2026-11-04", memory_path=memory_path)

            self.assertEqual(result["entries_added"], 2)
            self.assertEqual([item["status"] for item in saved["entries"]], ["EVALUATED", "EVALUATED"])
            self.assertEqual(saved["entries"][0]["proposals"][0]["hypothesis_id"], "HYP-001")
            self.assertEqual(saved["entries"][1]["proposals"][0]["hypothesis_id"], "HYP-501")
            self.assertTrue(saved["entries"][0]["evaluation_feedback"]["holdout_consumed"])
            self.assertEqual(
                {item["evaluation_feedback"]["claim_id"] for item in saved["entries"]},
                {claim_id},
            )
            self.assertEqual(
                {item["evaluation_feedback"]["status"] for item in saved["entries"]},
                {"EVALUATED_EXPLORATORY_FIXED_SPEC"},
            )
            self.assertEqual(
                {item["direction"] for item in saved["entries"]},
                {"forward", "reverse"},
            )
            invalid_feedback_entry = copy.deepcopy(saved["entries"][0])
            invalid_feedback_entry["evaluation_feedback"]["holdout_consumed"] = False
            invalid_feedback_entry["content_sha256"] = _hash_entry(invalid_feedback_entry)
            with self.assertRaisesRegex(memory.ResearchMemoryError, "permanently consumed"):
                memory._validate_entry(invalid_feedback_entry, 1)
            self.assertFalse(saved["entries"][0]["evaluation_feedback"]["retrospective_only"])
            self.assertTrue(saved["entries"][1]["evaluation_feedback"]["holdout_consumed"])
            self.assertTrue(saved["entries"][1]["evaluation_feedback"]["retrospective_only"])
            self.assertNotIn('"per_draw":', serialized)
            self.assertFalse(saved["entries"][0]["evaluation_feedback"]["per_draw_results_stored"])
            self.assertNotIn("validation_dates", serialized)
            self.assertNotIn("reverse_validation_dates", serialized)
            self.assertNotIn("numbers", saved["entries"][0])
            self.assertEqual(len(forward_context), 1)
            self.assertEqual(len(reverse_context), 1)
            self.assertEqual(forward_context[0]["direction"], "forward")
            self.assertEqual(reverse_context[0]["direction"], "reverse")
            self.assertIn("Complete narrative report for forward direction.", forward_context[0]["research_report_content"])
            self.assertNotIn("Complete narrative report for reverse direction.", forward_context[0]["research_report_content"])
            self.assertIn("Complete narrative report for reverse direction.", reverse_context[0]["research_report_content"])
            self.assertNotIn("Complete narrative report for forward direction.", reverse_context[0]["research_report_content"])
            self.assertTrue(forward_context[0]["research_report_content_is_unverified"])
            self.assertTrue(reverse_context[0]["research_report_content_is_unverified"])
            self.assertEqual(saved["entries"][0]["research_report_content_status"], "STORED")

            # A reused EVALUATED claim must not be mislabeled as no-candidate
            # or append a second copy of its existing formula feedback.
            write_json(root / "claim.json", {
                "claim_created": False,
                "claim_reused": True,
                "claim_id": claim_id,
                "target_date": target,
                "archive_sha256": archive_hash,
            })
            reused_result = memory.record_cycle(
                memory_path=memory_path,
                archive_path=archive_path,
                ledger_path=ledger_path,
                run_status_path=root / "run-status.json",
                forward_report_path=root / "forward.md",
                reverse_report_path=root / "reverse.md",
                sealed_plan_path=root / "sealed-plan.json",
                claim_path=root / "claim.json",
                evaluation_path=root / "evaluation.json",
                run_id="123456789",
                run_attempt="2",
            )
            self.assertEqual(reused_result["status"], "REUSED_EVALUATED_CLAIM_ALREADY_RECORDED")
            self.assertEqual(reused_result["entries_added"], 0)
            self.assertEqual(len(memory.load_memory(memory_path)["entries"]), 2)

            # The following assertion uses an independent empty memory sink
            # to test the original claim-publication path, not a reused retry.
            write_json(root / "claim.json", {
                "claim_created": True,
                "claim_id": claim_id,
            })

            # The memory writer cross-checks report prose against every sealed
            # validation date already consumed in the authoritative ledger.
            (root / "forward.md").write_text(
                directional_report("forward") + "\\nConsumed validation date: " + consumed_date + ".",
                encoding="utf-8",
            )
            withheld_path = root / "withheld-report-memory.json"
            withheld_result = memory.record_cycle(
                memory_path=withheld_path,
                archive_path=archive_path,
                ledger_path=ledger_path,
                run_status_path=root / "run-status.json",
                forward_report_path=root / "forward.md",
                reverse_report_path=root / "reverse.md",
                sealed_plan_path=root / "sealed-plan.json",
                claim_path=root / "claim.json",
                evaluation_path=root / "evaluation.json",
                run_id="123456791",
                run_attempt="1",
            )
            withheld = memory.load_memory(withheld_path)
            self.assertEqual(withheld_result["entries_added"], 2)
            self.assertEqual(
                withheld["entries"][0]["research_report_content_status"],
                "OMITTED_SENSITIVE_CONTENT",
            )
            self.assertIsNone(withheld["entries"][0]["research_report_content"])
            self.assertEqual(
                withheld["entries"][1]["research_report_content_status"],
                "STORED",
            )
            self.assertNotIn(consumed_date, json.dumps(withheld, ensure_ascii=False))

            # A validation-window date is reserved before it appears in the
            # append-only ledger, so an echoed date from that window is still
            # omitted from the directional narrative.
            (root / "forward.md").write_text(
                directional_report("forward") + "\\nReserved validation date: " + reserved_date + ".",
                encoding="utf-8",
            )
            reserved_path = root / "reserved-report-memory.json"
            reserved_result = memory.record_cycle(
                memory_path=reserved_path,
                archive_path=archive_path,
                ledger_path=ledger_path,
                run_status_path=root / "run-status.json",
                forward_report_path=root / "forward.md",
                reverse_report_path=root / "reverse.md",
                sealed_plan_path=root / "sealed-plan.json",
                claim_path=root / "claim.json",
                evaluation_path=root / "evaluation.json",
                run_id="123456792",
                run_attempt="1",
            )
            reserved_memory = memory.load_memory(reserved_path)
            self.assertEqual(reserved_result["entries_added"], 2)
            self.assertEqual(
                reserved_memory["entries"][0]["research_report_content_status"],
                "OMITTED_SENSITIVE_CONTENT",
            )
            self.assertIsNone(reserved_memory["entries"][0]["research_report_content"])
            self.assertNotIn(reserved_date, json.dumps(reserved_memory, ensure_ascii=False))
            (root / "forward.md").write_text(directional_report("forward"), encoding="utf-8")

            # A local evaluation report is not trusted while the append-only
            # ledger still says the claim is only CLAIMED.
            claimed_ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
            claimed_ledger["entries"][0]["state"] = "CLAIMED"
            write_json(ledger_path, claimed_ledger)
            claimed_memory_path = root / "claimed-memory.json"
            claimed_result = memory.record_cycle(
                memory_path=claimed_memory_path,
                archive_path=archive_path,
                ledger_path=ledger_path,
                run_status_path=root / "run-status.json",
                forward_report_path=root / "forward.md",
                reverse_report_path=root / "reverse.md",
                sealed_plan_path=root / "sealed-plan.json",
                claim_path=root / "claim.json",
                evaluation_path=root / "evaluation.json",
                run_id="123456790",
                run_attempt="1",
            )
            claimed_memory = memory.load_memory(claimed_memory_path)
            self.assertEqual(claimed_result["entries_added"], 2)
            self.assertTrue(all(item["status"] == "CLAIMED_EVALUATION_FAILED" for item in claimed_memory["entries"]))
            self.assertTrue(all(item["evaluation_feedback"] is None for item in claimed_memory["entries"]))
            self.assertTrue(all(item["failure"]["failure_metadata_only"] for item in claimed_memory["entries"]))

            with self.assertRaisesRegex(memory.ResearchMemoryError, "already exists"):
                memory.record_cycle(
                    memory_path=memory_path,
                    archive_path=archive_path,
                    ledger_path=ledger_path,
                    run_status_path=root / "run-status.json",
                    forward_report_path=root / "forward.md",
                    reverse_report_path=root / "reverse.md",
                    sealed_plan_path=root / "sealed-plan.json",
                    claim_path=root / "claim.json",
                    evaluation_path=root / "evaluation.json",
                    run_id="123456789",
                    run_attempt="1",
                )


class ResearchMemoryWorkflowWiringTests(unittest.TestCase):
    def test_manual_research_workflow_persists_runtime_objects_to_state_store(self):
        workflow = Path(".github/workflows/open-research.yml").read_text(encoding="utf-8")
        self.assertIn("python3 general_research_memory.py record-cycle", workflow)
        self.assertIn("objects: archive", workflow)
        self.assertIn("objects: evaluation_ledger", workflow)
        self.assertIn("objects: research_memory", workflow)
        self.assertIn("general_evaluation_snapshots/", workflow)
        self.assertIn(
            "python3 general_writer_auth.py git-push --role main --remote origin --ref HEAD:main",
            workflow,
        )
        self.assertIn("GENERAL_MAIN_WRITER_TOKEN:", workflow)
        self.assertNotIn("git push origin HEAD:main", workflow)
        self.assertNotIn("git rebase origin/main", workflow)
        self.assertNotIn("git add general_evaluation_ledger.json", workflow)
        self.assertNotIn("git add general_research_memory.json", workflow)
        self.assertIn("general_research_memory_test.py", workflow)
        self.assertIn("general_formula_forward_tracker.py process", workflow)
        self.assertIn("--report general_formula_forward_tracking_report.json", workflow)
        self.assertIn("--kind forward-tracking", workflow)
        self.assertIn("general_formula_forward_tracking_report.json", workflow)
        tracker_step = workflow.index("- name: Evaluate prior GENERAL formulas on later draws")
        publish_step = workflow.index("- name: Publish sanitized GENERAL research memory")
        self.assertLess(tracker_step, publish_step)
        publish_end = workflow.index("- name: Send prospective forward formula tracking results to Telegram")
        self.assertIn("steps.research_memory.outcome == 'success'", workflow[tracker_step:publish_step])
        self.assertIn("steps.forward_formula_tracking.outcome == 'success'", workflow[publish_step:publish_end])
        self.assertIn("--report general_formula_forward_tracking_report.json", workflow[tracker_step:publish_step])
        telegram_step = workflow.index("- name: Send prospective forward formula tracking results to Telegram")
        self.assertLess(publish_step, telegram_step)
        self.assertIn("--kind forward-tracking", workflow[telegram_step:])

    def test_autonomous_workflow_persists_memory_before_atomic_terminal_fifo_outcome(self):
        workflow = Path(".github/workflows/general-autonomous-research.yml").read_text(encoding="utf-8")
        self.assertIn("python3 general_research_memory.py record-cycle", workflow)
        self.assertIn("objects: archive", workflow)
        self.assertIn("objects: evaluation_ledger", workflow)
        self.assertIn("'autonomous_research_state research_memory evaluation_ledger'", workflow)
        self.assertIn("'autonomous_research_state evaluation_ledger'", workflow)
        self.assertIn("general_formula_forward_tracker.py process", workflow)
        self.assertIn("--report general_formula_forward_tracking_report.json", workflow)
        self.assertIn("--kind forward-tracking", workflow)
        self.assertIn("- name: Send safe forward formula tracking results to Telegram", workflow)
        self.assertIn("general_formula_forward_tracking_report.json", workflow)
        self.assertIn("general_evaluation_snapshots/", workflow)
        self.assertNotIn("git rebase origin/main", workflow)
        self.assertIn("steps.attempt_reservation.outputs.attempt_id != ''", workflow)
        self.assertIn("--report general_formula_forward_tracking_report.json", workflow)
        self.assertIn("--kind forward-tracking", workflow)

        memory_step = workflow.index("- name: Append sanitized GENERAL research memory")
        tracker_step = workflow.index("- name: Evaluate prior GENERAL formulas on later chronological draws")
        persist_tracking_without_attempt = workflow.index("- name: Persist forward formula tracking when no research attempt was reserved")
        success_step = workflow.index("- name: Record successful evaluation outcome")
        no_candidate_step = workflow.index("- name: Record no-candidate outcome without scoring the archive")
        failure_step = workflow.index("- name: Record failed claimed cycle")
        persist_step = workflow.index("- name: Persist final scheduler state and sanitized research memory")
        self.assertLess(memory_step, tracker_step)
        self.assertLess(tracker_step, success_step)
        self.assertLess(tracker_step, no_candidate_step)
        self.assertLess(persist_tracking_without_attempt, success_step)
        self.assertLess(memory_step, failure_step)
        self.assertLess(success_step, persist_step)
        self.assertLess(no_candidate_step, persist_step)
        self.assertLess(failure_step, persist_step)

        self.assertIn("id: research_memory", workflow[memory_step:tracker_step])
        self.assertIn("steps.research_memory.outcome == 'success'", workflow[tracker_step:success_step])
        self.assertIn("steps.forward_formula_tracking.outcome == 'success'", workflow[success_step:no_candidate_step])
        self.assertIn("steps.forward_formula_tracking.outcome == 'success'", workflow[no_candidate_step:failure_step])
        failed_block = workflow[failure_step:persist_step]
        self.assertIn("steps.research_memory.outcome == 'failure'", failed_block)
        self.assertIn("steps.forward_formula_tracking.outcome == 'failure'", failed_block)
        self.assertIn("steps.finish_evaluation.outcome == 'failure'", failed_block)
        self.assertIn("steps.finish_no_candidate.outcome == 'failure'", failed_block)
        self.assertIn("FINISH_EVALUATION_OUTCOME", failed_block)
        self.assertIn('reason_code="WORKFLOW_FAILED"', failed_block)
        self.assertIn('reason_code="PROVIDER_DELIVERY_UNCERTAIN"', failed_block)
        self.assertIn('reason_code="PROVIDER_HTTP_REJECTION_NO_RETRY"', failed_block)

        evaluation_telegram = workflow[workflow.index("- name: Send separate forward and reverse Telegram reports"):workflow.index("- name: Notify Telegram when no directional DSL candidate was eligible")]
        no_candidate_telegram = workflow[workflow.index("- name: Notify Telegram when no directional DSL candidate was eligible"):workflow.index("- name: Notify Telegram after a failed claimed cycle")]
        failure_telegram = workflow[workflow.index("- name: Notify Telegram after a failed claimed cycle"):workflow.index("- name: Upload number-safe autonomous cycle artifacts")]
        persist_eval_step = workflow[workflow.index("- name: Persist evaluation completion in the state store"):workflow.index("- name: Append sanitized GENERAL research memory")]
        self.assertIn("if: ${{ steps.evaluation.outcome == 'success' }}", persist_eval_step)
        self.assertNotIn("steps.persist_final_state.outcome", persist_eval_step)
        self.assertIn("steps.persist_final_state.outcome == 'success'", evaluation_telegram)
        self.assertIn("steps.persist_final_state.outcome == 'success'", no_candidate_telegram)
        forward_tracking_telegram = workflow[workflow.index("- name: Send safe forward formula tracking results to Telegram"):workflow.index("- name: Upload forward formula tracking report when no research attempt was reserved")]
        self.assertIn("steps.forward_formula_tracking.outputs.forward_tracking_notification_recommended == 'true'", forward_tracking_telegram)
        self.assertIn("--kind forward-tracking", forward_tracking_telegram)
        self.assertIn("--non-blocking-delivery", forward_tracking_telegram)
        self.assertIn("steps.research_memory.outcome == 'failure'", failure_telegram)
        self.assertIn("steps.forward_formula_tracking.outcome == 'failure'", failure_telegram)
        self.assertIn("steps.persist_final_state.outcome == 'failure'", failure_telegram)


class AutonomousResearchMemoryIntegrationTests(unittest.TestCase):
    AUTONOMOUS_NOW = datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc)
    GITHUB_RUN_ID = "987654321"

    def _make_claimed_cycle(self, root):
        import general_sealed_evaluation as sealed
        import general_research_windows as research_windows

        start = date(2026, 8, 1)
        rows = []
        for index in range(90):
            draw_day = (start + timedelta(days=index)).isoformat()
            base = (index * 7) % 60 + 1
            numbers = sorted({
                ((base + offset * 11 - 1) % 60) + 1
                for offset in range(6)
            })
            rows.append({"date": draw_day, "numbers": numbers})

        target_base = (90 * 7) % 60 + 1
        rows.append({
            "date": (start + timedelta(days=90)).isoformat(),
            "numbers": sorted({
                ((target_base + offset * 11 - 1) % 60) + 1
                for offset in range(6)
            }),
        })

        archive_path = root / "archive.json"
        ledger_path = root / "ledger.json"
        lock_path = root / "global-lock.json"
        scheduler_state_path = root / "autonomous-state.json"
        sealed_plan_path = root / "sealed-plan.json"

        write_json(archive_path, {"draws": rows})
        write_json(ledger_path, {
            "schema_version": 1,
            "purpose": "synthetic autonomous memory integration test",
            "entries": [],
        })
        write_json(lock_path, initial_lock_state())

        state = autonomous.activate_state(
            autonomous.initial_state(),
            confirmation=autonomous.AUTO_CONFIRMATION_PHRASE,
            free_usage_verified=True,
            authorization_days=7,
            global_lock=initial_lock_state(),
            now=self.AUTONOMOUS_NOW,
        )
        captured_queue, _ = autonomous.target_queue.capture_new_targets(
            state["target_queue"],
            archive_path=archive_path,
            attempts=state["attempts"],
            events=state["events"],
            now=self.AUTONOMOUS_NOW,
        )
        state["target_queue"] = captured_queue
        autonomous.target_queue.materialize_front(captured_queue, archive_path)
        archive = sealed.load_archive(archive_path)

        prepared = autonomous.prepare_cycle(
            state,
            archive_path=archive_path,
            ledger_path=ledger_path,
            global_lock_path=lock_path,
            now=self.AUTONOMOUS_NOW,
        )
        self.assertTrue(prepared["eligible"], prepared)
        self.assertEqual(prepared["status"], "READY")
        self.assertIs(prepared["target_numbers_exposed"], False)
        self.assertNotIn("numbers", prepared)

        attempt = autonomous.claim_attempt(
            state,
            prepared,
            github_run_id=self.GITHUB_RUN_ID,
            now=self.AUTONOMOUS_NOW,
        )
        # New V4 discovery uses every pre-target row directly. This fixture
        # intentionally has no current-target sealed HOLDOUT claim or V3 package.
        prepared_plan = sealed.preflight(
            archive_path,
            ledger_path,
            partition_version=sealed.FULL_HISTORY_PARTITION_VERSION,
        )
        self.assertFalse(prepared_plan["evaluation_available"])
        self.assertEqual(
            prepared_plan["regimes"]["R60"]["discovery_count"],
            len(archive["rows"]) - 1,
        )
        sealed_plan = sealed.public_plan(prepared_plan)
        write_json(sealed_plan_path, sealed_plan)
        write_json(scheduler_state_path, state)

        return {
            "archive": archive,
            "archive_path": archive_path,
            "attempt": attempt,
            "ledger_path": ledger_path,
            "lock_path": lock_path,
            "memory_path": root / "general_research_memory.json",
            "run_status_path": root / "open_research_run_status.json",
            "forward_report_path": root / "open_research_forward_report.md",
            "reverse_report_path": root / "open_research_reverse_report.md",
            "scheduler_state_path": scheduler_state_path,
            "sealed_plan_path": sealed_plan_path,
        }

    def _finish_attempt(self, cycle, *, outcome, reason_code):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            exit_code = autonomous.main([
                "finish",
                "--state", str(cycle["scheduler_state_path"]),
                "--attempt-id", cycle["attempt"]["attempt_id"],
                "--outcome", outcome,
                "--reason-code", reason_code,
                "--ledger", str(cycle["ledger_path"]),
            ])
        self.assertEqual(exit_code, 0, stderr.getvalue() or stdout.getvalue())
        saved_state = autonomous.read_state(cycle["scheduler_state_path"])
        self.assertEqual(len(saved_state["events"]), 1)
        self.assertEqual(
            saved_state["events"][0]["attempt_id"],
            cycle["attempt"]["attempt_id"],
        )
        self.assertEqual(saved_state["events"][0]["outcome"], outcome)
        return saved_state

    def _record_memory_via_workflow_cli(self, cycle):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            exit_code = memory.main([
                "record-cycle",
                "--run-id", self.GITHUB_RUN_ID,
                "--run-attempt", "1",
                "--memory", str(cycle["memory_path"]),
                "--archive", str(cycle["archive_path"]),
                "--ledger", str(cycle["ledger_path"]),
                "--run-status", str(cycle["run_status_path"]),
                "--forward-report", str(cycle["forward_report_path"]),
                "--reverse-report", str(cycle["reverse_report_path"]),
                "--sealed-plan", str(cycle["sealed_plan_path"]),
                "--claim", str(cycle["memory_path"].parent / "claim.json"),
                "--evaluation", str(cycle["memory_path"].parent / "evaluation.json"),
            ])
        self.assertEqual(exit_code, 0, stderr.getvalue() or stdout.getvalue())
        return json.loads(stdout.getvalue())

    def test_completed_but_unevaluated_research_is_captured_without_consuming_target(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cycle = self._make_claimed_cycle(root)
            target = cycle["archive"]["last_date"]
            archive_sha = cycle["archive"]["archive_sha256"]

            write_json(cycle["run_status_path"], {
                "schema_version": 1,
                "status": "RESEARCH_COMPLETE",
                "stage": "research_complete",
                "target_date": target,
                "archive_sha256": archive_sha,
                "failed_direction": None,
                "error_type": None,
                "target_numbers_stored": False,
                "archive_rows_stored": False,
            })
            cycle["forward_report_path"].write_text(
                directional_report("forward"), encoding="utf-8"
            )
            cycle["reverse_report_path"].write_text(
                directional_report("reverse"), encoding="utf-8"
            )

            scheduler_state = self._finish_attempt(
                cycle,
                outcome="FAILED",
                reason_code="WORKFLOW_FAILED",
            )
            result = self._record_memory_via_workflow_cli(cycle)
            saved = memory.load_memory(cycle["memory_path"])

            self.assertEqual(result["status"], "APPENDED")
            self.assertEqual(result["entries_added"], 2)
            self.assertEqual(
                [item["direction"] for item in saved["entries"]],
                ["forward", "reverse"],
            )
            self.assertEqual(
                [item["status"] for item in saved["entries"]],
                ["HYPOTHESES_CAPTURED", "HYPOTHESES_CAPTURED"],
            )
            for item in saved["entries"]:
                self.assertEqual(item["target_date"], target)
                self.assertEqual(item["archive_sha256"], archive_sha)
                self.assertNotIn("numbers", item)
                self.assertIsNone(item["evaluation_feedback"])

            attempt = scheduler_state["attempts"][0]
            self.assertEqual(attempt["target_date"], target)
            self.assertEqual(attempt["archive_sha256"], archive_sha)
            self.assertEqual(scheduler_state["events"][0]["outcome"], "FAILED")

            forward_context = memory.direction_context(
                "forward", target, memory_path=cycle["memory_path"]
            )
            reverse_context = memory.direction_context(
                "reverse", target, memory_path=cycle["memory_path"]
            )
            self.assertEqual(len(forward_context), 1)
            self.assertEqual(len(reverse_context), 1)
            self.assertEqual(forward_context[0]["direction"], "forward")
            self.assertEqual(reverse_context[0]["direction"], "reverse")
            self.assertNotIn(
                "Complete narrative report for reverse direction.",
                forward_context[0]["research_report_content"],
            )
            self.assertNotIn(
                "Complete narrative report for forward direction.",
                reverse_context[0]["research_report_content"],
            )

            with self.assertRaisesRegex(
                memory.ResearchMemoryError, "already exists in memory"
            ):
                memory.record_cycle(
                    memory_path=cycle["memory_path"],
                    archive_path=cycle["archive_path"],
                    ledger_path=cycle["ledger_path"],
                    run_status_path=cycle["run_status_path"],
                    forward_report_path=cycle["forward_report_path"],
                    reverse_report_path=cycle["reverse_report_path"],
                    sealed_plan_path=cycle["sealed_plan_path"],
                    claim_path=root / "claim.json",
                    evaluation_path=root / "evaluation.json",
                    run_id=self.GITHUB_RUN_ID,
                    run_attempt="1",
                )
            self.assertEqual(len(memory.load_memory(cycle["memory_path"])["entries"]), 2)

    def test_failed_reverse_attempt_persists_forward_report_and_reverse_failure_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cycle = self._make_claimed_cycle(root)
            target = cycle["archive"]["last_date"]
            archive_sha = cycle["archive"]["archive_sha256"]

            write_json(cycle["run_status_path"], {
                "schema_version": 1,
                "status": "FAILED",
                "stage": "reverse_model_request",
                "target_date": target,
                "archive_sha256": archive_sha,
                "failed_direction": "reverse",
                "error_type": "TimeoutError",
                "target_numbers_stored": False,
                "archive_rows_stored": False,
            })
            cycle["forward_report_path"].write_text(
                directional_report("forward"), encoding="utf-8"
            )

            scheduler_state = self._finish_attempt(
                cycle,
                outcome="FAILED",
                reason_code="WORKFLOW_FAILED",
            )
            result = self._record_memory_via_workflow_cli(cycle)
            saved = memory.load_memory(cycle["memory_path"])

            self.assertEqual(result["status"], "APPENDED")
            self.assertEqual(result["entries_added"], 2)
            self.assertEqual(
                [item["direction"] for item in saved["entries"]],
                ["forward", "reverse"],
            )
            self.assertEqual(saved["entries"][0]["status"], "HYPOTHESES_CAPTURED")
            self.assertEqual(saved["entries"][1]["status"], "REQUEST_FAILED")
            self.assertIsNone(saved["entries"][1]["research_report_content"])
            self.assertEqual(
                saved["entries"][1]["failure"],
                {
                    "stage": "reverse_model_request",
                    "error_type": "TimeoutError",
                    "failure_metadata_only": True,
                },
            )
            self.assertEqual(scheduler_state["events"][0]["outcome"], "FAILED")
            self.assertEqual(
                scheduler_state["events"][0]["reason_code"], "WORKFLOW_FAILED"
            )
            self.assertEqual(
                len(memory.direction_context(
                    "forward", target, memory_path=cycle["memory_path"]
                )),
                1,
            )
            self.assertEqual(
                len(memory.direction_context(
                    "reverse", target, memory_path=cycle["memory_path"]
                )),
                1,
            )




    def test_schema_v3_memory_reads_as_schema_v5_without_mutating_the_file(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "research-memory.json"
            legacy = memory.empty_memory()
            legacy.pop("forward_formula_tracking")
            legacy.pop("target_independent_research")
            legacy["schema_version"] = 3
            original = json.dumps(legacy, ensure_ascii=False, indent=2) + "\n"
            path.write_text(original, encoding="utf-8")
            loaded = memory.load_memory(path)
            self.assertEqual(loaded["schema_version"], 5)
            self.assertEqual(loaded["forward_formula_tracking"]["entries"], [])
            self.assertEqual(loaded["target_independent_research"]["next_candidate_index"], 0)
            self.assertEqual(path.read_text(encoding="utf-8"), original)

    def test_forward_formula_tracking_updates_are_generation_store_append_only(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "research-memory.json"
            path.write_text(
                json.dumps(memory.empty_memory(), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            tracking = memory.empty_memory()["forward_formula_tracking"]
            tracking["activated_at_utc"] = "2026-12-04T10:00:00+00:00"
            tracking["activation_target_date"] = "2026-12-03"
            result = memory.update_forward_formula_tracking(tracking, path=path)
            self.assertEqual(result["status"], "APPENDED")
            saved = memory.load_memory(path)
            self.assertEqual(
                saved["forward_formula_tracking"]["activation_target_date"],
                "2026-12-03",
            )

            tampered = copy.deepcopy(saved["forward_formula_tracking"])
            tampered["activation_target_date"] = "2026-12-04"
            with self.assertRaisesRegex(
                memory.ResearchMemoryError, "append-only"
            ):
                memory.update_forward_formula_tracking(tampered, path=path)

    def test_schema_v2_memory_reads_as_schema_v5_without_mutating_the_file(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "research-memory.json"
            legacy = memory.empty_memory()
            legacy.pop("offline_research")
            legacy.pop("forward_formula_tracking")
            legacy.pop("target_independent_research")
            legacy["schema_version"] = 2
            original = json.dumps(legacy, ensure_ascii=False, indent=2) + "\n"
            path.write_text(original, encoding="utf-8")
            loaded = memory.load_memory(path)
            self.assertEqual(loaded["schema_version"], 5)
            self.assertEqual(loaded["offline_research"]["entries"], [])
            self.assertEqual(loaded["forward_formula_tracking"]["entries"], [])
            self.assertEqual(path.read_text(encoding="utf-8"), original)

    def test_schema_v4_memory_reads_as_schema_v5_without_mutating_the_file(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "research-memory.json"
            legacy = memory.empty_memory()
            legacy.pop("target_independent_research")
            legacy["schema_version"] = 4
            original = json.dumps(legacy, ensure_ascii=False, indent=2) + "\n"
            path.write_text(original, encoding="utf-8")
            loaded = memory.load_memory(path)
            self.assertEqual(loaded["schema_version"], 5)
            self.assertEqual(loaded["target_independent_research"]["next_candidate_index"], 0)
            self.assertEqual(path.read_text(encoding="utf-8"), original)

    def test_combined_research_memory_rejects_duplicate_root_keys(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "research-memory.json"
            path.write_text(
                '{"schema_version":2,"schema_version":2,"project":"GENERAL Super Loto",'
                '"research_epoch":"general-open-research-memory-v2","purpose":"x","entries":[]}',
                encoding="utf-8",
            )
            with self.assertRaises(memory.ResearchMemoryError):
                memory.load_memory(path)



if __name__ == "__main__":
    unittest.main(verbosity=2)
