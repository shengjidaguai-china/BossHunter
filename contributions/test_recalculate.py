"""Regression checks for source attribution; run with unittest discovery."""
import copy
import json
import unittest
from pathlib import Path

from recalculate import calculate, validate


class AttributionChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ledger = json.loads(Path(__file__).with_name("2026-10-31.json").read_text(encoding="utf-8"))

    def test_reviewed_split_scopes_and_totals(self):
        result = calculate(self.ledger)
        self.assertEqual(result["maintenance_total"], 1814)
        self.assertEqual(result["project_total"], 2454)
        self.assertEqual(sum(r["share_tenths"] for r in result["maintenance"]), 1000)

    def test_renaming_a_row_does_not_make_its_evidence_reusable(self):
        data = copy.deepcopy(self.ledger)
        item = copy.deepcopy(data["maintenance"][0])
        item["id"] += "-renamed"
        item["title"] += " another label"
        data["maintenance"].append(item)
        with self.assertRaisesRegex(AssertionError, "overlapping evidence"):
            validate(data)

    def test_a_new_source_label_does_not_make_its_evidence_reusable(self):
        data = copy.deepcopy(self.ledger)
        item = copy.deepcopy(data["maintenance"][0])
        item["id"] += "-issue-copy"
        item["title"] += " issue follow-up"
        item["source_issues"].append(999)
        data["maintenance"].append(item)
        with self.assertRaisesRegex(AssertionError, "overlapping evidence"):
            validate(data)

    def test_excerpt_must_match_the_stored_source(self):
        data = copy.deepcopy(self.ledger)
        data["maintenance"][0]["scoring_evidence"][0]["excerpt"] += " unproven work"
        with self.assertRaises(AssertionError):
            validate(data)

    def test_disjoint_passages_still_require_a_reviewed_split(self):
        data = copy.deepcopy(self.ledger)
        del data["split_maintenance_scopes"]["m-yuppiez99999-204-b"]
        with self.assertRaises(AssertionError):
            validate(data)


class DecemberSnapshotChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(Path(__file__).with_name("2026-12-24.json").read_text(encoding="utf-8"))

    def test_scores_and_shares(self):
        result = calculate(self.data)
        for board, total in (("project", 3216), ("project_recent", 530), ("maintenance", 2328)):
            self.assertEqual(result[board + "_total"], total)
            self.assertEqual(sum(r["share_tenths"] for r in result[board]), 1000)
        self.assertEqual([r["rank"] for r in result["project_recent"]][8:12], [9, 9, 9, 12])

    def test_current_maintenance_and_archived_scores(self):
        result = calculate(self.data)
        self.assertEqual([(r["person"], r["points"], r["share_tenths"])
                          for r in result["maintenance"]],
                         [("yuppiez99999", 1204, 517), ("bianshilong0604", 608, 261),
                          ("fengziliang43-cmyk", 516, 222)])
        self.assertNotIn("yukinoshi", result["sensitivity"]["maintenance"]["rank_ranges"])
        history, = result["maintenance_history"]
        self.assertEqual((history["person"], history["points"]), ("yukinoshi", 337))
        self.assertNotIn("rank", history)
        self.assertNotIn("share_tenths", history)
        self.assertEqual(sum(x["points"] for x in self.data["maintenance"]),
                         result["maintenance_total"] + history["points"])

    def test_homepage_filter_preserves_full_project_history(self):
        result = calculate(self.data)
        home = result["homepage"]
        for board in ("project", "project_recent"):
            self.assertNotIn("yukinoshi", [r["person"] for r in home[board]])
            self.assertEqual(sum(r["share_tenths"] for r in home[board]), 1000)
        self.assertEqual(home["project_total"], 3057)
        self.assertEqual(home["project_recent_total"], 530)
        self.assertEqual(home["project"][2]["person"], "D1822787566")
        self.assertEqual(home["project"][2]["rank"], 3)
        self.assertEqual(result["project"][2]["person"], "yukinoshi")
        self.assertEqual(result["project"][2]["points"], 159)

    def test_inconsistent_term_status_is_rejected(self):
        data = copy.deepcopy(self.data)
        data["maintenance_coverage"]["yukinoshi"]["status"] = "current"
        with self.assertRaises(AssertionError):
            validate(data)

    def test_former_maintainer_keeps_only_term_work(self):
        data = copy.deepcopy(self.data)
        self.assertEqual(data["maintenance_coverage"]["yukinoshi"]["end"], "2026-12-24")
        self.assertEqual(sum(r["points"] for r in data["maintenance"] if r["person"] == "yukinoshi"), 337)
        data["snapshot"] = "2026-12-26T00:00:00+08:00"
        row = next(r for r in data["maintenance"] if r["person"] == "yukinoshi")
        row["evidence"][0]["created_at"] = "2026-12-24T16:00:00Z"
        with self.assertRaisesRegex(AssertionError, "outside tenure"):
            validate(data)

    def test_launcher_work_and_concurrent_updates(self):
        for name in ("yuppiez99999", "fengziliang43-cmyk"):
            matches = [r for r in self.data["maintenance"]
                       if r["person"] == name and {294, 299}.intersection(r["source_prs"])]
            self.assertEqual(len(matches), 1)
            self.assertTrue({294, 299}.issubset(matches[0]["source_prs"]))
        self.assertFalse(any(283 in r["source_prs"] and r["person"] == "fengziliang43-cmyk"
                             for r in self.data["maintenance"]))
        self.assertEqual([a["points"] for r in self.data["project"] for a in r["adoptions"]
                          if a["pr"] == 299], [0])


if __name__ == "__main__":
    unittest.main()
