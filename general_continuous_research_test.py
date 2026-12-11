import copy
import json
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import general_continuous_research as continuous
import general_nvidia_guard as nvidia


NOW = datetime(2026, 11, 23, 16, 30, tzinfo=timezone.utc)

def write_test_archive(path, count=46):
    start = date(2020, 8, 2)
    rows = []
    for index in range(count):
        numbers = sorted((((index * 7 + offset * 11) % 60) + 1) for offset in range(6))
        rows.append({
            "date": (start + timedelta(days=3 * index)).isoformat(),
            "numbers": numbers,
        })
    path.write_text(json.dumps(rows), encoding="utf-8")



def rate_state_with(*, forward=0, reverse=0, retry=0, total_other=0, minute=0):
    state = nvidia.initial_rate_limit_state()
    categories = (
        ["forward_discovery"] * forward
        + ["reverse_diagnostic"] * reverse
        + ["retry_reserve"] * retry
        + ["between_draws"] * total_other
    )
    stamp = (NOW - timedelta(seconds=5)).isoformat()
    for index, category in enumerate(categories):
        state["daily_requests"].append({
            "reserved_at_utc": stamp,
            "source": "synthetic-test",
            "category": category,
            "package_id": "test-package",
            "reservation_id": f"{index + 1:032x}",
        })
    for index in range(minute):
        state["requests"].append({
            "reserved_at_utc": stamp,
            "source": "synthetic-test",
        })
    return nvidia.validate_rate_limit_state(state)


class ContinuousSessionContextTests(unittest.TestCase):
    def setUp(self):
        self.context = continuous.build_session_context(
            event_name="schedule",
            action="",
            actor="scheduler",
            ref="refs/heads/main",
            run_id="45150000001",
            now=NOW,
        )

    def test_controller_has_no_session_or_iteration_ceiling(self):
        self.assertFalse(hasattr(continuous, "SESSION_WINDOW"))
        self.assertFalse(hasattr(continuous, "MAX_CONTINUOUS_ITERATIONS"))

    def test_schedule_creates_open_ended_session_identity(self):
        self.assertEqual(self.context["session_id"], "45150000001")
        self.assertEqual(self.context["started_at_utc"], "2026-11-23T16:30:00Z")
        self.assertEqual(self.context["iteration"], 1)

    def test_schedule_rejects_inherited_session_inputs(self):
        with self.assertRaises(continuous.ContinuousResearchError):
            continuous.build_session_context(
                event_name="schedule",
                action="",
                actor="scheduler",
                ref="refs/heads/main",
                run_id="45150000001",
                session_id="45150000001",
                now=NOW,
            )

    def test_non_default_branch_is_rejected(self):
        with self.assertRaises(continuous.ContinuousResearchError):
            continuous.build_session_context(
                event_name="schedule",
                action="",
                actor="scheduler",
                ref="refs/heads/feature",
                run_id="45150000001",
                now=NOW,
            )

    def test_successor_requires_bot_actor_and_same_session(self):
        args = {
            "event_name": "workflow_dispatch",
            "action": "continue",
            "actor": continuous.BOT_ACTOR,
            "ref": "refs/heads/main",
            "run_id": "45150000002",
            "session_id": self.context["session_id"],
            "started_at_utc": self.context["started_at_utc"],
            "iteration": "2",
            "parent_run_id": self.context["session_id"],
            "now": NOW + timedelta(minutes=3),
        }
        successor = continuous.build_session_context(**args)
        self.assertEqual(successor["iteration"], 2)
        self.assertEqual(successor["session_id"], self.context["session_id"])

        args["actor"] = "human-user"
        with self.assertRaises(continuous.ContinuousResearchError):
            continuous.build_session_context(**args)

    def test_successor_requires_a_distinct_parent_run_id(self):
        args = {
            "event_name": "workflow_dispatch",
            "action": "continue",
            "actor": continuous.BOT_ACTOR,
            "ref": "refs/heads/main",
            "run_id": "45150000002",
            "session_id": self.context["session_id"],
            "started_at_utc": self.context["started_at_utc"],
            "iteration": "2",
            "now": NOW + timedelta(minutes=3),
        }
        with self.assertRaises(continuous.ContinuousResearchError):
            continuous.build_session_context(**args)

        args["parent_run_id"] = "45150000002"
        with self.assertRaises(continuous.ContinuousResearchError):
            continuous.build_session_context(**args)

    def test_successor_rejects_wrong_action_and_same_run(self):
        args = {
            "event_name": "workflow_dispatch",
            "action": "continue",
            "actor": continuous.BOT_ACTOR,
            "ref": "refs/heads/main",
            "run_id": "45150000002",
            "session_id": self.context["session_id"],
            "started_at_utc": self.context["started_at_utc"],
            "iteration": "2",
            "parent_run_id": self.context["session_id"],
            "now": NOW + timedelta(days=3650),
        }
        for changes in (
            {"action": "pause"},
            {"run_id": self.context["session_id"]},
            {"iteration": "01"},
            {"ref": "refs/heads/feature"},
        ):
            trial = dict(args)
            trial.update(changes)
            with self.subTest(changes=changes):
                with self.assertRaises(continuous.ContinuousResearchError):
                    continuous.build_session_context(**trial)

    def test_successor_accepts_more_than_150_turns_after_many_years(self):
        successor = continuous.build_session_context(
            event_name="workflow_dispatch",
            action="continue",
            actor=continuous.BOT_ACTOR,
            ref="refs/heads/main",
            run_id="45150000002",
            session_id=self.context["session_id"],
            started_at_utc=self.context["started_at_utc"],
            iteration="151",
            parent_run_id=self.context["session_id"],
            now=NOW + timedelta(days=3650),
        )
        self.assertEqual(successor["iteration"], 151)
        self.assertEqual(successor["session_id"], self.context["session_id"])

    def test_plan_revalidates_scheduled_session_without_resetting_its_clock(self):
        checked = continuous.validate_current_session_context(
            event_name="schedule",
            action="",
            actor="scheduler",
            ref="refs/heads/main",
            run_id="45150000001",
            session_id=self.context["session_id"],
            started_at_utc=self.context["started_at_utc"],
            iteration="1",
            now=NOW + timedelta(minutes=1),
        )
        self.assertEqual(checked["started_at_utc"], self.context["started_at_utc"])

    def test_plan_requires_report_probe_and_eligibility(self):
        current = NOW + timedelta(minutes=2)
        no_report = continuous.build_continuation_plan(
            context=self.context,
            current_run_id="45150000001",
            report_delivered=False,
            research_attempt_made=True,
            probe_result=(True, "NEXT_CYCLE_ELIGIBLE"),
            now=current,
        )
        self.assertFalse(no_report["continue_enabled"])
        self.assertEqual(no_report["stop_reason"], "TELEGRAM_REPORT_NOT_CONFIRMED")

        no_work = continuous.build_continuation_plan(
            context=self.context,
            current_run_id="45150000001",
            report_delivered=True,
            research_attempt_made=True,
            probe_result=(False, "WAITING_FOR_FRESH_SEALED_WINDOWS"),
            now=current,
        )
        self.assertFalse(no_work["continue_enabled"])
        self.assertEqual(no_work["stop_reason"], "WAITING_FOR_FRESH_SEALED_WINDOWS")

        no_new_target = continuous.build_continuation_plan(
            context=self.context,
            current_run_id="45150000001",
            report_delivered=False,
            research_attempt_made=False,
            probe_result=(False, "WAITING_FOR_NEW_LATEST_DRAW"),
            now=current,
        )
        self.assertFalse(no_new_target["continue_enabled"])
        self.assertEqual(no_new_target["stop_reason"], "WAITING_FOR_NEW_LATEST_DRAW")

        ready = continuous.build_continuation_plan(
            context=self.context,
            current_run_id="45150000001",
            report_delivered=True,
            research_attempt_made=True,
            probe_result=(True, "NEXT_CYCLE_ELIGIBLE"),
            now=current,
        )
        self.assertTrue(ready["continue_enabled"])
        self.assertEqual(ready["next_iteration"], 2)
        self.assertFalse(ready["session_values_rendered"])

    def test_no_candidate_continues_when_scheduler_has_another_unseen_package(self):
        attempt_id = "a" * 64
        archive_sha = "b" * 64
        target_date = "2026-11-26"
        state = {
            "attempts": [{
                "attempt_id": attempt_id,
                "target_date": target_date,
                "archive_sha256": archive_sha,
            }],
            "events": [{
                "attempt_id": attempt_id,
                "outcome": "NO_ELIGIBLE_CANDIDATE",
                "reason_code": "NO_FROZEN_DIRECTIONAL_CANDIDATE",
            }],
            "target_queue": {"schema_version": 1},
        }
        active = {
            "target_date": target_date,
            "archive_sha256": archive_sha,
        }

        class ReadOnlyStore:
            def __init__(self, repository, token):
                self.repository = repository
                self.token = token

            def hydrate(self, destination):
                return None

        with (
            patch.object(continuous.state_writer, "GitHubStateStoreWriter", ReadOnlyStore),
            patch.object(continuous, "_target_independent_catalogue_available", return_value=False),
            patch.object(continuous.autonomous, "read_state", return_value=state),
            patch.object(
                continuous.autonomous, "authorization_status",
                return_value={"authorized": True},
            ),
            patch.object(
                continuous.nvidia, "read_remote_lock",
                return_value=({"locked": False}, "lock-sha"),
            ),
            patch.object(continuous.target_queue, "active_item", return_value=active),
            patch.object(continuous.target_queue, "materialize_front"),
            patch.object(
                continuous.autonomous, "prepare_cycle",
                return_value={
                    "eligible": True,
                    "status": "READY",
                    "pending_claim_resume_available": False,
                    "retryable": True,
                },
            ),
            patch.object(
                continuous.nvidia, "read_remote_rate_limit",
                return_value=({}, "rate-sha"),
            ),
            patch.object(
                continuous, "budget_has_next_turn_capacity",
                return_value=(True, "NEXT_CYCLE_ELIGIBLE"),
            ),
        ):
            result = continuous._read_only_next_cycle_probe(
                repository=continuous.REPOSITORY,
                token="offline-test-token",
            )

        self.assertEqual(result, (True, "NEXT_CYCLE_ELIGIBLE"))

    def test_v4_discovery_only_outcome_allows_target_independent_continuation(self):
        attempt_id = "c" * 64
        target_date = "2026-12-06"
        state = {
            "attempts": [{
                "attempt_id": attempt_id,
                "target_date": target_date,
                "archive_sha256": "d" * 64,
            }],
            "events": [{
                "attempt_id": attempt_id,
                "outcome": "RESEARCH_CAPTURED_UNEVALUATED",
                "reason_code": "NO_FRESH_SEALED_HOLDOUTS",
            }],
            "target_queue": {"schema_version": 2},
        }
        active = {
            "target_date": target_date,
            "archive_sha256": "d" * 64,
        }

        class ReadOnlyStore:
            def __init__(self, repository, token):
                self.repository = repository
                self.token = token

            def hydrate(self, destination):
                return None

        with (
            patch.object(continuous.state_writer, "GitHubStateStoreWriter", ReadOnlyStore),
            patch.object(continuous, "_target_independent_catalogue_available", return_value=True),
            patch.object(continuous.autonomous, "read_state", return_value=state),
            patch.object(
                continuous.autonomous, "authorization_status",
                return_value={"authorized": True},
            ),
            patch.object(
                continuous.nvidia, "read_remote_lock",
                return_value=({"locked": False}, "lock-sha"),
            ),
            patch.object(continuous.target_queue, "active_item", return_value=active),
            patch.object(continuous.target_queue, "materialize_front"),
            patch.object(
                continuous.autonomous, "prepare_cycle",
                return_value={"eligible": False, "status": "TARGET_ALREADY_COMPLETED"},
            ) as prepare,
            patch.object(continuous.nvidia, "read_remote_rate_limit") as read_rate,
        ):
            result = continuous._read_only_next_cycle_probe(
                repository=continuous.REPOSITORY,
                token="offline-test-token",
            )

        self.assertEqual(result, (True, "TARGET_INDEPENDENT_RESEARCH_AVAILABLE"))
        prepare.assert_called_once()
        read_rate.assert_not_called()

    def test_no_new_latest_draw_keeps_independent_research_continuation_available(self):
        state = {
            "attempts": [],
            "events": [],
            "target_queue": {"schema_version": 2},
        }

        class ReadOnlyStore:
            def __init__(self, repository, token):
                self.repository = repository
                self.token = token

            def hydrate(self, destination):
                return None

        with (
            patch.object(continuous.state_writer, "GitHubStateStoreWriter", ReadOnlyStore),
            patch.object(continuous, "_target_independent_catalogue_available", return_value=True),
            patch.object(continuous.autonomous, "read_state", return_value=state),
            patch.object(
                continuous.autonomous, "authorization_status",
                return_value={"authorized": True},
            ),
            patch.object(
                continuous.nvidia, "read_remote_lock",
                return_value=({"locked": False}, "lock-sha"),
            ),
            patch.object(continuous.target_queue, "active_item", return_value=None),
            patch.object(
                continuous.autonomous, "prepare_cycle",
                return_value={"eligible": False, "status": "WAITING_FOR_NEW_LATEST_DRAW"},
            ) as prepare,
            patch.object(continuous.nvidia, "read_remote_rate_limit") as read_rate,
        ):
            result = continuous._read_only_next_cycle_probe(
                repository=continuous.REPOSITORY,
                token="offline-test-token",
            )

        self.assertEqual(result, (True, "TARGET_INDEPENDENT_RESEARCH_AVAILABLE"))
        prepare.assert_called_once()
        read_rate.assert_not_called()

    def test_manual_recovery_failure_is_not_bypassed_by_offline_catalogue(self):
        attempt_id = "e" * 64
        target_date = "2026-12-06"
        state = {
            "attempts": [{
                "attempt_id": attempt_id,
                "target_date": target_date,
                "archive_sha256": "f" * 64,
            }],
            "events": [{
                "attempt_id": attempt_id,
                "outcome": "FAILED",
                "reason_code": "WORKFLOW_FAILED",
            }],
            "target_queue": {"schema_version": 2},
        }
        active = {"target_date": target_date, "archive_sha256": "f" * 64}

        class ReadOnlyStore:
            def __init__(self, repository, token):
                self.repository = repository
                self.token = token
            def hydrate(self, destination):
                return None

        with (
            patch.object(continuous.state_writer, "GitHubStateStoreWriter", ReadOnlyStore),
            patch.object(continuous, "_target_independent_catalogue_available", return_value=True),
            patch.object(continuous.autonomous, "read_state", return_value=state),
            patch.object(continuous.autonomous, "authorization_status", return_value={"authorized": True}),
            patch.object(continuous.nvidia, "read_remote_lock", return_value=({"locked": False}, "lock-sha")),
            patch.object(continuous.target_queue, "active_item", return_value=active),
            patch.object(continuous.target_queue, "materialize_front"),
            patch.object(
                continuous.autonomous, "prepare_cycle",
                return_value={"eligible": False, "status": "WORKFLOW_FAILED_MANUAL_RECOVERY_REQUIRED"},
            ),
            patch.object(continuous.nvidia, "read_remote_rate_limit") as read_rate,
        ):
            result = continuous._read_only_next_cycle_probe(
                repository=continuous.REPOSITORY, token="offline-test-token",
            )

        self.assertEqual(result, (False, "WORKFLOW_FAILED_MANUAL_RECOVERY_REQUIRED"))
        read_rate.assert_not_called()
    def test_session_does_not_expire_or_stop_at_150_iterations(self):
        long_running = dict(self.context, iteration=150)
        plan = continuous.build_continuation_plan(
            context=long_running,
            current_run_id="45150000001",
            report_delivered=True,
            research_attempt_made=True,
            probe_result=(True, "NEXT_CYCLE_ELIGIBLE"),
            now=NOW + timedelta(days=3650),
        )
        self.assertTrue(plan["continue_enabled"])
        self.assertEqual(plan["next_iteration"], 151)

    def test_dispatch_rejects_non_bot_before_network_access(self):
        with self.assertRaises(continuous.ContinuousResearchError):
            continuous._dispatch_workflow(
                repository=continuous.REPOSITORY,
                token="synthetic-token",
                actor="human-user",
                event_name="workflow_dispatch",
                action="continue",
                ref="refs/heads/main",
                session_id=self.context["session_id"],
                started_at_utc=self.context["started_at_utc"],
                next_iteration=2,
                parent_run_id=self.context["session_id"],
            )




    def test_workflow_continuation_is_bot_only_and_scoped(self):
        workflow_path = (
            Path(__file__).resolve().parent
            / ".github"
            / "workflows"
            / "general-autonomous-research.yml"
        )
        workflow = workflow_path.read_text(encoding="utf-8")
        self.assertIn("github.actor == 'github-actions[bot]'", workflow)
        self.assertIn("vars.GENERAL_SCOPED_WRITERS_VALIDATED == 'true'", workflow)
        self.assertIn("continuous_parent_run_id", workflow)
        self.assertIn("actions: write", workflow)
        self.assertIn("contents: read", workflow)
        self.assertIn("steps.attempt_reservation.outputs.attempt_id", workflow)
        self.assertIn("steps.telegram_success.outcome", workflow)
        self.assertIn("steps.telegram_no_candidate.outcome", workflow)
        self.assertIn("steps.telegram_failure.outcome", workflow)
        self.assertIn("steps.telegram_discovery_only.outcome", workflow)
        self.assertIn("DISCOVERY_ONLY_REPORT_OUTCOME", workflow)
        self.assertIn("needs.scheduled-cycle.result == 'success'", workflow)
        self.assertIn("needs.scheduled-cycle.outputs.continue_enabled == 'true'", workflow)
        self.assertNotIn("always() && needs.scheduled-cycle.outputs.continue_enabled", workflow)
        self.assertNotIn("GENERAL_SCOPED_WRITERS_VALIDATED: true", workflow)
        self.assertNotIn("continuous_deadline_at_utc", workflow)
        self.assertNotIn("--deadline-at-utc", workflow)

    def test_scheduled_owner_actor_can_dispatch_one_successor(self):
        class Response:
            status = 204

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, traceback):
                return False

        with patch.object(
            continuous.urllib.request,
            "urlopen",
            return_value=Response(),
        ) as send:
            continuous._dispatch_workflow(
                repository=continuous.REPOSITORY,
                token="synthetic-token",
                actor="xxlyusufi61-bot",
                event_name="schedule",
                action="",
                ref="refs/heads/main",
                session_id=self.context["session_id"],
                started_at_utc=self.context["started_at_utc"],
                next_iteration=151,
                parent_run_id="45150000001",
            )
        request = send.call_args.args[0]
        payload = __import__("json").loads(request.data.decode("utf-8"))
        self.assertEqual(payload["ref"], "main")
        self.assertEqual(payload["inputs"]["continuous_parent_run_id"], "45150000001")
        self.assertEqual(payload["inputs"]["continuous_iteration"], "151")

    def test_parent_run_verification_requires_exact_workflow_and_dispatch_job(self):
        parent = {
            "id": 45150000001,
            "workflow_id": continuous.AUTONOMOUS_WORKFLOW_ID,
            "path": ".github/workflows/" + continuous.WORKFLOW_FILE,
            "head_branch": "main",
            "event": "schedule",
            "status": "completed",
            "conclusion": "success",
            "repository": {"full_name": continuous.REPOSITORY},
        }
        jobs = {
            "jobs": [{
                "name": "continue-research",
                "status": "completed",
                "conclusion": "success",
                "steps": [{
                    "name": "Dispatch exactly one successor research turn",
                    "status": "completed",
                    "conclusion": "success",
                }],
            }]
        }
        with patch.object(
            continuous, "_github_get_json", side_effect=[parent, jobs]
        ) as get_json:
            continuous.verify_parent_dispatch(
                repository=continuous.REPOSITORY,
                token="synthetic-read-token",
                parent_run_id="45150000001",
                current_run_id="45150000002",
            )
        self.assertEqual(get_json.call_count, 2)

    def test_parent_run_verification_rejects_other_workflow_or_missing_dispatch_job(self):
        parent = {
            "id": 45150000001,
            "workflow_id": continuous.AUTONOMOUS_WORKFLOW_ID + 1,
            "path": ".github/workflows/" + continuous.WORKFLOW_FILE,
            "head_branch": "main",
            "event": "schedule",
            "status": "completed",
            "conclusion": "success",
            "repository": {"full_name": continuous.REPOSITORY},
        }
        with patch.object(continuous, "_github_get_json", return_value=parent):
            with self.assertRaises(continuous.ContinuousResearchError):
                continuous.verify_parent_dispatch(
                    repository=continuous.REPOSITORY,
                    token="synthetic-read-token",
                    parent_run_id="45150000001",
                    current_run_id="45150000002",
                )

        parent["workflow_id"] = continuous.AUTONOMOUS_WORKFLOW_ID
        jobs = {"jobs": [{
            "name": "scheduled-cycle",
            "status": "completed",
            "conclusion": "success",
            "steps": [],
        }]}
        with patch.object(
            continuous, "_github_get_json", side_effect=[parent, jobs]
        ):
            with self.assertRaises(continuous.ContinuousResearchError):
                continuous.verify_parent_dispatch(
                    repository=continuous.REPOSITORY,
                    token="synthetic-read-token",
                    parent_run_id="45150000001",
                    current_run_id="45150000002",
                )


class TargetIndependentContinuationTests(unittest.TestCase):
    def test_offline_catalogue_keeps_continuation_available_without_an_active_fifo_target(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "research-memory.json"
            path.write_text(
                json.dumps(continuous.research_memory.empty_memory()),
                encoding="utf-8",
            )
            archive = Path(temporary) / "archive.json"
            write_test_archive(archive)
            self.assertTrue(continuous._target_independent_catalogue_available(path, archive))

    def test_explicitly_unavailable_catalogue_does_not_authorize_an_offline_successor(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "research-memory.json"
            path.write_text(
                json.dumps(continuous.research_memory.empty_memory()),
                encoding="utf-8",
            )
            archive = Path(temporary) / "archive.json"
            write_test_archive(archive)
            with patch.object(
                continuous.target_independent_research,
                "catalogue_available",
                return_value=False,
            ):
                self.assertFalse(continuous._target_independent_catalogue_available(path, archive))

    def test_insufficient_pre_target_history_does_not_start_empty_successor_turns(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "research-memory.json"
            archive = Path(temporary) / "archive.json"
            path.write_text(json.dumps(continuous.research_memory.empty_memory()), encoding="utf-8")
            write_test_archive(archive, count=44)
            self.assertFalse(continuous._target_independent_catalogue_available(path, archive))
    def test_corrupt_target_independent_memory_fails_closed(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "research-memory.json"
            path.write_text('{"schema_version":5,"duplicate":1,"duplicate":2}', encoding="utf-8")
            archive = Path(temporary) / "archive.json"
            write_test_archive(archive)
            with self.assertRaises(continuous.ContinuousResearchError):
                continuous._target_independent_catalogue_available(path, archive)


class ContinuousBudgetPreflightTests(unittest.TestCase):
    def test_two_directional_slots_are_required(self):
        state = rate_state_with(forward=749, reverse=149)
        ready, reason = continuous.budget_has_next_turn_capacity(state, now=NOW)
        self.assertTrue(ready)
        self.assertEqual(reason, "BUDGET_AVAILABLE")

        blocked = rate_state_with(forward=750, reverse=149)
        ready, reason = continuous.budget_has_next_turn_capacity(blocked, now=NOW)
        self.assertFalse(ready)
        self.assertEqual(reason, "FORWARD_DISCOVERY_BUDGET_EXHAUSTED")

        blocked = rate_state_with(forward=749, reverse=150)
        ready, reason = continuous.budget_has_next_turn_capacity(blocked, now=NOW)
        self.assertFalse(ready)
        self.assertEqual(reason, "REVERSE_DIAGNOSTIC_BUDGET_EXHAUSTED")

    def test_retry_mode_requires_two_retry_reservations(self):
        state = rate_state_with(retry=148)
        ready, reason = continuous.budget_has_next_turn_capacity(
            state, retry_mode=True, now=NOW
        )
        self.assertTrue(ready)
        self.assertEqual(reason, "BUDGET_AVAILABLE")

        state = rate_state_with(retry=149)
        ready, reason = continuous.budget_has_next_turn_capacity(
            state, retry_mode=True, now=NOW
        )
        self.assertFalse(ready)
        self.assertEqual(reason, "RETRY_RESERVE_INSUFFICIENT_FOR_DIRECTIONAL_PAIR")

    def test_daily_and_hard_minute_limits_stop_preflight(self):
        state = rate_state_with(total_other=1499)
        ready, reason = continuous.budget_has_next_turn_capacity(state, now=NOW)
        self.assertFalse(ready)
        self.assertEqual(reason, "DAILY_BUDGET_INSUFFICIENT_FOR_DIRECTIONAL_PAIR")

        state = rate_state_with(minute=39)
        ready, reason = continuous.budget_has_next_turn_capacity(state, now=NOW)
        self.assertFalse(ready)
        self.assertEqual(reason, "HARD_RATE_LIMIT_INSUFFICIENT_FOR_DIRECTIONAL_PAIR")

        state = rate_state_with(minute=29)
        ready, reason = continuous.budget_has_next_turn_capacity(state, now=NOW)
        self.assertFalse(ready)
        self.assertEqual(reason, "NORMAL_RATE_LIMIT_INSUFFICIENT_FOR_DIRECTIONAL_PAIR")

        state = rate_state_with(minute=28)
        ready, reason = continuous.budget_has_next_turn_capacity(state, now=NOW)
        self.assertTrue(ready)
        self.assertEqual(reason, "BUDGET_AVAILABLE")

    def test_known_schema_v2_is_only_migrated_in_memory(self):
        state = rate_state_with()
        legacy = copy.deepcopy(state)
        legacy["schema_version"] = 2
        legacy["package_max_requests"] = 4
        legacy["daily_max_requests"] = nvidia.LEGACY_NVIDIA_V2_200_DAILY_BUDGET
        legacy["category_limits"] = dict(nvidia.LEGACY_NVIDIA_V2_200_CATEGORY_LIMITS)

        ready, reason = continuous.budget_has_next_turn_capacity(legacy, now=NOW)
        self.assertTrue(ready)
        self.assertEqual(reason, "BUDGET_AVAILABLE")
        self.assertEqual(legacy["schema_version"], 2)
        self.assertEqual(legacy["daily_max_requests"], 200)



class TargetIndependentWorkflowIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        workflow_path = Path(__file__).resolve().parent / ".github" / "workflows" / "general-autonomous-research.yml"
        cls.workflow = workflow_path.read_text(encoding="utf-8")

    @classmethod
    def step_block(cls, title):
        marker = "      - name: " + title + "\n"
        start = cls.workflow.index(marker)
        next_step = cls.workflow.find("\n      - name: ", start + len(marker))
        return cls.workflow[start:] if next_step < 0 else cls.workflow[start:next_step]

    def test_offline_lane_is_gated_by_provider_failure_global_lock_and_recovery_state(self):
        provider_gate = self.step_block(
            "Verify no NVIDIA request failed or had uncertain delivery before offline research"
        )
        pending_claim = self.step_block(
            "Detect pending sealed claim before any offline research"
        )
        guard = self.step_block(
            "Recheck global NVIDIA safety lock before target-independent offline research"
        )
        tracker = self.step_block(
            "Evaluate prior GENERAL formulas on later chronological draws and register this cycle's formula"
        )
        persist_tracker = self.step_block(
            "Persist forward formula tracking when no research attempt was reserved"
        )
        tracker_failure_notice = self.step_block(
            "Notify Telegram after forward formula tracking failure without a reserved research attempt"
        )
        runner = self.step_block("Run target-independent continuous symbolic exploration")

        self.assertIn("/tmp/general_nvidia_api_attempted_", provider_gate)
        self.assertIn("/tmp/general_nvidia_api_succeeded_", provider_gate)
        self.assertIn("provider_research_allowed=false", provider_gate)
        self.assertIn("needs.archive-refresh.result == 'success'", pending_claim)
        self.assertNotIn("steps.active_ready.outputs.active_available", pending_claim)
        self.assertIn("general_sealed_evaluation.py pending-claim-state", pending_claim)
        self.assertNotIn("--archive", pending_claim)
        self.assertIn("steps.status.outputs.authorized == 'true'", guard)
        self.assertIn("steps.status.outputs.lock_clear == 'true'", guard)
        self.assertIn("env.GENERAL_NVIDIA_GUARD_PASSED == '1'", guard)
        self.assertIn("steps.canonical_archive_snapshot.outcome == 'success'", tracker)
        self.assertIn("steps.target_independent_provider_gate.outputs.provider_research_allowed == 'true'", tracker)
        self.assertIn("steps.target_independent_guard.outcome == 'success'", tracker)
        self.assertIn("steps.pending_claim_check.outputs.pending_claim != 'true'", tracker)
        self.assertIn("steps.frozen_recovery.outcome != 'failure'", tracker)
        self.assertIn("steps.frozen_recovery.outputs.recovery_required != 'true'", tracker)
        self.assertIn("steps.offline_discovery.outcome != 'failure'", tracker)
        self.assertIn("steps.active_ready.outputs.active_available != 'true'", tracker)
        self.assertIn("steps.attempt_reservation.outputs.attempt_id == ''", tracker)
        self.assertNotIn("steps.active_ready.outputs.active_available == 'true' && steps.research_memory.outcome == 'success' }}", tracker)
        self.assertNotIn("steps.active_ready.outputs.active_available == 'true'", persist_tracker)
        self.assertIn("steps.forward_formula_tracking.outcome == 'failure'", tracker_failure_notice)
        self.assertIn("steps.attempt_reservation.outputs.attempt_id == ''", tracker_failure_notice)
        self.assertIn("steps.canonical_archive_snapshot.outcome == 'success'", runner)
        self.assertIn("steps.target_independent_provider_gate.outputs.provider_research_allowed == 'true'", runner)
        self.assertIn("steps.target_independent_guard.outcome == 'success'", runner)
        self.assertIn("steps.finish_failed.outcome == 'skipped'", runner)
        self.assertIn("steps.pending_claim_check.outcome == 'success'", runner)
        self.assertIn("steps.pending_claim_check.outputs.pending_claim != 'true'", runner)
        self.assertIn("steps.offline_discovery.outcome != 'failure'", runner)
        self.assertNotIn("NVIDIA_API_KEY", runner)
        self.assertNotIn("GENERAL_ALLOW_NVIDIA_CALL", runner)
        self.assertIn("general_target_independent_research.py run", runner)

    def test_independent_research_uses_latest_canonical_archive_not_pinned_fifo_snapshot(self):
        canonical = self.step_block(
            "Preserve the refreshed canonical archive for independent research and tracking"
        )
        materialize = self.step_block(
            "Materialize the pinned active-target snapshot for offline mathematical research"
        )
        tracker = self.step_block(
            "Evaluate prior GENERAL formulas on later chronological draws and register this cycle's formula"
        )
        symbolic = self.step_block(
            "Run target-independent continuous symbolic exploration"
        )

        self.assertIn('cp -- super_loto_archive.json "$RUNNER_TEMP/general-canonical-super-loto-archive.json"', canonical)
        self.assertIn('--archive "$RUNNER_TEMP/general-canonical-super-loto-archive.json"', tracker)
        self.assertIn("--source-archive super_loto_archive.json", tracker)
        self.assertIn('--archive "$RUNNER_TEMP/general-canonical-super-loto-archive.json"', symbolic)
        self.assertLess(
            self.workflow.index("      - name: Preserve the refreshed canonical archive for independent research and tracking"),
            self.workflow.index("      - name: Materialize the pinned active-target snapshot for offline mathematical research"),
        )
        self.assertLess(
            self.workflow.index("      - name: Materialize the pinned active-target snapshot for offline mathematical research"),
            self.workflow.index("      - name: Evaluate prior GENERAL formulas on later chronological draws and register this cycle's formula"),
        )
        self.assertLess(
            self.workflow.index("      - name: Evaluate prior GENERAL formulas on later chronological draws and register this cycle's formula"),
            self.workflow.index("      - name: Run target-independent continuous symbolic exploration"),
        )

    def test_continuation_preflight_blocks_any_pending_sealed_recovery(self):
        with (
            patch.object(
                continuous.research_memory,
                "load_memory",
                return_value={"target_independent_research": {}},
            ),
            patch(
                "general_sealed_evaluation.load_ledger",
                return_value={"entries": [{"state": "CLAIMED"}]},
            ),
            patch(
                "general_sealed_evaluation.ledger_has_pending_claim",
                return_value=True,
            ),
            patch.object(
                continuous.target_independent_research,
                "catalogue_available",
            ) as catalogue_available,
        ):
            result = continuous._target_independent_catalogue_available(
                "unused-memory.json",
                "unused-archive.json",
                "unused-ledger.json",
            )
        self.assertFalse(result)
        catalogue_available.assert_not_called()

    def test_symbolic_memory_is_persisted_before_telegram_and_before_continuation(self):
        runner = self.step_block("Run target-independent continuous symbolic exploration")
        persist = self.step_block("Persist target-independent research learning")
        telegram = self.step_block("Send target-independent formula and test summary to Telegram")
        failure_notice = self.step_block("Notify Telegram after target-independent research failure")
        continuation = self.step_block("Decide whether another research turn is safe")
        positions = [
            self.workflow.index("      - name: Detect pending sealed claim before any offline research"),
            self.workflow.index("      - name: Verify no NVIDIA request failed or had uncertain delivery before offline research"),
            self.workflow.index("      - name: Recheck global NVIDIA safety lock before target-independent offline research"),
            self.workflow.index("      - name: Evaluate prior GENERAL formulas on later chronological draws and register this cycle's formula"),
            self.workflow.index("      - name: Persist forward formula tracking when no research attempt was reserved"),
            self.workflow.index("      - name: Run target-independent continuous symbolic exploration"),
            self.workflow.index("      - name: Persist target-independent research learning"),
            self.workflow.index("      - name: Send target-independent formula and test summary to Telegram"),
            self.workflow.index("      - name: Decide whether another research turn is safe"),
        ]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("steps.target_independent_research.outcome == 'success'", persist)
        self.assertIn("steps.target_independent_research.outputs.target_independent_candidate_count != '0'", persist)
        self.assertIn("steps.persist_target_independent_memory.outcome == 'success'", telegram)
        self.assertIn("--kind target-independent", telegram)
        self.assertIn("always()", failure_notice)
        self.assertIn("steps.persist_target_independent_memory.outcome == 'failure'", failure_notice)
        self.assertIn("steps.telegram_target_independent.outcome == 'failure'", failure_notice)
        self.assertIn("TARGET_INDEPENDENT_RUN_OUTCOME", continuation)
        self.assertIn("TARGET_INDEPENDENT_REPORT_OUTCOME", continuation)
        self.assertIn('if [ "$TARGET_INDEPENDENT_REPORT_OUTCOME" != "success" ]; then', continuation)

if __name__ == "__main__":
    unittest.main(verbosity=2)
