"""Tests for the pure part of strata_bump_report.py: python3 -m unittest discover .github/scripts"""
import unittest
from datetime import datetime, timezone

from strata_bump_report import is_red, is_stuck, render, select_prs, summarize_checks

NOW = datetime(2026, 12, 7, 11, 30, tzinfo=timezone.utc)


def pr(number, ref, state="open", merged_at=None, closed_at=None, created_at="2026-12-07T09:24:00Z"):
    return {"number": number, "head": {"ref": ref, "sha": "a" * 40}, "state": state, "merged_at": merged_at,
            "closed_at": closed_at, "created_at": created_at, "title": f"Bump {number}",
            "html_url": f"https://example.test/{number}"}


class SelectPrs(unittest.TestCase):
    def test_keeps_open_and_recent_bumps_only(self):
        pulls = [
            pr(1, "strata-bump/v0.14.0"),
            pr(2, "strata-bump/v0.13.0", "closed", merged_at="2026-12-05T10:00:00Z", closed_at="2026-12-05T10:00:00Z"),
            pr(3, "strata-bump/v0.12.0", "closed", merged_at="2026-11-30T10:00:00Z", closed_at="2026-11-30T10:00:00Z"),
            pr(4, "feature/x"),
            pr(5, "strata-bump/v0.12.1", "closed", closed_at="2026-12-06T10:00:00Z"),
        ]
        self.assertEqual([p["number"] for p in select_prs(pulls, NOW, 3)], [1, 2, 5])


class SummarizeChecks(unittest.TestCase):
    def test_counts_and_first_failure_by_finish_time(self):
        runs = [
            {"id": 1, "name": "ci / Rules", "status": "completed", "conclusion": "success", "completed_at": "2026-12-07T09:30:00Z"},
            {"id": 2, "name": "browser / Web", "status": "completed", "conclusion": "failure", "completed_at": "2026-12-07T09:50:00Z"},
            {"id": 3, "name": "ci / Game", "status": "completed", "conclusion": "timed_out", "completed_at": "2026-12-07T09:40:00Z"},
            {"id": 4, "name": "ci / Windows", "status": "in_progress", "conclusion": None},
        ]
        statuses = [{"context": "localci", "state": "success", "updated_at": "2026-12-07T09:45:00Z"}]
        self.assertEqual(summarize_checks(runs, statuses),
                         {"pass": 2, "fail": 2, "pending": 1, "first_fail": "ci / Game"})

    def test_a_rerun_replaces_the_failed_run(self):
        runs = [
            {"id": 1, "name": "ci / Game", "status": "completed", "conclusion": "failure", "completed_at": "x"},
            {"id": 9, "name": "ci / Game", "status": "completed", "conclusion": "success", "completed_at": "y"},
        ]
        self.assertEqual(summarize_checks(runs, [])["fail"], 0)


class Stuck(unittest.TestCase):
    green = {"pass": 3, "fail": 0, "pending": 0, "first_fail": ""}

    def test_open_green_without_auto_merge_after_six_hours(self):
        self.assertTrue(is_stuck(pr(1, "strata-bump/v1", created_at="2026-12-07T05:00:00Z"), self.green, NOW))

    def test_not_stuck_when_young_auto_merging_or_pending(self):
        young = pr(1, "strata-bump/v1", created_at="2026-12-07T09:24:00Z")
        auto = dict(pr(2, "strata-bump/v1", created_at="2026-12-07T01:00:00Z"), auto_merge={"merge_method": "squash"})
        old = pr(3, "strata-bump/v1", created_at="2026-12-07T01:00:00Z")
        self.assertFalse(is_stuck(young, self.green, NOW))
        self.assertFalse(is_stuck(auto, self.green, NOW))
        self.assertFalse(is_stuck(old, dict(self.green, pending=1), NOW))


class RenderAndRed(unittest.TestCase):
    def test_table_and_red(self):
        failing = {"pass": 1, "fail": 1, "pending": 0, "first_fail": "browser / Web"}
        rows = [
            {"game": "kindling", "run": {"conclusion": "success", "html_url": "u"}, "pr": pr(7, "strata-bump/v0.14.0"),
             "checks": failing},
            {"game": "atman", "run": None, "pr": None},
        ]
        table = render(rows, 3)
        self.assertIn("| kindling | [success](u) | [#7 Bump 7](https://example.test/7) | open | 1 pass, **1 fail** "
                      "| `browser / Web` |", table)
        self.assertIn("| atman | no run | none | | | |", table)
        self.assertTrue(is_red(rows))
        self.assertFalse(is_red(rows[1:]))


if __name__ == "__main__":
    unittest.main()
