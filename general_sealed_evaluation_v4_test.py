import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import general_research_memory
import general_sealed_evaluation as sealed
from general_sealed_evaluation_test import make_rows


def _write_archive(path: Path, rows):
    path.write_text(
        json.dumps({"draws": rows}, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )


def _write_memory(path: Path):
    path.write_text(
        json.dumps(general_research_memory.empty_memory(), ensure_ascii=False),
        encoding="utf-8",
    )


def _prior_v4_entry(rows, *, old_forward, old_reverse, discovery_start, discovery_end):
    return {
        "claim_id": "a" * 64,
        "partition_version": sealed.FULL_HISTORY_PARTITION_VERSION,
        "state": "EVALUATED",
        "target_date": rows[40]["date"],
        "archive_sha256": "b" * 64,
        "archive_record_count": len(rows),
        "previously_consumed_validation_dates": [],
        "validation_dates": [old_forward],
        "reverse_validation_dates": [old_reverse],
        "discovery_start_date": discovery_start,
        "discovery_end_date": discovery_end,
        "r60_discovery_count": 2,
    }


class FullHistoryV4PartitionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.archive_path = self.root / "archive.json"
        self.ledger_path = self.root / "ledger.json"
        self.memory_path = self.root / "memory.json"
        self.rows = make_rows()
        _write_archive(self.archive_path, self.rows)
        _write_memory(self.memory_path)
        self.archive = sealed.load_archive(self.archive_path)

    def tearDown(self):
        self.temp.cleanup()

    def test_v4_accounts_for_every_pre_target_draw_and_hides_target(self):
        ledger = sealed._ledger_empty()
        split = sealed.split_archive(
            self.archive["rows"],
            archive_sha256=self.archive["archive_sha256"],
            used_validation_dates=set(),
            offline_memory_path=self.memory_path,
            partition_version=sealed.FULL_HISTORY_PARTITION_VERSION,
            evaluation_ledger=ledger,
        )
        pre_target = {row["date"] for row in self.archive["rows"][:-1]}
        role_dates = {
            row["date"]
            for item in split["regimes"].values()
            for field in ("discovery_rows", "validation_rows", "reverse_validation_rows")
            for row in item[field]
        }
        self.assertEqual(split["partition_version"], sealed.FULL_HISTORY_PARTITION_VERSION)
        self.assertEqual(role_dates, pre_target)
        self.assertNotIn(self.archive["last_date"], role_dates)
        self.assertEqual(split["discovery_count"], len(split["discovery_rows"]))
        self.assertFalse(split["target_numbers_exposed"])
        self.assertFalse(split["target_in_discovery"])
        self.assertFalse(split["target_in_validation"])
        self.assertFalse(split["target_in_reverse_validation"])
        self.assertTrue(split["directional_validation_windows_disjoint"])
        self.assertFalse(split["evaluation_available"])
        self.assertEqual(split["regimes"]["R60"]["status"], "DISCOVERY_ONLY_READY")
        self.assertEqual(split["regimes"]["R60"]["validation_rows"], [])
        self.assertEqual(split["regimes"]["R60"]["reverse_validation_rows"], [])
        self.assertEqual(split["discovery_count"], len(pre_target))

    def test_old_holdout_and_discovery_dates_become_later_discovery_not_fresh_holdout(self):
        history = self.archive["rows"][:-1]
        old_forward = history[10]["date"]
        old_reverse = history[20]["date"]
        prior_discovery = {history[30]["date"], history[31]["date"]}
        old_offline_development = history[25]["date"]
        ledger = sealed._ledger_empty()
        ledger["entries"].append(_prior_v4_entry(
            self.archive["rows"],
            old_forward=old_forward,
            old_reverse=old_reverse,
            discovery_start=history[30]["date"],
            discovery_end=history[31]["date"],
        ))

        with patch.object(
            sealed,
            "_offline_development_consumption",
            return_value=([old_offline_development], "c" * 64),
        ):
            split = sealed.split_archive(
                self.archive["rows"],
                archive_sha256=self.archive["archive_sha256"],
                used_validation_dates={old_forward, old_reverse},
                offline_memory_path=self.memory_path,
                partition_version=sealed.FULL_HISTORY_PARTITION_VERSION,
                evaluation_ledger=ledger,
            )

        regime = split["regimes"]["R60"]
        discovery_dates = {row["date"] for row in regime["discovery_rows"]}
        current_holds = (
            {row["date"] for row in regime["validation_rows"]}
            | {row["date"] for row in regime["reverse_validation_rows"]}
        )
        self.assertTrue({old_forward, old_reverse}.issubset(discovery_dates))
        self.assertTrue(prior_discovery.issubset(discovery_dates))
        self.assertIn(history[40]["date"], discovery_dates)
        self.assertIn(old_offline_development, discovery_dates)
        self.assertEqual(current_holds, set())
        self.assertEqual(discovery_dates, {row["date"] for row in history})
        self.assertEqual(regime["discovery_count"], len(history))
        self.assertFalse(split["evaluation_available"])

    def test_when_fresh_edges_are_exhausted_v4_returns_discovery_only(self):
        history = self.archive["rows"][:-1]
        old_forward = history[0]["date"]
        old_reverse = history[-1]["date"]
        ledger = sealed._ledger_empty()
        ledger["entries"].append(_prior_v4_entry(
            self.archive["rows"],
            old_forward=old_forward,
            old_reverse=old_reverse,
            discovery_start=history[30]["date"],
            discovery_end=history[31]["date"],
        ))
        split = sealed.split_archive(
            self.archive["rows"],
            archive_sha256=self.archive["archive_sha256"],
            used_validation_dates={old_forward, old_reverse},
            offline_memory_path=self.memory_path,
            partition_version=sealed.FULL_HISTORY_PARTITION_VERSION,
            evaluation_ledger=ledger,
        )
        regime = split["regimes"]["R60"]
        self.assertFalse(split["evaluation_available"])
        self.assertEqual(regime["status"], "DISCOVERY_ONLY_READY")
        self.assertEqual(regime["validation_rows"], [])
        self.assertEqual(regime["reverse_validation_rows"], [])
        self.assertEqual(
            {row["date"] for row in regime["discovery_rows"]},
            {row["date"] for row in history},
        )
        self.assertEqual(regime["discovery_count"], len(history))

    def test_preflight_does_not_block_when_a_fresh_holdout_pair_is_unavailable(self):
        short_rows = self.archive["rows"][:4] + [self.archive["rows"][-1]]
        _write_archive(self.archive_path, short_rows)
        self.ledger_path.write_text(
            json.dumps(sealed._ledger_empty()),
            encoding="utf-8",
        )
        plan = sealed.preflight(
            self.archive_path,
            self.ledger_path,
            offline_memory_path=self.memory_path,
        )
        self.assertEqual(plan["status"], "READY")
        self.assertEqual(plan["partition_version"], sealed.FULL_HISTORY_PARTITION_VERSION)
        self.assertFalse(plan["evaluation_available"])
        self.assertEqual(plan["regimes"]["R60"]["status"], "DISCOVERY_ONLY_READY")
        self.assertEqual(plan["regimes"]["R60"]["discovery_count"], 4)
        self.assertEqual(plan["forward_validation_dates"], [])
        self.assertEqual(plan["reverse_validation_dates"], [])
        self.assertFalse(plan["target_numbers_exposed"])
        self.assertFalse(plan["hosted_model_request_performed"])

    def test_target_numbers_cannot_change_the_pre_target_discovery_partition(self):
        original = sealed.split_archive(
            self.archive["rows"],
            archive_sha256=self.archive["archive_sha256"],
            used_validation_dates=set(),
            offline_memory_path=self.memory_path,
            partition_version=sealed.FULL_HISTORY_PARTITION_VERSION,
            evaluation_ledger=sealed._ledger_empty(),
        )
        changed_rows = [dict(row, numbers=list(row["numbers"])) for row in self.archive["rows"]]
        changed_rows[-1]["numbers"] = [2, 12, 22, 32, 42, 52]
        changed = sealed.split_archive(
            changed_rows,
            archive_sha256="d" * 64,
            used_validation_dates=set(),
            offline_memory_path=self.memory_path,
            partition_version=sealed.FULL_HISTORY_PARTITION_VERSION,
            evaluation_ledger=sealed._ledger_empty(),
        )
        self.assertEqual(
            original["discovery_rows"],
            changed["discovery_rows"],
        )
        self.assertEqual(
            original["regimes"]["R60"]["validation_rows"],
            changed["regimes"]["R60"]["validation_rows"],
        )
        self.assertEqual(
            original["regimes"]["R60"]["reverse_validation_rows"],
            changed["regimes"]["R60"]["reverse_validation_rows"],
        )
        self.assertFalse(changed["target_numbers_exposed"])


if __name__ == "__main__":
    unittest.main()
