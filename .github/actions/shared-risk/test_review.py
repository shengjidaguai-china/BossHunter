import difflib
import unittest
from unittest.mock import patch

import review


def risky(path, old, new):
    changes = difflib.unified_diff(old.splitlines(True), new.splitlines(True), n=0)
    return review.requires_review(path, old, new, "".join(changes))


def connection(*items):
    return {"nodes": items, "pageInfo": {"hasNextPage": False}}


def vote(name, state="APPROVED", sha="new", kind="User"):
    return {"state": state, "author": {"login": name, "__typename": kind}, "commit": {"oid": sha}}


class RiskTest(unittest.TestCase):
    def test_reporting_is_ordinary(self):
        sql = 'def get_funnel_stats(conn):\n    return conn.execute("SELECT count(*) FROM jobs").fetchone()\n'
        self.assertFalse(risky(review.DB, sql, sql.replace("*", "DISTINCT id")))
        for statement in ("DELETE FROM jobs", "ALTER TABLE jobs ADD COLUMN name TEXT", "DROP TABLE jobs"):
            self.assertTrue(risky(review.DB, sql, sql.replace("SELECT count(*) FROM jobs", statement)))

    def test_unknown_queries_are_not_treated_as_reports(self):
        before = 'def get_stats(conn, query):\n    return conn.execute("SELECT 1").fetchone()\n'
        self.assertTrue(risky(review.DB, before, before.replace('"SELECT 1"', 'query')))
        self.assertTrue(risky(review.DB, before, before.replace("SELECT 1", "VACUUM")))

    def test_edit_to_indirect_sql_is_unclassified(self):
        before = 'def get_stats(conn):\n    sql = "SELECT 1"\n    return conn.execute(sql).fetchone()\n'
        for change in ("VACUUM", "other_sql"):
            self.assertTrue(risky(review.DB, before, before.replace("SELECT 1", change)))

    def test_migrations_and_writes_are_sensitive_even_on_removal(self):
        before = "def _migrate(conn):\n    validate(conn)\n    return 1\n"
        self.assertTrue(risky(review.DB, before, before.replace("    validate(conn)\n", "")))
        changed = before.replace("return 1", "return 2")
        self.assertTrue(risky(review.DB, before, changed))

    def test_config_retries_and_credentials(self):
        text = "def _write_yaml_atomic():\n    time.sleep(1)\n"
        self.assertFalse(risky(review.CONFIG, text, text.replace("sleep(1)", "sleep(2)")))
        self.assertTrue(risky(review.CONFIG, text, text + "    save_credentials()\n"))
        self.assertTrue(risky(review.CONFIG, text, text + "    os.replace(path, other)\n"))
        self.assertTrue(risky(review.CONFIG, text, text + "    time.sleep(api_key)\n"))

    def test_preflight_and_delivery_confirmation(self):
        msg = 'def check_browser_connection():\n    message = "ok"\n'
        self.assertFalse(risky(review.PREFLIGHT, msg, msg.replace('"ok"', '"ready"')))
        self.assertTrue(risky(review.PREFLIGHT, msg, msg.replace('"ok"', 'api_key')))
        msg = 'setNotice("ok")\n'
        self.assertFalse(risky(review.DASHBOARD, msg, msg.replace("ok", "ready")))
        self.assertTrue(risky(review.DASHBOARD, msg, msg + "sendReadyGreetings(ids)\n"))
        self.assertTrue(risky(review.DASHBOARD, "if (!window.confirm(question)) return\n" + msg, msg))

    def test_preflight_control_changes_fail_closed(self):
        before = "await runPreflight(preflightMode)\n"
        self.assertFalse(risky(review.DASHBOARD, before, "const ok = " + before))
        self.assertTrue(risky(review.DASHBOARD, before, "await runPreflight(other)\n"))
        self.assertTrue(risky(review.DASHBOARD, before, "setNotice(startTask())\n"))
        msg = 'def check_browser_connection():\n    message = "ok"\n'
        self.assertTrue(risky(review.PREFLIGHT, msg, msg.replace('"ok"', 'start_task()')))
        self.assertTrue(risky(review.PREFLIGHT, msg, msg + "    return True\n"))

    def test_feedback_cannot_remove_or_move_preflight(self):
        call = "await runPreflight(preflightMode)\n"
        start = "startTask()\n"
        self.assertTrue(risky(review.DASHBOARD, call + start, start))
        self.assertTrue(risky(review.DASHBOARD, call + start, start + call))
        self.assertTrue(risky(review.DASHBOARD, call + start, call + call + start))

    def test_retry_must_keep_the_save_and_raise_on_final_failure(self):
        original = """def _write_yaml_atomic():
    os.replace(temporary_path, path)
    temporary_path = None
"""
        retry = """def _write_yaml_atomic():
    for attempt in range(6):
        try:
            os.replace(temporary_path, path)
            temporary_path = None
            break
        except PermissionError:
            if attempt == 5:
                raise
            time.sleep(0.05 * (attempt + 1))
"""
        self.assertFalse(risky(review.CONFIG, original, retry))
        for change in ("range(0)", "range(3)"):
            self.assertTrue(risky(review.CONFIG, retry, retry.replace("range(6)", change)))
        self.assertTrue(risky(review.CONFIG, retry, retry.replace("raise", "break")))
        self.assertTrue(risky(review.CONFIG, retry, retry.replace("time.sleep(0.05 * (attempt + 1))", "break")))
        self.assertTrue(risky(review.CONFIG, original, original.replace("os.replace(temporary_path, path)", "")))

    def test_config_read_must_be_preserved(self):
        direct = """def _load_yaml_mapping(path):
    with open(path) as f:
        content = yaml.safe_load(f) or {}
    return content
"""
        buffered = direct.replace("content = yaml.safe_load(f)", "text = f.read()\n    content = yaml.safe_load(text)")
        self.assertFalse(risky(review.CONFIG, direct, buffered))
        self.assertTrue(risky(review.CONFIG, buffered, buffered.replace("text = f.read()", "")))
        self.assertTrue(risky(review.CONFIG, direct, direct.replace("content = yaml.safe_load(f) or {}", "")))

    def test_config_cannot_read_twice_or_parse_a_closed_handle(self):
        buffered = """def _load_yaml_mapping(path):
    with open(path) as f:
        text = f.read()
    content = yaml.safe_load(text) or {}
    return content
"""
        closed = buffered.replace("safe_load(text)", "safe_load(f)")
        twice = buffered.replace("text = f.read()", "text = f.read()\n        text = f.read()")
        self.assertTrue(risky(review.CONFIG, buffered, closed))
        self.assertTrue(risky(review.CONFIG, buffered, twice))

    def test_config_literals_only(self):
        old = 'CITY_CODES = {\n    "X": "1000",\n}\n'
        self.assertFalse(risky(review.CONFIG, old, old.replace("1000", "2000")))
        self.assertTrue(risky(review.CONFIG, old, old.replace('"1000"', "load()")))
        self.assertTrue(risky(review.CONFIG, old, old + 'DEFAULTS = {"send_window": []}\n'))

    def test_unrecognized_or_incomplete_diff(self):
        for example in ("", "\x00", "broken(", "def new_handler():\n    pass\n"):
            self.assertTrue(risky(review.DB, "x = 1\n", example))
        self.assertTrue(review.requires_review(review.CONFIG, "a", "b", ""))

    def test_sensitive_file_wins_in_mixed_change(self):
        def git(*args):
            if args[0] == "merge-base":
                return "base"
            if args[0] == "show":
                return "setNotice('a')\n" if args[1].startswith("base:") else "setNotice('b')\n"
            return {review.DB: "deleted file mode 100644\n", review.DASHBOARD: "@@ -1 +1 @@\n"}.get(args[-1], "")

        with patch.object(review, "git", git):
            self.assertEqual(list(review.review_files("base", "head")), [review.DB])


class ReviewTest(unittest.TestCase):
    def setUp(self):
        self.pool = {"author", "coauthor", "one", "two", "bot"}
        self.pr = {
            "headRefOid": "new",
            "baseRef": {"target": {"oid": "base"}},
            "author": {"login": "author"},
            "commits": connection({"commit": {"oid": "change", "authors": connection({"user": {"login": "coauthor"}})}}),
            "latestOpinionatedReviews": connection(vote("one"), vote("two")),
        }

    def assert_votes(self, expected, independent, passes):
        result = review.eligible(self.pr, "new", self.pool)
        self.assertEqual(result, (expected, independent))
        self.assertEqual(review.meets_double_review(*result), passes)

    def test_two_current_approvals(self):
        self.assert_votes({"one", "two"}, {"one", "two"}, True)

    def test_exclusions_and_duplicate_votes(self):
        self.pr["latestOpinionatedReviews"] = connection(
            vote("author"), vote("former"), vote("one"), vote("one"),
            vote("two", "DISMISSED"), vote("two", "CHANGES_REQUESTED"), vote("two", sha="old"),
            vote("bot", kind="Bot"),
        )
        self.assert_votes({"one"}, {"one"}, False)

    @patch.object(review, "clean_sync", return_value=False)
    def test_helper_counts_once_but_cannot_supply_independent_review(self, sync):
        self.pr["latestOpinionatedReviews"] = connection(vote("author"), vote("coauthor"), vote("coauthor"))
        self.assert_votes({"coauthor"}, set(), False)
        self.pr["latestOpinionatedReviews"] = connection(vote("coauthor"), vote("two"))
        self.assert_votes({"coauthor", "two"}, {"two"}, True)

    @patch.object(review, "clean_sync", return_value=False)
    def test_two_contributors_need_an_independent_reviewer(self, sync):
        self.pr["commits"] = connection(
            *self.pr["commits"]["nodes"],
            {"commit": {"oid": "fix", "authors": connection({"user": {"login": "one"}})}},
        )
        self.pr["latestOpinionatedReviews"] = connection(vote("one"), vote("coauthor"), vote("author"))
        self.assert_votes({"one", "coauthor"}, set(), False)
        self.pr["latestOpinionatedReviews"] = connection(vote("one"), vote("coauthor"), vote("two"))
        self.assert_votes({"one", "coauthor", "two"}, {"two"}, True)

    def test_only_clean_sync_preserves_independence(self):
        self.pr["latestOpinionatedReviews"] = connection(vote("coauthor"), vote("two"))
        for clean, independent in ((True, {"coauthor", "two"}), (False, {"two"})):
            with patch.object(review, "clean_sync", return_value=clean) as sync:
                self.assert_votes({"coauthor", "two"}, independent, True)
                sync.assert_called_once_with("change", "base")

    @patch.object(review, "clean_sync", return_value=False)
    def test_multiple_authors_of_one_commit_are_not_independent(self, sync):
        self.pr["commits"]["nodes"][0]["commit"]["authors"] = connection(
            {"user": {"login": "one"}}, {"user": {"login": "two"}},
        )
        self.assert_votes({"one", "two"}, set(), False)

    def test_missing_pr_author_stops_counting(self):
        self.pr["author"] = None
        with self.assertRaisesRegex(ValueError, "无法确认 PR 作者"):
            review.eligible(self.pr, "new", self.pool)

    def test_unlinked_author_warns_except_for_clean_sync(self):
        commit = self.pr["commits"]["nodes"][0]["commit"]
        commit["authors"] = connection({"user": None}, {"user": {"login": "two"}})
        for clean in (False, True):
            with patch.object(review, "clean_sync", return_value=clean), patch("builtins.print") as log:
                votes = review.eligible(self.pr, "new", self.pool)
                if clean:
                    self.assertEqual(votes, ({"one", "two"}, {"one", "two"}))
                    log.assert_not_called()
                else:
                    self.assertEqual(votes, ({"one", "two"}, {"one"}))
                    self.assertIn("::warning::", log.call_args.args[0])
                    self.assertIn("change", log.call_args.args[0])

    def test_stale_or_incomplete_data(self):
        with self.assertRaises(ValueError):
            review.eligible(self.pr, "later", self.pool)
        self.pr["commits"]["pageInfo"]["hasNextPage"] = True
        with self.assertRaises(ValueError):
            review.eligible(self.pr, "new", self.pool)

    def test_incomplete_review_or_author_list_stops_counting(self):
        for field in (self.pr["latestOpinionatedReviews"], self.pr["commits"]["nodes"][0]["commit"]["authors"]):
            with patch.dict(field["pageInfo"], hasNextPage=True), self.assertRaises(ValueError):
                review.eligible(self.pr, "new", self.pool)

    def test_active_roster_only(self):
        md = "## 现任维护者\n| [@one](link) | 在任 |\n## 历任维护者\n| [@former](link) | 在任 |\n"
        self.assertEqual(review.roster(md), {"one"})
