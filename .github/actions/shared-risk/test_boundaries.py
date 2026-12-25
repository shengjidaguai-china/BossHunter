"""Exercise the end-to-end distinction between evidence and uncertainty."""

import unittest
from unittest.mock import patch

import review
from boundaries import evidence
from test_review import connection, vote

NOTE = "普通复核：只回收已结束的内存任务，不改发送和持久记录。"


class ReviewDecision(unittest.TestCase):
    def allowed(self, *reviews, findings=None, author="contributor"):
        current = {
            "author": {"login": "author"}, "headRefOid": "new", "baseRef": {"target": {"oid": "base"}},
            "latestOpinionatedReviews": connection(*reviews),
            "commits": connection({"commit": {"oid": "change", "authors": connection(
                {"user": {"login": author} if author else None})}}),
        }
        with patch.object(review, "clean_sync", return_value=False):
            return review.decision(current, "new", {"author", "one", "two", "three"},
                                   findings or {review.TASKS: None})[0]

    def test_one_current_independent_approval_can_classify(self):
        self.assertTrue(self.allowed(dict(vote("one"), body=NOTE)))
        self.assertTrue(self.allowed(vote("one"), vote("two")))
        for body in ("", "普通复核： ", "> " + NOTE, "引用\n" + NOTE, "高风险：改变接收方"):
            self.assertFalse(self.allowed(dict(vote("one"), body=body)))

    def test_old_bot_author_comment_unlinked_and_coauthor_do_not_classify(self):
        for invalid in (vote("one", sha="old"), vote("one", kind="Bot"), vote("author"),
                        vote("one", state="COMMENTED"), vote("outside")):
            self.assertFalse(self.allowed(dict(invalid, body=NOTE)))
        for author in ("one", None):
            self.assertFalse(self.allowed(dict(vote("one"), body=NOTE), author=author))

    def test_mixed_and_blocked(self):
        mixed = {review.TASKS: None, review.DB: "数据库迁移"}
        approval = dict(vote("one"), body=NOTE)
        self.assertFalse(self.allowed(approval, findings=mixed))
        self.assertTrue(self.allowed(approval, vote("two"), findings=mixed))
        self.assertFalse(self.allowed(approval, vote("two"), vote("three", "CHANGES_REQUESTED")))


class Boundaries(unittest.TestCase):
    def test_new_filter_beside_unchanged_key_needs_no_second_vote(self):
        old = 'defaults = {"ai": {"api_key": ""}, "profile": {}}'
        new = old.replace('"profile": {}', '"profile": {"hr_active_max_days": 0}')
        self.assertIsNone(evidence(review.CONFIG, old, new))
        self.assertTrue(evidence(review.CONFIG, old, new.replace('"api_key": ""', '"api_key": key')))

    def test_unknown_helper_and_positive_operations_in_both_directions(self):
        old = 'def snapshot(tasks):\n    return list(tasks)\n'
        new = old.replace('list(tasks)', 'list(tasks)[-20:]')
        self.assertIsNone(evidence(review.TASKS, old, new))
        for action in ("send(user)", "client.deliver(job)", 'db.execute("DELETE FROM jobs")',
                       'response.set_header("X-Frame-Options", "DENY")', "path.unlink()",
                       "def _check_follow_ups(): return True", "def api_workbench_deliver(): return ids"):
            self.assertTrue(evidence(review.TASKS, old, new + action))
            self.assertTrue(evidence(review.TASKS, old + action, new))

    def test_lock_cleanup_preserves_acquisition(self):
        old = """def browser_execution():
    try:
        acquire()
        yield
    finally:
        unlock()
        stream.close()
        _thread_lock.release()
"""
        new = old.replace("unlock()\n        stream.close()", "try:\n            unlock()\n        finally:\n            stream.close()")
        self.assertIsNone(evidence(review.LOCK, old, new))
        self.assertTrue(evidence(review.LOCK, old, new.replace("acquire()", "pass")))
        self.assertTrue(evidence(review.LOCK, old, new.replace("stream.close()", "pass")))

    def test_probe_timeout_preserves_proxy_and_target(self):
        old = """async function existingRuntimeHealthy(port) {
          return await new Promise(resolve => {
            const request = http.get('/health', {}, res => resolve(health.runtime === RUNTIME_NAME))
          })
        }
        const handler = () => sessions.clear()
        """
        new = old.replace("          })", "            request.on('timeout', () => request.destroy())\n          })")
        self.assertEqual(review.frontend_result(review.PROXY, old, new), "review")
        for bad in (new.replace("'/health'", "'/other'"), new.replace("sessions.clear()", "sendCDP()"),
                    new.replace("health.runtime === RUNTIME_NAME", "true")):
            self.assertEqual(review.frontend_result(review.PROXY, old, bad), "sensitive")

    def test_local_export_filter_keeps_destination_and_selection(self):
        old = """fetch('/api/jobs/export', {body: JSON.stringify({
            scope, job_ids: ids, filters: {city: filters.city, status: filters.status},
        })})"""
        new = old.replace("status: filters.status", "status: filters.status, hr_active: filters.hrActive")
        self.assertEqual(review.frontend_result(review.DASHBOARD, old, new), "review")
        for edit in (new.replace("job_ids: ids", "job_ids: allIds"), new.replace("/api/jobs/export", "/api/upload")):
            self.assertEqual(review.frontend_result(review.DASHBOARD, old, edit), "sensitive")

    def test_display_reference_does_not_count_as_a_send(self):
        old = "const label = 'old'"
        new = "const label = 'send()'"
        self.assertEqual(review.frontend_result(review.DASHBOARD, old, new), "review")
        self.assertEqual(review.frontend_result(review.DASHBOARD, old, new + "; send()"), "sensitive")
