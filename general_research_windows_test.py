import hashlib
import unittest
from datetime import date, timedelta

import general_research_windows as rw


def archive(count):
    start = date(2020, 8, 2)
    return [
        {
            "date": (start + timedelta(days=2 * index)).isoformat(),
            "numbers": [1, 2, 3, 4, 5, 6],
        }
        for index in range(count)
    ]


class ReusableTrainingFreshHoldoutTests(unittest.TestCase):
    def setUp(self):
        self.rows = archive(133)
        self.sha = hashlib.sha256(b"archive").hexdigest()
        self.empty_ledger = {
            "schema_version": 1,
            "purpose": "test",
            "entries": [],
            "discovery_exposures": [],
        }

    def test_exact_minimum_package(self):
        rows = self.rows[:45]
        package = rw.build_research_packages(
            rows, archive_sha256=self.sha, unavailable=set(), discovery_only=set()
        )[0]
        self.assertEqual(package["discovery_count"], 40)
        self.assertEqual(package["validation_count"], 2)
        self.assertEqual(package["reverse_validation_count"], 2)
        self.assertNotIn(rows[-1]["date"], package["dates"])

    def test_multiple_packages_are_disjoint_and_ordered(self):
        packages = rw.build_research_packages(
            self.rows, archive_sha256=self.sha, unavailable=set(), discovery_only=set()
        )
        self.assertGreaterEqual(len(packages), 2)
        for first, second in zip(packages, packages[1:]):
            self.assertLess(first["package_end_date"], second["package_start_date"])
            self.assertFalse(set(first["dates"]) & set(second["dates"]))

    def test_protected_gap_is_never_compacted(self):
        gap = self.rows[40]["date"]
        packages = rw.build_research_packages(
            self.rows, archive_sha256=self.sha, unavailable={gap}, discovery_only=set()
        )
        self.assertTrue(all(gap not in package["dates"] for package in packages))
        for package in packages:
            indexes = [
                next(i for i, row in enumerate(self.rows[:-1]) if row["date"] == value)
                for value in package["dates"]
            ]
            self.assertEqual(indexes, list(range(indexes[0], indexes[-1] + 1)))

    def test_legacy_memory_discovery_is_reusable_training_not_a_holdout(self):
        memory = {
            "entries": [{
                "discovery_window": {
                    "start_date": self.rows[2]["date"],
                    "end_date": self.rows[41]["date"],
                    "draw_count": 40,
                }
            }]
        }
        discovery_only = rw.discovery_only_dates(
            self.rows, ledger=self.empty_ledger, memory=memory
        )
        expected = {row["date"] for row in self.rows[2:42]}
        self.assertEqual(discovery_only, expected)

        unavailable = rw.unavailable_dates(
            self.rows, ledger=self.empty_ledger, memory=memory, attempts=[]
        )
        self.assertFalse(expected & unavailable)

        packages = rw.build_research_packages(
            self.rows,
            archive_sha256=self.sha,
            unavailable=unavailable,
            discovery_only=discovery_only,
        )
        self.assertTrue(packages)
        first = packages[0]
        self.assertTrue(expected.issubset(set(first["discovery_dates"])))
        self.assertFalse(
            (set(first["validation_dates"]) | set(first["reverse_validation_dates"]))
            & expected
        )

    def test_legacy_v1_v2_ledger_discovery_is_reusable_training(self):
        ledger = {
            "entries": [{
                "partition_version": 2,
                "target_date": self.rows[-1]["date"],
                "discovery_start_date": self.rows[2]["date"],
                "discovery_end_date": self.rows[41]["date"],
                "r60_discovery_count": 40,
                "validation_dates": [],
                "reverse_validation_dates": [],
            }],
            "discovery_exposures": [],
        }
        memory = {"entries": []}
        expected = {row["date"] for row in self.rows[2:42]}
        discovery_only = rw.discovery_only_dates(
            self.rows, ledger=ledger, memory=memory
        )
        unavailable = rw.unavailable_dates(
            self.rows, ledger=ledger, memory=memory, attempts=[]
        )
        self.assertEqual(discovery_only, expected)
        self.assertFalse(expected & unavailable)
        packages = rw.build_research_packages(
            self.rows,
            archive_sha256=self.sha,
            unavailable=unavailable,
            discovery_only=discovery_only,
        )
        self.assertTrue(packages)
        self.assertTrue(expected.issubset(set(packages[0]["discovery_dates"])))

    def test_prior_forward_and_reverse_holdouts_remain_protected(self):
        forward = self.rows[10]["date"]
        reverse = self.rows[90]["date"]
        ledger = {
            "entries": [{
                "partition_version": 3,
                "validation_dates": [forward],
                "reverse_validation_dates": [reverse],
            }],
            "discovery_exposures": [],
        }
        unavailable = rw.unavailable_dates(
            self.rows, ledger=ledger, memory={"entries": []}, attempts=[]
        )
        self.assertIn(forward, unavailable)
        self.assertIn(reverse, unavailable)
        packages = rw.build_research_packages(
            self.rows, archive_sha256=self.sha, unavailable=unavailable
        )
        self.assertTrue(all(forward not in p["dates"] and reverse not in p["dates"] for p in packages))

    def test_offline_symbolic_discovery_is_reusable_but_development_holdout_is_not(self):
        rows = self.rows
        offline_entry = {
            "target_date": rows[-1]["date"],
            "discovery_window": {
                "start_date": rows[2]["date"],
                "end_date": rows[41]["date"],
                "draw_count": 40,
            },
        }
        consumed_date = rows[100]["date"]
        memory = {
            "entries": [],
            "offline_research": {
                "entries": [offline_entry],
                "consumed_development_windows": [{"dates": [consumed_date]}],
            },
        }
        discovery_only = rw.discovery_only_dates(
            rows, ledger=self.empty_ledger, memory=memory
        )
        unavailable = rw.unavailable_dates(
            rows, ledger=self.empty_ledger, memory=memory, attempts=[]
        )
        expected_discovery = {row["date"] for row in rows[2:42]}
        self.assertTrue(expected_discovery.issubset(discovery_only))
        self.assertFalse(expected_discovery & unavailable)
        self.assertIn(consumed_date, unavailable)
        packages = rw.build_research_packages(
            rows, archive_sha256=self.sha, unavailable=unavailable,
            discovery_only=discovery_only,
        )
        self.assertTrue(all(consumed_date not in package["dates"] for package in packages))

    def test_missing_or_unreconstructable_legacy_provenance_fails_closed(self):
        with self.assertRaises(rw.ResearchWindowError):
            rw.legacy_discovery_dates(self.rows, {"entries": [{}]})
        with self.assertRaises(rw.ResearchWindowError):
            rw.legacy_discovery_dates(
                self.rows,
                {"entries": [{
                    "discovery_window": {
                        "start_date": "2010-01-01",
                        "end_date": "2010-02-01",
                        "draw_count": 4,
                    }
                }]},
            )

    def test_package_hash_binds_archive_unavailable_and_discovery_snapshots(self):
        memory = {
            "entries": [{
                "discovery_window": {
                    "start_date": self.rows[2]["date"],
                    "end_date": self.rows[41]["date"],
                    "draw_count": 40,
                }
            }]
        }
        discovery_only = rw.discovery_only_dates(
            self.rows, ledger=self.empty_ledger, memory=memory
        )
        package = rw.build_research_packages(
            self.rows, archive_sha256=self.sha, unavailable=set(),
            discovery_only=discovery_only,
        )[0]
        rw.validate_package(
            package, self.rows, archive_sha256=self.sha,
            unavailable=set(), discovery_only=discovery_only,
        )
        with self.assertRaises(rw.ResearchWindowError):
            rw.validate_package(
                package,
                self.rows,
                archive_sha256=hashlib.sha256(b"other").hexdigest(),
                unavailable=set(),
                discovery_only=discovery_only,
            )
        with self.assertRaises(rw.ResearchWindowError):
            rw.validate_package(
                package,
                self.rows,
                archive_sha256=self.sha,
                unavailable=set(),
                discovery_only=set(),
            )

    def test_previously_discovered_rows_cannot_be_promoted_to_holdouts(self):
        all_dates = {row["date"] for row in self.rows[:-1]}
        packages = rw.build_research_packages(
            self.rows,
            archive_sha256=self.sha,
            unavailable=set(),
            discovery_only=all_dates,
        )
        self.assertEqual(packages, [])

    def test_claimed_package_reuses_discovery_but_protects_its_holdouts(self):
        ledger = dict(self.empty_ledger)
        package = rw.build_research_packages(
            self.rows, archive_sha256=self.sha, unavailable=set(), discovery_only=set()
        )[0]
        attempt = hashlib.sha256(b"attempt").hexdigest()
        exposure = rw.reserve_research_package(
            ledger,
            package,
            attempt_id=attempt,
            created_at_utc="2026-11-27T10:00:00+00:00",
            unavailable=set(package["previously_unavailable_dates"]),
            discovery_only=set(),
        )
        rw.append_package_status(
            ledger, exposure, state="CLAIMED",
            recorded_at_utc="2026-11-27T10:01:00+00:00", reason="claim",
        )
        discovery_only = rw.discovery_only_dates(
            self.rows, ledger=ledger, memory={"entries": []}
        )
        unavailable = rw.unavailable_dates(
            self.rows, ledger=ledger, memory={"entries": []}, attempts=[]
        )
        self.assertTrue(set(package["discovery_dates"]).issubset(discovery_only))
        holds = set(package["validation_dates"]) | set(package["reverse_validation_dates"])
        self.assertTrue(holds.issubset(unavailable))
        next_packages = rw.build_research_packages(
            self.rows,
            archive_sha256=self.sha,
            unavailable=unavailable,
            discovery_only=discovery_only,
            sequence_start=2,
        )
        for later in next_packages:
            later_holds = set(later["validation_dates"]) | set(later["reverse_validation_dates"])
            self.assertFalse(later_holds & discovery_only)
            self.assertFalse(set(later["dates"]) & holds)

    def test_exposed_package_keeps_discovery_reusable_and_releases_unclaimed_holdouts(self):
        ledger = dict(self.empty_ledger)
        package = rw.build_research_packages(
            self.rows, archive_sha256=self.sha, unavailable=set(), discovery_only=set()
        )[0]
        exposure = rw.reserve_research_package(
            ledger,
            package,
            attempt_id=hashlib.sha256(b"exposed").hexdigest(),
            created_at_utc="2026-11-27T10:00:00+00:00",
            unavailable=set(package["previously_unavailable_dates"]),
            discovery_only=set(),
        )
        rw.append_package_status(
            ledger, exposure, state="EXPOSED",
            recorded_at_utc="2026-11-27T10:01:00+00:00", reason="discovery submitted",
        )
        used = rw.exposure_dates(ledger)
        discovery_only = rw.discovery_only_dates(
            self.rows, ledger=ledger, memory={"entries": []}
        )
        unavailable = rw.unavailable_dates(
            self.rows, ledger=ledger, memory={"entries": []}, attempts=[]
        )
        self.assertEqual(used, set(package["discovery_dates"]))
        self.assertTrue(set(package["discovery_dates"]).issubset(discovery_only))
        self.assertFalse(set(package["discovery_dates"]) & unavailable)
        self.assertFalse(
            (
                set(package["validation_dates"])
                | set(package["reverse_validation_dates"])
            ) & unavailable
        )

    def test_split_has_only_package_roles_and_hides_target(self):
        package = rw.build_research_packages(
            self.rows, archive_sha256=self.sha, unavailable=set(), discovery_only=set()
        )[0]
        split = rw.split_from_package(
            self.rows, package, archive_sha256=self.sha, discovery_only=set()
        )
        r60 = split["regimes"]["R60"]
        self.assertEqual([row["date"] for row in r60["discovery_rows"]], package["discovery_dates"])
        self.assertEqual([row["date"] for row in r60["validation_rows"]], package["validation_dates"])
        self.assertEqual(
            [row["date"] for row in r60["reverse_validation_rows"]],
            package["reverse_validation_dates"],
        )
        self.assertFalse(split["target_numbers_exposed"])
        self.assertNotIn(
            self.rows[-1]["date"],
            [row["date"] for row in split["discovery_rows"]],
        )

    def test_no_provider_request_releases_all_package_dates_for_safe_reuse(self):
        ledger = dict(self.empty_ledger)
        package = rw.build_research_packages(
            self.rows, archive_sha256=self.sha, unavailable=set(), discovery_only=set()
        )[0]
        first = rw.reserve_research_package(
            ledger,
            package,
            attempt_id=hashlib.sha256(b"first").hexdigest(),
            created_at_utc="2026-11-27T10:00:00+00:00",
            unavailable=set(package["previously_unavailable_dates"]),
            discovery_only=set(),
        )
        rw.append_package_status(
            ledger, first, state="RELEASED",
            recorded_at_utc="2026-11-27T10:01:00+00:00",
            reason="No provider request was made",
        )
        self.assertEqual(rw.exposure_dates(ledger), set())
        self.assertEqual(rw.discovery_exposure_dates(ledger), set())
        self.assertEqual(rw.unavailable_dates(
            self.rows, ledger=ledger, memory={"entries": []}, attempts=[]
        ), set())
        second_package = rw.build_research_packages(
            self.rows, archive_sha256=self.sha,
            unavailable=set(), discovery_only=set(), sequence_start=2,
        )[0]
        self.assertEqual(second_package["dates"], package["dates"])
        self.assertNotEqual(second_package["package_id"], package["package_id"])
        second = rw.reserve_research_package(
            ledger,
            second_package,
            attempt_id=hashlib.sha256(b"second").hexdigest(),
            created_at_utc="2026-11-27T10:02:00+00:00",
            unavailable=set(second_package["previously_unavailable_dates"]),
            discovery_only=set(),
        )
        self.assertEqual(rw.package_status(ledger, second), "RESERVED")

    def test_released_exposure_cannot_be_reopened_under_same_identity(self):
        ledger = dict(self.empty_ledger)
        package = rw.build_research_packages(
            self.rows, archive_sha256=self.sha, unavailable=set(), discovery_only=set()
        )[0]
        exposure = rw.reserve_research_package(
            ledger,
            package,
            attempt_id=hashlib.sha256(b"release-once").hexdigest(),
            created_at_utc="2026-11-27T10:00:00+00:00",
            unavailable=set(package["previously_unavailable_dates"]),
            discovery_only=set(),
        )
        rw.append_package_status(
            ledger, exposure, state="RELEASED",
            recorded_at_utc="2026-11-27T10:01:00+00:00",
            reason="No provider request was made",
        )
        with self.assertRaises(rw.ResearchWindowError):
            rw.append_package_status(
                ledger, exposure, state="RESERVED",
                recorded_at_utc="2026-11-27T10:02:00+00:00",
                reason="A new attempt must receive a fresh package identity",
            )

    def test_pre_scope_records_are_rejected(self):
        rows = archive(60)
        rows[0]["date"] = "2020-08-01"
        with self.assertRaises(rw.ResearchWindowError):
            rw.build_research_packages(
                rows, archive_sha256=self.sha, unavailable=set(), discovery_only=set()
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
