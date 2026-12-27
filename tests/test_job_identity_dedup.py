"""Regression tests: malformed identity fields must not defeat job dedup.

``job_identity_exists`` strips the platform / source id before looking a job
up, but ``insert_job_if_new`` used to store them verbatim.  A scraped id with
surrounding whitespace (e.g. a padded ``data-positionid`` attribute reaching
the Zhilian detail candidate, which unlike every other field was not
stripped) therefore produced a row the identity check could never find, so
the same job was collected again as a duplicate.  A whitespace-only detail
id was worse: it overrode the list candidate's real id and collapsed
distinct jobs onto one storage id.
"""

import tempfile
from pathlib import Path
from unittest import TestCase

from bosshunter.collection.models import JobCandidate
from bosshunter.collection.platforms.zhilian import ZhilianCollector
from bosshunter.db import get_db, insert_job_if_new, job_identity_exists
from bosshunter.employment import BOSS_INTERNSHIP_CARD


def _job(job_id, platform, source_job_id, **extra):
    return {
        "id": job_id,
        "title": "后端工程师",
        "company": "示例公司",
        "jd": "负责后端开发",
        "source_platform": platform,
        "source_job_id": source_job_id,
        **extra,
    }


class JobIdentityDedupTests(TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db = get_db(Path(self._tmp.name) / "jobs.db")

    def tearDown(self):
        self.db.close()
        self._tmp.cleanup()

    def _rows(self):
        return [dict(row) for row in self.db.execute(
            "SELECT id, source_platform, source_job_id, employment_source FROM jobs ORDER BY id"
        ).fetchall()]

    def test_padded_source_id_is_found_by_clean_identity_lookup(self):
        self.assertTrue(insert_job_if_new(
            self.db, _job("zhilian: abc-1 ", "zhilian", "  abc-1\t"),
        ))
        self.assertTrue(job_identity_exists(self.db, "zhilian", "abc-1"))
        # The same job re-collected with a clean id must not insert twice.
        self.assertFalse(insert_job_if_new(
            self.db, _job("zhilian:abc-1", "zhilian", "abc-1"),
        ))
        rows = self._rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["source_platform"], "zhilian")
        self.assertEqual(rows[0]["source_job_id"], "abc-1")

    def test_platform_case_and_fullwidth_variants_share_one_identity(self):
        self.assertTrue(insert_job_if_new(
            self.db,
            _job("boss-1", " ＢＯＳＳ ", "boss-1",
                 employment_source=BOSS_INTERNSHIP_CARD),
        ))
        self.assertTrue(job_identity_exists(self.db, "boss", "boss-1"))
        self.assertTrue(job_identity_exists(self.db, "BOSS", " boss-1 "))
        rows = self._rows()
        self.assertEqual(rows[0]["source_platform"], "boss")
        # The internship-card marker is keyed on the platform being boss;
        # a malformed platform spelling must not silently drop it.
        self.assertEqual(rows[0]["employment_source"], BOSS_INTERNSHIP_CARD)

    def test_whitespace_only_source_id_is_stored_as_missing_not_a_key(self):
        self.assertTrue(insert_job_if_new(self.db, _job("job-a", "liepin", "   ")))
        self.assertTrue(insert_job_if_new(self.db, _job("job-b", "liepin", "\t")))
        self.assertEqual([row["source_job_id"] for row in self._rows()], [None, None])
        self.assertFalse(job_identity_exists(self.db, "liepin", "   "))

    def test_zhilian_detail_id_is_stripped_and_blank_falls_back_to_list_id(self):
        base = JobCandidate(
            platform="zhilian", source_job_id="list-1",
            title="后端工程师", company="示例公司",
        )
        padded = ZhilianCollector._candidate_from_detail(
            {"source_job_id": "  detail-1  ", "jd": "负责后端开发"}, base,
        )
        self.assertEqual(padded.source_job_id, "detail-1")
        self.assertEqual(padded.storage_id, "zhilian:detail-1")

        blank = ZhilianCollector._candidate_from_detail(
            {"source_job_id": "   ", "jd": "负责后端开发"}, base,
        )
        self.assertEqual(blank.source_job_id, "list-1")
        self.assertEqual(blank.storage_id, "zhilian:list-1")
