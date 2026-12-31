"""Regression tests for hostname/URL host validation (integrated #388/#811)."""

from unittest import TestCase

from bosshunter.browser.diagnostics import _find_tab
from bosshunter.collection.platforms.job51 import Job51Collector
from bosshunter.collection.platforms.zhilian import _detail_url


class Job51HrefValidationTests(TestCase):
    def test_valid_https_51job_href_kept(self):
        cand = Job51Collector._item_to_candidate(
            {"jobId": "1", "jobName": "AI", "jobHref": "https://jobs.51job.com/shanghai/job-1.html"},
            "上海", "020000", "AI",
        )
        self.assertEqual(cand.url, "https://jobs.51job.com/shanghai/job-1.html")

    def test_unsafe_href_blanked(self):
        for href in (
            "file:///etc/passwd",
            "https://fake51job.com/job-1.html",
            "https://jobs.51job.com.evil.example/job-1.html",
            "http://jobs.51job.com/job-1.html",
            "https://user:pass@jobs.51job.com/job-1.html",
        ):
            cand = Job51Collector._item_to_candidate(
                {"jobId": "1", "jobName": "AI", "jobHref": href}, "上海", "020000", "AI",
            )
            self.assertEqual(cand.url, "", href)


class ZhilianDetailUrlValidationTests(TestCase):
    def test_valid_detail_url_kept(self):
        url = "https://www.zhaopin.com/jobdetail/CC123.htm"
        self.assertEqual(_detail_url(url, "CC123"), url)

    def test_lookalike_falls_back_to_id_url(self):
        for url in (
            "https://fakezhaopin.com/jobdetail/CC123.htm",
            "http://www.zhaopin.com/jobdetail/CC123.htm",
            "https://user:pass@www.zhaopin.com/jobdetail/CC123.htm",
            "file:///etc/passwd",
        ):
            self.assertEqual(
                _detail_url(url, "CC123"),
                "https://www.zhaopin.com/jobdetail/CC123.htm",
                url,
            )


class DiagnosticsFindTabTests(TestCase):
    def test_lookalike_tabs_ignored(self):
        targets = [
            {"targetId": "evil", "url": "https://zhipin.com.evil.example/"},
            {"targetId": "mention", "url": "https://evil.example/?next=zhipin.com"},
            {"targetId": "real", "url": "https://www.zhipin.com/web/geek/jobs"},
        ]
        self.assertEqual(_find_tab(targets, "zhipin.com")["targetId"], "real")
        self.assertIsNone(_find_tab(targets[:2], "zhipin.com"))

    def test_http_and_userinfo_tabs_ignored(self):
        # The selected tab goes to page inspection, so diagnostics must
        # apply the same HTTPS/no-userinfo rule as the other tab checks.
        targets = [
            {"targetId": "http", "url": "http://www.zhipin.com/web/geek/jobs"},
            {"targetId": "userinfo", "url": "https://user:pass@www.zhipin.com/web/geek/jobs"},
            {"targetId": "user-only", "url": "https://user@www.zhaopin.com/"},
            {"targetId": "real", "url": "https://www.zhipin.com/web/geek/jobs"},
        ]
        self.assertEqual(_find_tab(targets, "zhipin.com")["targetId"], "real")
        self.assertIsNone(_find_tab(targets[:2], "zhipin.com"))
        self.assertIsNone(_find_tab(targets[2:3], "zhaopin.com"))
